"""Ayudantes compartidos de las pruebas: respuestas reales de ONPE guardadas, clientes falsos y datos de ejemplo."""

from __future__ import annotations

import contextlib
import io
import json
import logging
import tempfile
from pathlib import Path

from erm2026 import cliente_onpe as oc
from erm2026 import poller, validar
from erm2026.snapshots import fecha_compacta
from erm2026.ubigeos import normalizar6

ROOT = Path(__file__).resolve().parents[1]


FIX = ROOT / "tests" / "fixtures"


FIXTURES = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in FIX.glob("*.json")}


def replay(extra_status=None):
    index = {}
    for fx in FIXTURES.values():
        params = {k: str(x) for k, x in fx["request"]["params"].items() if not k.startswith("list")}
        index[(fx["request"]["path"], tuple(sorted(params.items())))] = fx

    def transporte(method, url, params, headers):
        if "/presentacion-backend" in url:
            path = url.split("/presentacion-backend")[-1]
        else:
            path = "/" + url.split("//", 1)[-1].split("/", 1)[-1]
        if extra_status and path.endswith(extra_status[0]):
            return extra_status[1], extra_status[2], b""
        fx = index.get((path, tuple(sorted((k, str(x)) for k, x in params.items()))))
        if fx is None:
            return 204, {}, b""
        return fx["status"], dict(fx["headers"]), json.dumps(fx["body"]).encode()

    return transporte


def cliente(**kw):
    return oc.ClienteOnpe(transporte=replay(**kw), intervalo_minimo=0, log=lambda m: None)


ATE = {
    "ubigeo": "140103",
    "distrito": "ATE",
    "provincia": "LIMA",
    "departamento": "LIMA",
    "n1": "140000",
    "n2": "140100",
}


AREQ = {
    "ubigeo": "040405",
    "distrito": "(distrito 040405)",
    "provincia": "(prov 040400)",
    "departamento": "(dep 040000)",
    "n1": "040000",
    "n2": "040400",
}


# --- Casos de ubigeo con problemas en el GeoJSON de ONPE (fase 3) -----------------------------------------
# DATOS SINTETICOS: reproducen la forma del problema, no los nombres reales. Nombres inventados a proposito.
def _geojson_sintetico(features):
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"ID": i, "DISTRITO": d, "PROVINCIA": "PROV PRUEBA", "DEPARTAMEN": "DEP PRUEBA"},
                "geometry": None,
            }
            for i, d in features
        ],
    }


def _transporte_geo(geojson_por_provincia, mapa_calor_por_provincia, provincias_por_depto=None):
    """Transporte minimo: sirve el GeoJSON de una provincia y su mapa-calor; todo lo demas es 204."""

    def transporte(method, url, params, headers):
        if "/assets/lib/amcharts5/geodata/json/provincias/" in url:
            cod = url.rsplit("/", 1)[-1].removesuffix(".json")
            gj = geojson_por_provincia.get(cod)
            return (200, {}, json.dumps(gj).encode()) if gj else (204, {}, b"")
        if url.endswith("/participacion-ciudadana/ubigeos-total") and provincias_por_depto is not None:
            provs = provincias_por_depto.get(params.get("ubigeoNivel01"))
            if provs is None:
                return 204, {}, b""
            cuerpo = {"success": True, "data": [{"ubigeoNivel02": x, "ubigeoNivel03": None} for x in provs]}
            return 200, {}, json.dumps(cuerpo).encode()
        if url.endswith("/resumen-general/mapa-calor"):
            cods = mapa_calor_por_provincia.get(params["ubigeoNivel02"])
            if cods is None:
                return 204, {}, b""
            cuerpo = {"success": True, "data": [{"ubigeoNivel03": c} for c in cods]}
            return 200, {}, json.dumps(cuerpo).encode()
        return 204, {}, b""

    return transporte


