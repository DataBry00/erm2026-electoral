"""Cliente de referencia para https://resultadoelectoral.onpe.gob.pe/presentacion-backend

Basado en endpoints CONFIRMADOS con capturas HAR de ERM2026 (12 y 18-oct-2026). Ver
references/onpe/endpoints.md. No cubre /actas ni /actas/observadas: esos endpoints responden
con un desafio anti-bots (AWS WAF) y esta skill NO intenta evadirlo.

Principios:
  * Una sola puerta de salida (`OnpeClient.get`) con pausa minima entre peticiones, reintentos
    con backoff exponencial y jitter solo para 429/5xx/errores de red.
  * 204 -> None (sin datos). 202 con `x-amzn-waf-action` -> ChallengeDetected (se informa, no se evade).
  * Respuestas 200 que no son JSON -> NotJsonError (suele ser HTML de la SPA o un bloqueo).
  * Los ubigeos se normalizan a texto de 6 digitos.
  * El transporte es intercambiable: en pruebas se usa un transporte que reproduce fixtures.
"""
from __future__ import annotations

import json
import random
import time
from typing import Callable, Optional

try:  # el import es opcional: sin curl_cffi se cae a requests o urllib
    from curl_cffi import requests as _curl  # type: ignore
except Exception:  # pragma: no cover
    _curl = None
try:
    import requests as _requests  # type: ignore
except Exception:  # pragma: no cover
    _requests = None

from .ubigeos import norm6

BASE_URL = "https://resultadoelectoral.onpe.gob.pe/presentacion-backend"
ESPERA_MAXIMA = 60.0   # segundos: tope de cualquier espera entre reintentos (backoff o Retry-After)
DEFAULT_HEADERS = {
    "accept": "*/*",
    "content-type": "application/json",
    "referer": "https://resultadoelectoral.onpe.gob.pe/main/resumen",
}

# Ruta por cargo (CONFIRMADAS en ERM2026). Anadir aqui las que se confirmen con HAR.
ROUTES = {
    "regional": {"path": "/eleccion-gobernador-vicegobernador/participantes-ubicacion-geografica-nombre", "idEleccion": 1},
    "provincial": {"path": "/eleccion-provincial/participantes-ubicacion-geografica-nombre", "idEleccion": 3},
    # Fase 4 (HAR del 18-oct-2026): la ruta lleva el cargo en su nombre y el idEleccion sale de la misma peticion.
    "consejero": {"path": "/eleccion-consejero/participantes-ubicacion-geografica-nombre", "idEleccion": 2},
    "distrital": {"path": "/eleccion-distrital/participantes-ubicacion-geografica-nombre", "idEleccion": 4},
}

Transport = Callable[[str, str, dict, dict], tuple]  # (method, url, params, headers) -> (status, headers, body_bytes)


class OnpeError(Exception):
    pass


class ChallengeDetected(OnpeError):
    """El endpoint exige resolver un desafio anti-bots en el navegador. No se evade."""


class NotJsonError(OnpeError):
    pass


class ApiError(OnpeError):
    pass


def default_transport(method: str, url: str, params: dict, headers: dict, timeout: float = 30.0):
    """curl_cffi (impersonando Chrome) si esta instalado; si no, requests."""
    if _curl is not None:
        r = _curl.request(method, url, params=params, headers=headers, timeout=timeout, impersonate="chrome")
        return r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content
    if _requests is not None:
        r = _requests.request(method, url, params=params, headers=headers, timeout=timeout)
        return r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content
    raise OnpeError("Instala curl_cffi o requests para hacer peticiones reales.")


