"""Cliente para https://resultadoelectoral.onpe.gob.pe/presentacion-backend

Basado en endpoints CONFIRMADOS con capturas HAR de ERM2026 (12 y 18-oct-2026); los de la fase 4 estan
documentados en docs/endpoints-fase4-erm2026.md. No cubre /actas ni /actas/observadas: esos endpoints
responden con un desafio anti-bots (AWS WAF) y este cliente NO intenta evadirlo.

Principios:
  * Una sola puerta de salida (`ClienteOnpe.get`) con pausa minima entre peticiones, reintentos
    con backoff exponencial y jitter solo para 429/5xx/errores de red.
  * 204 -> None (sin datos). 202 con `x-amzn-waf-action` -> DesafioDetectado (se informa, no se evade).
  * Respuestas 200 que no son JSON -> RespuestaNoJson (suele ser HTML de la SPA o un bloqueo).
  * Los ubigeos se normalizan a texto de 6 digitos.
  * El transporte es intercambiable: en pruebas se usa un transporte que reproduce fixtures.
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable

from .ubigeos import normalizar6

URL_BASE = "https://resultadoelectoral.onpe.gob.pe/presentacion-backend"
ESPERA_MAXIMA = 60.0  # segundos: tope de cualquier espera entre reintentos (backoff o Retry-After)
ENCABEZADOS = {
    "accept": "*/*",
    "content-type": "application/json",
    "referer": "https://resultadoelectoral.onpe.gob.pe/main/resumen",
}

# Ruta por cargo (CONFIRMADAS en ERM2026). Anadir aqui las que se confirmen con HAR.
RUTAS = {
    "regional": {
        "path": "/eleccion-gobernador-vicegobernador/participantes-ubicacion-geografica-nombre",
        "idEleccion": 1,
    },
    "provincial": {"path": "/eleccion-provincial/participantes-ubicacion-geografica-nombre", "idEleccion": 3},
    # Fase 4 (HAR del 18-oct-2026): la ruta lleva el cargo en su nombre y el idEleccion sale de la misma peticion.
    "consejero": {"path": "/eleccion-consejero/participantes-ubicacion-geografica-nombre", "idEleccion": 2},
    "distrital": {"path": "/eleccion-distrital/participantes-ubicacion-geografica-nombre", "idEleccion": 4},
}

Transporte = Callable[[str, str, dict, dict], tuple]  # (method, url, params, headers) -> (status, headers, body_bytes)


class ErrorOnpe(Exception):
    pass


class DesafioDetectado(ErrorOnpe):
    """El endpoint exige resolver un desafio anti-bots en el navegador. No se evade."""


class RespuestaNoJson(ErrorOnpe):
    pass


class ErrorApi(ErrorOnpe):
    pass


def transporte_por_defecto(method: str, url: str, params: dict, headers: dict, timeout: float = 30.0):
    """Transporte real: curl_cffi impersonando Chrome. El import es perezoso para que las pruebas offline no lo exijan."""
    try:
        from curl_cffi import requests as curl
    except ImportError as exc:
        raise ErrorOnpe("Instala curl_cffi (pip install -r requirements.txt) para hacer peticiones reales.") from exc
    r = curl.request(method, url, params=params, headers=headers, timeout=timeout, impersonate="chrome")
    return r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content


class ClienteOnpe:
    def __init__(
        self,
        transporte: Transporte | None = None,
        intervalo_minimo: float = 0.6,
        max_reintentos: int = 4,
        url_base: str = URL_BASE,
        log: Callable[[str], None] = print,
    ):
        self.transporte = transporte or transporte_por_defecto
        self.intervalo_minimo = intervalo_minimo
        self.max_reintentos = max_reintentos
        self.url_base = url_base.rstrip("/")
        self.root = self.url_base.rsplit("/presentacion-backend", 1)[0]  # para archivos estaticos (GeoJSON)
        self.log = log
        self._ultima_peticion = 0.0

    # ------------------------------------------------------------------ nucleo
    def get(self, path: str, params: dict | None = None, root: bool = False):
        """GET con pausa, reintentos y manejo de 204/202. Devuelve el cuerpo JSON completo o None.

        `root=True` resuelve la ruta contra el dominio (archivos estaticos) en vez de /presentacion-backend.
        """
        params = {k: v for k, v in (params or {}).items() if v is not None}
        url = (self.root if root else self.url_base) + path
        for intento in range(self.max_reintentos + 1):
            wait = self.intervalo_minimo - (time.monotonic() - self._ultima_peticion)
            if wait > 0:
                time.sleep(wait)
            self._ultima_peticion = time.monotonic()
            try:
                status, headers, body = self.transporte("GET", url, params, dict(ENCABEZADOS))
            except ErrorOnpe:
                raise
            except Exception as exc:  # errores de red
                if intento == self.max_reintentos:
                    raise ErrorApi(f"error de red en {path}: {exc}") from exc
                self._esperar_antes_de_reintentar(intento, None, f"error de red ({exc.__class__.__name__})")
                continue
            if status == 204:
                return None
            if status == 202 and (headers.get("x-amzn-waf-action") or not body):
                raise DesafioDetectado(
                    f"{path} responde 202 con desafio anti-bots (x-amzn-waf-action="
                    f"{headers.get('x-amzn-waf-action')!r}). Se registra como BLOQUEADO; no se evade. "
                    "Opciones: canal oficial de descarga, datos abiertos o solicitud de acceso a la informacion publica."
                )
            if status in (429, 500, 502, 503, 504):
                if intento == self.max_reintentos:
                    raise ErrorApi(f"{path} fallo con HTTP {status} tras {intento + 1} intentos")
                self._esperar_antes_de_reintentar(intento, headers.get("retry-after"), f"HTTP {status}")
                continue
            if status != 200:
                raise ErrorApi(f"{path} respondio HTTP {status}")
            try:
                payload = json.loads(body)
            except (ValueError, TypeError) as exc:
                raise RespuestaNoJson(
                    f"{path} devolvio 200 pero no es JSON (posible HTML de la SPA o bloqueo)."
                ) from exc
            if isinstance(payload, dict) and payload.get("success") is False:
                raise ErrorApi(f"{path}: success=false, message={payload.get('message')!r}")
            return payload
        raise ErrorApi(f"{path}: reintentos agotados")  # pragma: no cover

    def datos(self, path: str, params: dict | None = None):
        """Atajo: devuelve solo `data` (o None si 204)."""
        payload = self.get(path, params)
        return None if payload is None else payload.get("data")

    def _esperar_antes_de_reintentar(self, intento: int, espera_indicada: str | None, motivo: str):
        if espera_indicada and str(espera_indicada).isdigit():
            delay = min(ESPERA_MAXIMA, float(espera_indicada))
        else:
            delay = min(ESPERA_MAXIMA, 2.0**intento) + random.uniform(0, 0.5)
        self.log(f"  reintento {intento + 1}/{self.max_reintentos} en {delay:.1f}s ({motivo})")
        time.sleep(delay)

    # --------------------------------------------------------- proceso y control
    def proceso_activo(self):
        return self.datos("/proceso/proceso-electoral-activo")

    def menu_elecciones(self, id_proceso: int):
        return self.datos(f"/proceso/{id_proceso}/elecciones")

    def ultima_actualizacion(self):
        """Detector barato de cambios: fecha de la ultima transmision."""
        return self.datos("/fecha/listarFecha")

    # ------------------------------------------------- familia resumen-general
    @staticmethod
    def _resumen_params(id_eleccion, tipo_filtro, ambito=1, nivel1=None, nivel2=None, nivel3=None):
        return {
            "idEleccion": id_eleccion,
            "tipoFiltro": tipo_filtro,
            "idAmbitoGeografico": ambito,
            "idUbigeoDepartamento": normalizar6(nivel1) if nivel1 else None,
            "idUbigeoProvincia": normalizar6(nivel2) if nivel2 else None,
            "idUbigeoDistrito": normalizar6(nivel3) if nivel3 else None,
        }

    def totales(self, id_eleccion, tipo_filtro, ambito=1, nivel1=None, nivel2=None, nivel3=None):
        """tipo_filtro: eleccion | ambito_geografico | ubigeo_nivel_01 | ubigeo_nivel_02 | ubigeo_nivel_03."""
        return self.datos(
            "/resumen-general/totales", self._resumen_params(id_eleccion, tipo_filtro, ambito, nivel1, nivel2, nivel3)
        )

    def participantes(self, id_eleccion, tipo_filtro, ambito=1, nivel1=None, nivel2=None, nivel3=None):
        """Votos por agrupacion (con nombre y DNI del candidato). Sin filas de blancos/nulos."""
        return self.datos(
            "/resumen-general/participantes",
            self._resumen_params(id_eleccion, tipo_filtro, ambito, nivel1, nivel2, nivel3),
        )

    def resumen_elecciones(self, id_proceso, tipo_filtro, nivel1=None, nivel2=None, ambito=1, activo=1):
        return self.datos(
            "/resumen-general/elecciones",
            {
                "activo": activo,
                "idProceso": id_proceso,
                "tipoFiltro": tipo_filtro,
                "idAmbitoGeografico": ambito,
                "ubigeoNivel01": normalizar6(nivel1) if nivel1 else None,
                "ubigeoNivel02": normalizar6(nivel2) if nivel2 else None,
            },
        )

    def mapa_calor(self, id_eleccion, tipo_filtro, nivel1=None, nivel2=None, nivel3=None, ambito=1):
        """Lista las unidades hijas con actas contabilizadas. Con nivel_02 devuelve los distritos."""
        return self.datos(
            "/resumen-general/mapa-calor",
            {
                "idAmbitoGeografico": ambito,
                "idEleccion": id_eleccion,
                "tipoFiltro": tipo_filtro,
                "ubigeoNivel01": normalizar6(nivel1) if nivel1 else None,
                "ubigeoNivel02": normalizar6(nivel2) if nivel2 else None,
                "ubigeoNivel03": normalizar6(nivel3) if nivel3 else None,
            },
        )

    # ----------------------------------------- votos por cargo (ubigeoNivel1/2/3)
    def participantes_ubicacion(self, cargo: str, tipo_filtro, nivel1=None, nivel2=None, nivel3=None, ambito=1):
        """Votos por agrupacion de un cargo. INCLUYE filas de votos en blanco (80) y nulos (81)."""
        if cargo not in RUTAS:
            raise ErrorOnpe(
                f"cargo {cargo!r} sin ruta confirmada. Conocidos: {sorted(RUTAS)}. "
                "Captura un HAR de ese cargo y anade la ruta a RUTAS."
            )
        route = RUTAS[cargo]
        return self.datos(
            route["path"],
            {
                "idEleccion": route["idEleccion"],
                "idAmbitoGeografico": ambito,
                "tipoFiltro": tipo_filtro,
                "ubigeoNivel1": normalizar6(nivel1) if nivel1 else None,
                "ubigeoNivel2": normalizar6(nivel2) if nivel2 else None,
                "ubigeoNivel3": normalizar6(nivel3) if nivel3 else None,
            },
        )

    def mesa_totales(self, tipo_filtro, nivel1=None, nivel2=None, nivel3=None, ambito=1):
        """Mesas instaladas/no instaladas/pendientes. Funciona sin los parametros listRegiones/listDepartamento."""
        return self.datos(
            "/mesa/totales",
            {
                "ambitoGeografico": ambito,
                "tipoFiltro": tipo_filtro,
                "ubigeoNivel1": normalizar6(nivel1) if nivel1 else None,
                "ubigeoNivel2": normalizar6(nivel2) if nivel2 else None,
                "ubigeoNivel3": normalizar6(nivel3) if nivel3 else None,
            },
        )

    # --------------------------------------------------------------- ubigeos
    def departamentos(self, id_eleccion=3, ambito=1):
        return self.datos("/ubigeos/departamentos", {"idEleccion": id_eleccion, "idAmbitoGeografico": ambito})

    def locales(self, id_ubigeo):
        return self.datos("/ubigeos/locales", {"idUbigeo": normalizar6(id_ubigeo)})

    def geodatos(self, tipo: str, codigo):
        """GeoJSON estatico con nombres y codigos ONPE. tipo: 'departamentos' | 'provincias'.

        Para una provincia, cada feature trae properties: ID (ubigeo ONPE del distrito), DISTRITO,
        PROVINCIA y DEPARTAMEN. Es la fuente confiable de nombre <-> codigo de distrito.
        """
        if tipo not in ("departamentos", "provincias"):
            raise ErrorOnpe(f"tipo invalido: {tipo!r}")
        return self.get(f"/assets/lib/amcharts5/geodata/json/{tipo}/{normalizar6(codigo)}.json", root=True)

    # ---------------------------------------------------- participacion ciudadana
    def participacion_totales(self, tipo_filtro="ambito_geografico", ambito=1, nivel1=None, nivel2=None, nivel3=None):
        return self.datos(
            "/participacion-ciudadana/totales",
            {
                "tipoFiltro": tipo_filtro,
                "idAmbitoGeografico": ambito,
                "ubigeoNivel01": normalizar6(nivel1) if nivel1 else None,
                "ubigeoNivel02": normalizar6(nivel2) if nivel2 else None,
                "ubigeoNivel03": normalizar6(nivel3) if nivel3 else None,
            },
        )

    def participacion_ubigeos_total(self, tipo_filtro="ambito_geografico", ambito=1, nivel1=None, nivel2=None):
        """Con ambito_geografico lista los departamentos; con ubigeo_nivel_01, sus provincias."""
        return self.datos(
            "/participacion-ciudadana/ubigeos-total",
            {
                "idAmbitoGeografico": ambito,
                "tipoFiltro": tipo_filtro,
                "ubigeoNivel01": normalizar6(nivel1) if nivel1 else None,
                "ubigeoNivel02": normalizar6(nivel2) if nivel2 else None,
            },
        )