class _Captura(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.mensajes = []

    def emit(self, record):
        self.mensajes.append(record.getMessage())


# --- Rupturas de serie (paso 2): caida de votos entre cortes ----------------------------------------------
# Distrito 070101: PROGRESEMOS, nulos, blancos y emitidos son los valores REALES de los snapshots de Cusco regional
# (cortes 15-oct 05:10 y 16-oct 22:16). Los codigos de agrupacion y la fila "OTRAS" (= emitidos - resto) son
# SINTETICOS. Los demas distritos son inventados y sirven de control: lo normal no debe marcarse.
def _snap(directorio, ubigeo, distrito, fecha, filas, emitidos, problemas=(), actas=100.0):
    meta = {"cargo": "regional", "id_eleccion": 1, "ubigeo": ubigeo, "distrito": distrito, "fecha_actualizacion": fecha}
    tot = {"actasContabilizadas": actas, "totalActas": 10, "totalVotosEmitidos": emitidos}
    part = [
        {"codigoAgrupacionPolitica": c, "nombreAgrupacionPolitica": n, "totalVotosValidos": votos}
        for c, n, votos in filas
    ]
    assert sum(votos for _, _, votos in filas) == emitidos, "el fixture debe cuadrar"
    nombre = f"regional_{ubigeo}_{fecha.replace('-', '').replace(':', '').replace('.', '')}.json"
    (Path(directorio) / nombre).write_text(
        json.dumps({"meta": meta, "totales": tot, "participantes": part, "problemas": list(problemas)}),
        encoding="utf-8",
    )


def _snapshots_con_ruptura():
    d = Path(tempfile.mkdtemp())
    snaps = d / "snapshots"
    snaps.mkdir()
    c1, c2 = "2026-10-15T05:10:36.119Z", "2026-10-16T22:16:00.685Z"
    prog, otras, blanco, nulo = (
        ("10", "PROGRESEMOS"),
        ("11", "OTRAS (sintetico)"),
        ("80", "VOTOS EN BLANCO"),
        ("81", "VOTOS NULOS"),
    )
    # 070101: ruptura real (la fila de PROGRESEMOS sigue con 0 votos)
    _snap(
        snaps, "070101", "DISTRITO REAL 1", c1, [(*prog, 8782), (*otras, 55451), (*blanco, 2375), (*nulo, 8081)], 74689
    )
    _snap(snaps, "070101", "DISTRITO REAL 1", c2, [(*prog, 0), (*otras, 55451), (*blanco, 2375), (*nulo, 16863)], 74689)
    # 070104: ruptura con la fila de PROGRESEMOS AUSENTE en el corte final
    _snap(snaps, "070104", "DISTRITO SINT 4", c1, [(*prog, 500), (*otras, 1000), (*blanco, 10), (*nulo, 5)], 1515)
    _snap(snaps, "070104", "DISTRITO SINT 4", c2, [(*otras, 1000), (*blanco, 10), (*nulo, 505)], 1515)
    # 070102: control normal (los votos solo suben): NO es ruptura
    _snap(snaps, "070102", "DISTRITO SINT 2", c1, [(*prog, 100), (*otras, 900), (*blanco, 10), (*nulo, 5)], 1015)
    _snap(snaps, "070102", "DISTRITO SINT 2", c2, [(*prog, 150), (*otras, 1350), (*blanco, 15), (*nulo, 7)], 1522)
    # 070103: un solo corte: no hay con que comparar, no debe fallar ni marcarse
    _snap(snaps, "070103", "DISTRITO SINT 3", c1, [(*prog, 70), (*otras, 630), (*blanco, 5), (*nulo, 3)], 708)
    return d, snaps


# --- Lectura partida, reintentos y cuarentena (paso 3) -------------------------------------------------------
# Cliente falso (sin HTTP): sirve guiones de respuestas por distrito; la ultima respuesta se repite. Datos sinteticos.
def _totales(emitidos, fecha, validos=None):
    return {
        "contabilizadas": 10,
        "enviadasJee": 0,
        "pendientesJee": 0,
        "totalActas": 10,
        "actasContabilizadas": 100.0,
        "totalVotosEmitidos": emitidos,
        "totalVotosValidos": emitidos - 100 if validos is None else validos,
        "fechaActualizacion": fecha,
    }


def _votos(a, b, blanco=60, nulo=40, pct=True):
    """Filas como las de ONPE: dos agrupaciones + blancos (80) + nulos (81). Con pct=False el % valido sale en 0."""
    va = a + b
    return [
        {
            "codigoAgrupacionPolitica": "10",
            "nombreAgrupacionPolitica": "AAA",
            "totalVotosValidos": a,
            "porcentajeVotosValidos": a / va * 100 if pct else 0,
        },
        {
            "codigoAgrupacionPolitica": "11",
            "nombreAgrupacionPolitica": "BBB",
            "totalVotosValidos": b,
            "porcentajeVotosValidos": b / va * 100 if pct else 0,
        },
        {"codigoAgrupacionPolitica": "80", "nombreAgrupacionPolitica": "VOTOS EN BLANCO", "totalVotosValidos": blanco},
        {"codigoAgrupacionPolitica": "81", "nombreAgrupacionPolitica": "VOTOS NULOS", "totalVotosValidos": nulo},
    ]


class _ClienteFalso:
    TX = "2026-10-17T17:00:00.000Z"

    def __init__(self):
        self.tx = self.TX
        self.t, self.v, self.n_t, self.n_v = {}, {}, {}, {}

    def poner(self, ubigeo, totales, votos):
        self.t[ubigeo], self.v[ubigeo] = totales, votos
        self.n_t[ubigeo] = self.n_v[ubigeo] = 0

    @staticmethod
    def _sig(lista, contadores, k):
        i = min(contadores[k], len(lista) - 1)
        contadores[k] += 1
        return lista[i]

    def ultima_actualizacion(self):
        return {"fechaProceso": self.tx}

    def proceso_activo(self):
        return {"id": 1, "acronimo": "ERM2026"}

    def menu_elecciones(self, id_proceso):
        return [{"idEleccion": 1, "nombre": "REGIONAL"}]

    def totales(self, id_eleccion, tipo_filtro, ambito=1, nivel1=None, nivel2=None, nivel3=None):
        return self._sig(self.t[nivel3], self.n_t, nivel3)

    def participantes_ubicacion(self, cargo, tipo_filtro, nivel1=None, nivel2=None, nivel3=None, ambito=1):
        return self._sig(self.v[nivel3], self.n_v, nivel3)


def _dist(ubigeo, nombre):
    return {
        "ubigeo": ubigeo,
        "distrito": nombre,
        "provincia": "PROV",
        "departamento": "DEP",
        "n1": "990000",
        "n2": "990100",
    }


T1, T2 = "2026-10-17T16:50:00.000Z", "2026-10-17T17:00:00.000Z"


D1, D2 = _dist("990101", "DIST UNO"), _dist("990102", "DIST DOS")


def _geo_depto():
    gj = {
        "070100": _geojson_sintetico([("070101", "UNO"), ("070102", "DOS")]),
        "070200": _geojson_sintetico([("070201", "TRES")]),
    }
    mc = {"070100": ["070101", "070102"], "070200": ["070201"]}
    return gj, mc


class _ClienteDepto(_ClienteFalso):
    """Agrega lo que main() usa para descubrir provincias y distritos de un departamento."""

    def __init__(self):
        super().__init__()
        gj, mc = _geo_depto()
        self.geo, self.mc, self.provs = gj, mc, {"070000": ["070100", "070200"]}

    def participacion_ubigeos_total(self, tipo_filtro="ambito_geografico", ambito=1, nivel1=None, nivel2=None):
        return [{"ubigeoNivel02": p} for p in self.provs.get(nivel1, [])]

    def geodatos(self, tipo, codigo):
        return self.geo.get(codigo)

    def mapa_calor(self, id_eleccion, tipo_filtro, nivel1=None, nivel2=None, nivel3=None, ambito=1):
        return [{"ubigeoNivel03": u} for u in self.mc.get(nivel2, [])]


def _main(argv, cliente):
    """poller.main con el cliente falso y sin dejar manejadores de log colgados en el logger raiz."""
    raiz, antes, original = logging.getLogger(), list(logging.getLogger().handlers), poller.ClienteOnpe
    poller.ClienteOnpe = lambda log=None: cliente
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            return poller.main(argv)
    finally:
        poller.ClienteOnpe = original
        for h in raiz.handlers[:]:
            if h not in antes:
                raiz.removeHandler(h)
                h.close()


# --- validar.py: snapshots vs totales oficiales agregados (paso 5) -------------------------------------------
# Los totales y votos OFICIALES son respuestas reales de ONPE (provincial de Lima 140100, regional de Arequipa
# 040000); los distritos son sinteticos y suman exactamente esas cifras repartidas en 3 partes.
def _partir(x, n=3):
    base = int(x) // n
    return [base] * (n - 1) + [int(x) - base * (n - 1)]


def _oficial_real():
    pt, pp = (
        FIXTURES["totales_municipal_prov"]["body"]["data"],
        FIXTURES["participantes_ubic_municipal_prov"]["body"]["data"],
    )
    rt, rp = (
        FIXTURES["totales_regional_depto"]["body"]["data"],
        FIXTURES["participantes_ubic_regional_depto"]["body"]["data"],
    )
    return {("provincial", "140100"): (pt, pp), ("regional", "040000"): (rt, rp)}


def _escribir_snapshot(directorio, cargo, ubigeo, distrito, provincia, departamento, fecha, totales, filas):
    meta = {
        "cargo": cargo,
        "id_eleccion": oc.RUTAS[cargo]["idEleccion"],
        "ubigeo": ubigeo,
        "distrito": distrito,
        "provincia": provincia,
        "departamento": departamento,
        "tipo_filtro": "ubigeo_nivel_03",
        "fecha_actualizacion": fecha,
    }
    nombre = f"{cargo}_{ubigeo}_{fecha_compacta(fecha)}.json"
    (Path(directorio) / nombre).write_text(
        json.dumps({"meta": meta, "totales": totales, "participantes": filas, "problemas": []}), encoding="utf-8"
    )


class _ClienteValidar:
    """Cliente falso: ubigeos/geodata para los distritos esperados y respuestas oficiales por (cargo, grupo)."""

    def __init__(self, oficial, provs, geo_, mc):
        self.oficial, self.provs, self.geo, self.mc, self.pedidos = oficial, provs, geo_, mc, []

    def participacion_ubigeos_total(self, tipo_filtro="ambito_geografico", ambito=1, nivel1=None, nivel2=None):
        return [{"ubigeoNivel02": p} for p in self.provs.get(nivel1, [])]

    def geodatos(self, tipo, codigo):
        return self.geo.get(codigo)

    def mapa_calor(self, id_eleccion, tipo_filtro, nivel1=None, nivel2=None, nivel3=None, ambito=1):
        return [{"ubigeoNivel03": u} for u in self.mc.get(nivel2, [])]

    def _clave(self, id_eleccion_o_cargo, nivel1, nivel2):
        cargo = {3: "provincial", 1: "regional"}.get(id_eleccion_o_cargo, id_eleccion_o_cargo)
        return cargo, normalizar6(nivel2) if nivel2 else normalizar6(nivel1)

    def totales(self, id_eleccion, tipo_filtro, ambito=1, nivel1=None, nivel2=None, nivel3=None):
        cargo, grupo = self._clave(id_eleccion, nivel1, nivel2)
        self.pedidos.append(("totales", cargo, grupo, tipo_filtro))
        return self.oficial[(cargo, grupo)][0]

    def participantes_ubicacion(self, cargo, tipo_filtro, nivel1=None, nivel2=None, nivel3=None, ambito=1):
        _, grupo = self._clave(cargo, nivel1, nivel2)
        self.pedidos.append(("participantes", cargo, grupo, tipo_filtro))
        return self.oficial[(cargo, grupo)][1]


def _armar_validacion(
    fecha_snaps=None,
    restar=0,
    omitir=(),
    provincia_extra=False,
    oficial_none=(),
    votos_oficial_extra=0,
    snapshots_extra=False,
):
    """Escribe snapshots de 3 distritos por grupo que suman el oficial (menos `restar` en el distrito 1) y devuelve
    (carpeta_datos, cliente_falso). `fecha_snaps` por defecto = fecha del oficial (mismo corte)."""
    oficial = _oficial_real()
    fecha_of = oficial[("provincial", "140100")][0]["fechaActualizacion"]
    fecha_snaps = fecha_snaps or fecha_of
    d = Path(tempfile.mkdtemp())
    (d / "snapshots").mkdir()
    geo_, mc = {}, {}
    for cargo, prov, depto in (("provincial", "140100", "140000"), ("regional", "040100", "040000")):
        grupo = prov if cargo == "provincial" else depto
        t, filas = oficial[(cargo, grupo)]
        ubs = [f"{prov[:4]}{i:02d}" for i in (1, 2, 3)]
        geo_[prov] = _geojson_sintetico([(u, f"DIST {u[-2:]}") for u in ubs])
        mc[prov] = ubs
        for i, ub in enumerate(ubs):
            if ub in omitir:
                continue
            tot = {k: x for k, x in t.items()}
            for c in validar.CAMPOS:
                tot[c] = _partir(t[c])[i]
            part = [dict(r, totalVotosValidos=_partir(r["totalVotosValidos"])[i]) for r in filas]
            if i == 0 and restar:
                tot["totalVotosEmitidos"] -= restar
                tot["totalVotosValidos"] -= restar
                part[0]["totalVotosValidos"] -= restar
            tot["fechaActualizacion"] = fecha_snaps
            _escribir_snapshot(d / "snapshots", cargo, ub, f"DIST {ub[-2:]}", "PROV", "DEP", fecha_snaps, tot, part)
    if votos_oficial_extra:
        oficial[("provincial", "140100")] = (
            oficial[("provincial", "140100")][0],
            [
                dict(r, totalVotosValidos=r["totalVotosValidos"] + (votos_oficial_extra if k == 0 else 0))
                for k, r in enumerate(oficial[("provincial", "140100")][1])
            ],
        )
    for clave in oficial_none:
        oficial[clave] = (None, None)
    provs = {"040000": ["040100"]}
    if provincia_extra:
        provs["040000"].append("040200")
        geo_["040200"] = _geojson_sintetico([("040201", "OTRO UNO"), ("040202", "OTRO DOS")])
        mc["040200"] = ["040201", "040202"]
        if snapshots_extra:  # la provincia "extra" SI tiene snapshots, con votos que no estan en el oficial del grupo
            t_reg = dict(
                oficial[("regional", "040000")][0], **{c: 100 for c in validar.CAMPOS}, fechaActualizacion=fecha_snaps
            )
            fila = [{"codigoAgrupacionPolitica": "143", "nombreAgrupacionPolitica": "EXTRA", "totalVotosValidos": 100}]
            for ub in ("040201", "040202"):
                _escribir_snapshot(
                    d / "snapshots", "regional", ub, f"OTRO {ub[-2:]}", "PROV", "DEP", fecha_snaps, t_reg, fila
                )
    return d, _ClienteValidar(oficial, provs, geo_, mc)


def _validar(d, cliente, **kw):
    filas, interrumpido = validar.validar_grupos(
        cliente, d / "snapshots", ["provincial", "regional"], d / "ubigeos", **kw
    )
    assert not interrumpido
    return {(f["cargo"], f["grupo"]): f for f in filas}


def _main_validar(argv, cliente):
    raiz, antes, original = logging.getLogger(), list(logging.getLogger().handlers), validar.ClienteOnpe
    validar.ClienteOnpe = lambda log=None: cliente
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            codigo = validar.main(argv)
    finally:
        validar.ClienteOnpe = original
        for h in raiz.handlers[:]:
            if h not in antes:
                raiz.removeHandler(h)
                h.close()
    return codigo, buf.getvalue()


# --- Fase 4: consejero regional (idEleccion 2) y municipal distrital (idEleccion 4) ---------------------------
# Fixtures f4_*: respuestas REALES de ONPE del 18-oct-2026 (consejero: provincia 060600 y distrito 060601;
# distrital: distrito 140133). Los distritos de las pruebas de validar son sinteticos y suman el oficial real.
D_CONSEJERO = {
    "ubigeo": "060601",
    "distrito": "CHOTA",
    "provincia": "CHOTA",
    "departamento": "CAJAMARCA",
    "n1": "060000",
    "n2": "060600",
}


D_DISTRITAL = {
    "ubigeo": "140133",
    "distrito": "JESUS MARIA",
    "provincia": "LIMA",
    "departamento": "LIMA",
    "n1": "140000",
    "n2": "140100",
}


D_CERCADO = {
    "ubigeo": "140101",
    "distrito": "LIMA",
    "provincia": "LIMA",
    "departamento": "LIMA",
    "n1": "140000",
    "n2": "140100",
}


class _ClienteValidarF4(_ClienteValidar):
    """_ClienteValidar con las claves de consejero (2) y distrital (4) y mapa de calor propio por eleccion."""

    def __init__(self, *a, mc_eleccion=None, **k):
        super().__init__(*a, **k)
        self.mc_eleccion = mc_eleccion or {}

    def _clave(self, id_eleccion_o_cargo, nivel1, nivel2):
        return super()._clave(
            {2: "consejero", 4: "distrital"}.get(id_eleccion_o_cargo, id_eleccion_o_cargo), nivel1, nivel2
        )

    def mapa_calor(self, id_eleccion, tipo_filtro, nivel1=None, nivel2=None, nivel3=None, ambito=1):
        if id_eleccion in self.mc_eleccion:
            return [{"ubigeoNivel03": u} for u in self.mc_eleccion[id_eleccion].get(nivel2, [])]
        return super().mapa_calor(id_eleccion, tipo_filtro, nivel1, nivel2, nivel3, ambito)


def _armar_validacion_consejero():
    """Provincia 060600 con 3 distritos sinteticos que suman EXACTAMENTE el oficial real de consejero."""
    t = FIXTURES["f4_totales_consejero_prov_060600"]["body"]["data"]
    filas = FIXTURES["f4_participantes_ubic_consejero_prov_060600"]["body"]["data"]
    d = Path(tempfile.mkdtemp())
    (d / "snapshots").mkdir()
    ubs = ["060601", "060602", "060603"]
    for i, ub in enumerate(ubs):
        tot = dict(t)
        for campo in validar.CAMPOS:
            tot[campo] = _partir(t[campo])[i]
        part = [dict(r, totalVotosValidos=_partir(r["totalVotosValidos"])[i]) for r in filas]
        _escribir_snapshot(
            d / "snapshots", "consejero", ub, f"DIST {ub[-2:]}", "PROV", "DEP", t["fechaActualizacion"], tot, part
        )
    geo_ = {"060600": _geojson_sintetico([(u, f"DIST {u[-2:]}") for u in ubs])}
    return d, _ClienteValidarF4({("consejero", "060600"): (t, filas)}, {"060000": ["060600"]}, geo_, {"060600": ubs})


class _Intermitente(_ClienteFalso):
    """Falla con RespuestaNoJson en la unidad 990101 mientras `fallar` sea True."""

    fallar = True

    def totales(self, id_eleccion, tipo_filtro, ambito=1, nivel1=None, nivel2=None, nivel3=None):
        if nivel3 == "990101" and self.fallar:
            raise oc.RespuestaNoJson("html")
        return super().totales(id_eleccion, tipo_filtro, ambito, nivel1, nivel2, nivel3)


class _FallaSalvo(_ClienteFalso):
    """Toda unidad falla con RespuestaNoJson salvo las de `bien`; cuenta las peticiones de totales."""

    def __init__(self, bien=()):
        super().__init__()
        self.bien = set(bien)
        self.llamadas = 0

    def totales(self, id_eleccion, tipo_filtro, ambito=1, nivel1=None, nivel2=None, nivel3=None):
        self.llamadas += 1
        if nivel3 not in self.bien:
            raise oc.RespuestaNoJson("html")
        return super().totales(id_eleccion, tipo_filtro, ambito, nivel1, nivel2, nivel3)


def _distritos(n):
    return [_dist(f"9901{i:02d}", f"DIST {i}") for i in range(1, n + 1)]