class OnpeClient:
    def __init__(self, transport: Optional[Transport] = None, min_interval: float = 0.6,
                 max_retries: int = 4, base_url: str = BASE_URL, log: Callable[[str], None] = print):
        self.transport = transport or default_transport
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.base_url = base_url.rstrip("/")
        self.root = self.base_url.rsplit("/presentacion-backend", 1)[0]  # para archivos estaticos (GeoJSON)
        self.log = log
        self._last = 0.0

    # ------------------------------------------------------------------ nucleo
    def get(self, path: str, params: Optional[dict] = None, root: bool = False):
        """GET con pausa, reintentos y manejo de 204/202. Devuelve el cuerpo JSON completo o None.

        `root=True` resuelve la ruta contra el dominio (archivos estaticos) en vez de /presentacion-backend.
        """
        params = {k: v for k, v in (params or {}).items() if v is not None}
        url = (self.root if root else self.base_url) + path
        for attempt in range(self.max_retries + 1):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                status, headers, body = self.transport("GET", url, params, dict(DEFAULT_HEADERS))
            except OnpeError:
                raise
            except Exception as exc:  # errores de red
                if attempt == self.max_retries:
                    raise ApiError(f"error de red en {path}: {exc}") from exc
                self._sleep_backoff(attempt, None, f"error de red ({exc.__class__.__name__})")
                continue
            if status == 204:
                return None
            if status == 202 and (headers.get("x-amzn-waf-action") or not body):
                raise ChallengeDetected(
                    f"{path} responde 202 con desafio anti-bots (x-amzn-waf-action="
                    f"{headers.get('x-amzn-waf-action')!r}). Se registra como BLOQUEADO; no se evade. "
                    "Opciones: canal oficial de descarga, datos abiertos o solicitud de acceso a la informacion publica."
                )
            if status in (429, 500, 502, 503, 504):
                if attempt == self.max_retries:
                    raise ApiError(f"{path} fallo con HTTP {status} tras {attempt + 1} intentos")
                self._sleep_backoff(attempt, headers.get("retry-after"), f"HTTP {status}")
                continue
            if status != 200:
                raise ApiError(f"{path} respondio HTTP {status}")
            try:
                payload = json.loads(body)
            except (ValueError, TypeError) as exc:
                raise NotJsonError(
                    f"{path} devolvio 200 pero no es JSON (posible HTML de la SPA o bloqueo). "
                    "Si usas requests, prueba con curl_cffi (impersonate='chrome')."
                ) from exc
            if isinstance(payload, dict) and payload.get("success") is False:
                raise ApiError(f"{path}: success=false, message={payload.get('message')!r}")
            return payload
        raise ApiError(f"{path}: reintentos agotados")  # pragma: no cover

    def data(self, path: str, params: Optional[dict] = None):
        """Atajo: devuelve solo `data` (o None si 204)."""
        payload = self.get(path, params)
        return None if payload is None else payload.get("data")

    def _sleep_backoff(self, attempt: int, retry_after: Optional[str], reason: str):
        if retry_after and str(retry_after).isdigit():
            delay = min(ESPERA_MAXIMA, float(retry_after))
        else:
            delay = min(ESPERA_MAXIMA, 2.0 ** attempt) + random.uniform(0, 0.5)
        self.log(f"  reintento {attempt + 1}/{self.max_retries} en {delay:.1f}s ({reason})")
        time.sleep(delay)

    # --------------------------------------------------------- proceso y control
    def active_process(self):
        return self.data("/proceso/proceso-electoral-activo")

    def elections_menu(self, process_id: int):
        return self.data(f"/proceso/{process_id}/elecciones")

    def last_update(self):
        """Detector barato de cambios: fecha de la ultima transmision."""
        return self.data("/fecha/listarFecha")

    # ------------------------------------------------- familia resumen-general
    @staticmethod
    def _resumen_params(id_eleccion, tipo_filtro, ambito=1, depto=None, prov=None, dist=None):
        return {
            "idEleccion": id_eleccion, "tipoFiltro": tipo_filtro, "idAmbitoGeografico": ambito,
            "idUbigeoDepartamento": norm6(depto) if depto else None,
            "idUbigeoProvincia": norm6(prov) if prov else None,
            "idUbigeoDistrito": norm6(dist) if dist else None,
        }

    def totales(self, id_eleccion, tipo_filtro, ambito=1, depto=None, prov=None, dist=None):
        """tipo_filtro: eleccion | ambito_geografico | ubigeo_nivel_01 | ubigeo_nivel_02 | ubigeo_nivel_03."""
        return self.data("/resumen-general/totales",
                         self._resumen_params(id_eleccion, tipo_filtro, ambito, depto, prov, dist))

    def participantes(self, id_eleccion, tipo_filtro, ambito=1, depto=None, prov=None, dist=None):
        """Votos por agrupacion (con nombre y DNI del candidato). Sin filas de blancos/nulos."""
        return self.data("/resumen-general/participantes",
                         self._resumen_params(id_eleccion, tipo_filtro, ambito, depto, prov, dist))

    def resumen_elecciones(self, id_proceso, tipo_filtro, n01=None, n02=None, ambito=1, activo=1):
        return self.data("/resumen-general/elecciones", {
            "activo": activo, "idProceso": id_proceso, "tipoFiltro": tipo_filtro, "idAmbitoGeografico": ambito,
            "ubigeoNivel01": norm6(n01) if n01 else None, "ubigeoNivel02": norm6(n02) if n02 else None,
        })

    def mapa_calor(self, id_eleccion, tipo_filtro, n01=None, n02=None, n03=None, ambito=1):
        """Lista las unidades hijas con actas contabilizadas. Con nivel_02 devuelve los distritos."""
        return self.data("/resumen-general/mapa-calor", {
            "idAmbitoGeografico": ambito, "idEleccion": id_eleccion, "tipoFiltro": tipo_filtro,
            "ubigeoNivel01": norm6(n01) if n01 else None,
            "ubigeoNivel02": norm6(n02) if n02 else None,
            "ubigeoNivel03": norm6(n03) if n03 else None,
        })

    # ----------------------------------------- votos por cargo (ubigeoNivel1/2/3)
    def participantes_ubicacion(self, cargo: str, tipo_filtro, n1=None, n2=None, n3=None, ambito=1):
        """Votos por agrupacion de un cargo. INCLUYE filas de votos en blanco (80) y nulos (81)."""
        if cargo not in ROUTES:
            raise OnpeError(f"cargo {cargo!r} sin ruta confirmada. Conocidos: {sorted(ROUTES)}. "
                            "Captura un HAR de ese cargo y anade la ruta a ROUTES.")
        route = ROUTES[cargo]
        return self.data(route["path"], {
            "idEleccion": route["idEleccion"], "idAmbitoGeografico": ambito, "tipoFiltro": tipo_filtro,
            "ubigeoNivel1": norm6(n1) if n1 else None, "ubigeoNivel2": norm6(n2) if n2 else None,
            "ubigeoNivel3": norm6(n3) if n3 else None,
        })

    def mesa_totales(self, tipo_filtro, n1=None, n2=None, n3=None, ambito=1):
        """Mesas instaladas/no instaladas/pendientes. Funciona sin los parametros listRegiones/listDepartamento."""
        return self.data("/mesa/totales", {
            "ambitoGeografico": ambito, "tipoFiltro": tipo_filtro,
            "ubigeoNivel1": norm6(n1) if n1 else None, "ubigeoNivel2": norm6(n2) if n2 else None,
            "ubigeoNivel3": norm6(n3) if n3 else None,
        })

    # --------------------------------------------------------------- ubigeos
    def departamentos(self, id_eleccion=3, ambito=1):
        return self.data("/ubigeos/departamentos", {"idEleccion": id_eleccion, "idAmbitoGeografico": ambito})

    def locales(self, id_ubigeo):
        return self.data("/ubigeos/locales", {"idUbigeo": norm6(id_ubigeo)})

    def geodata(self, kind: str, code):
        """GeoJSON estatico con nombres y codigos ONPE. kind: 'departamentos' | 'provincias'.

        Para una provincia, cada feature trae properties: ID (ubigeo ONPE del distrito), DISTRITO,
        PROVINCIA y DEPARTAMEN. Es la fuente confiable de nombre <-> codigo de distrito.
        """
        if kind not in ("departamentos", "provincias"):
            raise OnpeError(f"kind invalido: {kind!r}")
        return self.get(f"/assets/lib/amcharts5/geodata/json/{kind}/{norm6(code)}.json", root=True)

    # ---------------------------------------------------- participacion ciudadana
    def participacion_totales(self, tipo_filtro="ambito_geografico", ambito=1, n01=None, n02=None, n03=None):
        return self.data("/participacion-ciudadana/totales", {
            "tipoFiltro": tipo_filtro, "idAmbitoGeografico": ambito,
            "ubigeoNivel01": norm6(n01) if n01 else None, "ubigeoNivel02": norm6(n02) if n02 else None,
            "ubigeoNivel03": norm6(n03) if n03 else None,
        })

    def participacion_ubigeos_total(self, tipo_filtro="ambito_geografico", ambito=1, n01=None, n02=None):
        """Con ambito_geografico lista los departamentos; con ubigeo_nivel_01, sus provincias."""
        return self.data("/participacion-ciudadana/ubigeos-total", {
            "idAmbitoGeografico": ambito, "tipoFiltro": tipo_filtro,
            "ubigeoNivel01": norm6(n01) if n01 else None, "ubigeoNivel02": norm6(n02) if n02 else None,
        })


def discover_hierarchy(client: OnpeClient, id_eleccion: int = 3, depto_filter: Optional[list] = None) -> dict:
    """Descubre departamentos -> provincias -> distritos usando solo endpoints abiertos.

    Devuelve {'departamentos': {cod: nombre}, 'provincias': {dep: [cod,...]},
              'distritos': {prov: [cod,...]}}.
    Costo: 1 + 25 + ~200 peticiones para todo el pais; usa `depto_filter` para pilotos.
    """
    deps = {norm6(d["ubigeo"]): d["nombre"] for d in client.departamentos(id_eleccion)}
    if depto_filter:
        wanted = {norm6(x) for x in depto_filter}
        deps = {k: v for k, v in deps.items() if k in wanted}
    provs, dists = {}, {}
    for dep in deps:
        rows = client.participacion_ubigeos_total("ubigeo_nivel_01", n01=dep) or []
        provs[dep] = sorted({norm6(r["ubigeoNivel02"]) for r in rows if r.get("ubigeoNivel02")})
        for prov in provs[dep]:
            rows = client.mapa_calor(id_eleccion, "ubigeo_nivel_02", n01=dep, n02=prov) or []
            dists[prov] = sorted({norm6(r["ubigeoNivel03"]) for r in rows if r.get("ubigeoNivel03")})
    return {"departamentos": deps, "provincias": provs, "distritos": dists}
