"""Pruebas sin red del proyecto, con respuestas reales de ONPE guardadas en tests/fixtures.

Ejecutar desde la carpeta del proyecto:   python tests/test_offline.py      (o: pytest -q)
"""
from __future__ import annotations

import contextlib
import io
import json
import logging
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"

from erm2026 import analytics, geo, onpe_client as oc, poller, validar, validators as v  # noqa: E402
from erm2026.snapshots import Estado, fecha_compacta  # noqa: E402
from erm2026.ubigeos import norm6, tabla_nombres  # noqa: E402

FIXTURES = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in FIX.glob("*.json")}


def replay(extra_status=None):
    index = {}
    for fx in FIXTURES.values():
        params = {k: str(x) for k, x in fx["request"]["params"].items() if not k.startswith("list")}
        index[(fx["request"]["path"], tuple(sorted(params.items())))] = fx

    def transport(method, url, params, headers):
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

    return transport


def cliente(**kw):
    return oc.OnpeClient(transport=replay(**kw), min_interval=0, log=lambda m: None)


ATE = {"ubigeo": "140103", "distrito": "ATE", "provincia": "LIMA", "departamento": "LIMA", "n1": "140000", "n2": "140100"}
AREQ = {"ubigeo": "040405", "distrito": "(distrito 040405)", "provincia": "(prov 040400)", "departamento": "(dep 040000)",
        "n1": "040000", "n2": "040400"}


def test_geo_y_nombres():
    c = cliente()
    filas = geo.cargar_distritos(c, "140100", Path(tempfile.mkdtemp()))
    assert len(filas) == 43
    assert geo.filtrar_por_nombre(filas, ["San_Isidro"])[0]["ubigeo"] == "140124"
    assert geo.filtrar_por_nombre(filas, ["Chorrillos"])[0]["ubigeo"] == "140108"
    try:
        geo.filtrar_por_nombre(filas, ["Atlantis"])
        assert False, "debia fallar con un distrito inexistente"
    except oc.OnpeError:
        pass


# --- Casos de ubigeo con problemas en el GeoJSON de ONPE (fase 3) -----------------------------------------
# DATOS SINTETICOS: reproducen la forma del problema, no los nombres reales. Nombres inventados a proposito.
def _geojson_sintetico(features):
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"ID": i, "DISTRITO": d, "PROVINCIA": "PROV PRUEBA",
                                           "DEPARTAMEN": "DEP PRUEBA"}, "geometry": None}
        for i, d in features]}


def _transporte_geo(geojson_por_provincia, mapa_calor_por_provincia, provincias_por_depto=None):
    """Transporte minimo: sirve el GeoJSON de una provincia y su mapa-calor; todo lo demas es 204."""
    def transport(method, url, params, headers):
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
    return transport


class _Captura(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.mensajes = []

    def emit(self, record):
        self.mensajes.append(record.getMessage())


def test_geo_distrito_sin_nombre_y_id_repetido():
    # Caso A (como 120113): mapa-calor lo lista pero el GeoJSON no trae ese ID.
    # Caso B (como 070916/070918): el GeoJSON repite un ID con dos nombres y falta el otro ID.
    gj = {"120100": _geojson_sintetico([("120101", "UNO"), ("120102", "DOS")]),
          "070900": _geojson_sintetico([("070901", "TRES"), ("070918", "CUATRO"), ("070918", "CINCO")])}
    mc = {"120100": ["120101", "120102", "120113"], "070900": ["070901", "070916", "070918"]}
    c = oc.OnpeClient(transport=_transporte_geo(gj, mc), min_interval=0, log=lambda m: None)
    cap = _Captura()
    logger = logging.getLogger("erm2026.geo")
    logger.addHandler(cap)
    try:
        a = {f["ubigeo"]: f for f in geo.cargar_distritos(c, "120100", Path(tempfile.mkdtemp()))}
        b = {f["ubigeo"]: f for f in geo.cargar_distritos(c, "070900", Path(tempfile.mkdtemp()))}
    finally:
        logger.removeHandler(cap)
    assert sorted(a) == ["120101", "120102", "120113"] and sorted(b) == ["070901", "070916", "070918"]
    assert a["120113"]["distrito"] == "SIN NOMBRE 120113", "no se adivina el nombre de un ID ausente"
    assert b["070916"]["distrito"] == "SIN NOMBRE 070916"
    assert b["070918"]["distrito"] == "CUATRO | CINCO (AMBIGUO)", b["070918"]["distrito"]
    assert a["120101"]["distrito"] == "UNO" and b["070901"]["distrito"] == "TRES", "los normales no cambian"
    avisos = [m for m in cap.mensajes if not m.startswith("Catalogo de ubigeos no encontrado")]
    assert len(avisos) == 3, cap.mensajes  # un aviso por cada caso problematico
    assert any(m.startswith("Catalogo de ubigeos no encontrado") for m in cap.mensajes), cap.mensajes
    try:
        geo.filtrar_por_nombre(list(b.values()), ["Paruro"])
        assert False, "debia fallar: ese nombre no existe en la tabla"
    except oc.OnpeError:
        pass


def test_geo_refrescar_cache():
    d = Path(tempfile.mkdtemp())
    mc = {"120100": ["120101", "120113"]}
    viejo = {"120100": _geojson_sintetico([("120101", "UNO")])}                      # falta 120113
    nuevo = {"120100": _geojson_sintetico([("120101", "UNO"), ("120113", "SEIS")])}  # ONPE lo corrige
    c1 = oc.OnpeClient(transport=_transporte_geo(viejo, mc), min_interval=0, log=lambda m: None)
    c2 = oc.OnpeClient(transport=_transporte_geo(nuevo, mc), min_interval=0, log=lambda m: None)
    assert {f["ubigeo"]: f["distrito"] for f in geo.cargar_distritos(c1, "120100", d)}["120113"] == "SIN NOMBRE 120113"
    # sin refrescar manda la cache, aunque ONPE ya haya corregido el GeoJSON
    assert {f["ubigeo"]: f["distrito"] for f in geo.cargar_distritos(c2, "120100", d)}["120113"] == "SIN NOMBRE 120113"
    # con refrescar se vuelve a leer y se sobrescribe la cache
    assert {f["ubigeo"]: f["distrito"] for f in geo.cargar_distritos(c2, "120100", d, refrescar=True)}["120113"] == "SEIS"
    assert {f["ubigeo"]: f["distrito"] for f in geo.cargar_distritos(c1, "120100", d)}["120113"] == "SEIS", \
        "la cache quedo actualizada"


# --- Rupturas de serie (paso 2): caida de votos entre cortes ----------------------------------------------
# Distrito 070101: PROGRESEMOS, nulos, blancos y emitidos son los valores REALES de los snapshots de Cusco regional
# (cortes 15-oct 05:10 y 16-oct 22:16). Los codigos de agrupacion y la fila "OTRAS" (= emitidos - resto) son
# SINTETICOS. Los demas distritos son inventados y sirven de control: lo normal no debe marcarse.
def _snap(directorio, ubigeo, distrito, fecha, filas, emitidos, problemas=(), actas=100.0):
    meta = {"cargo": "regional", "id_eleccion": 1, "ubigeo": ubigeo, "distrito": distrito, "fecha_actualizacion": fecha}
    tot = {"actasContabilizadas": actas, "totalActas": 10, "totalVotosEmitidos": emitidos}
    part = [{"codigoAgrupacionPolitica": c, "nombreAgrupacionPolitica": n, "totalVotosValidos": votos}
            for c, n, votos in filas]
    assert sum(votos for _, _, votos in filas) == emitidos, "el fixture debe cuadrar"
    nombre = f"regional_{ubigeo}_{fecha.replace('-', '').replace(':', '').replace('.', '')}.json"
    (Path(directorio) / nombre).write_text(
        json.dumps({"meta": meta, "totales": tot, "participantes": part, "problemas": list(problemas)}),
        encoding="utf-8")


def _snapshots_con_ruptura():
    d = Path(tempfile.mkdtemp())
    snaps = d / "snapshots"
    snaps.mkdir()
    c1, c2 = "2026-10-15T05:10:36.119Z", "2026-10-16T22:16:00.685Z"
    prog, otras, blanco, nulo = ("10", "PROGRESEMOS"), ("11", "OTRAS (sintetico)"), ("80", "VOTOS EN BLANCO"), ("81", "VOTOS NULOS")
    # 070101: ruptura real (la fila de PROGRESEMOS sigue con 0 votos)
    _snap(snaps, "070101", "DISTRITO REAL 1", c1, [(*prog, 8782), (*otras, 55451), (*blanco, 2375), (*nulo, 8081)], 74689)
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


def test_rupturas_deteccion_y_marcas():
    _, snaps = _snapshots_con_ruptura()
    df = analytics.cargar_snapshots(snaps)
    rup = analytics.detectar_rupturas(df)
    assert list(rup["ubigeo"]) == ["070101", "070104"], list(rup["ubigeo"])  # ni el normal ni el de un corte
    r1, r4 = rup.iloc[0], rup.iloc[1]
    assert (r1["codigo_agrupacion"], r1["votos_previo"], r1["votos_actual"], r1["dif_votos"]) == ("10", 8782, 0, -8782)
    assert r1["nulos_dif"] == 8782 and bool(r1["coincide_con_nulos"]) and r1["emitidos_dif"] == 0
    assert not bool(r1["ausente_en_corte_actual"])
    assert r4["dif_votos"] == -500 and r4["nulos_dif"] == 500 and bool(r4["ausente_en_corte_actual"])
    assert "causa por confirmar" in r1["nota"], "no se afirma la causa"
    # marca de serie: TODAS las filas de la serie rota (070101: 2 cortes; 070104: solo el corte donde existia la fila)
    m = analytics.marcar_rupturas(df, rup)
    marcadas = m[m["ruptura_serie"]]
    assert sorted(zip(marcadas["ubigeo"], marcadas["codigo_agrupacion"])) == [("070101", "10"), ("070101", "10"), ("070104", "10")]
    assert not m.loc[m["ubigeo"].isin(["070102", "070103"]), "ruptura_serie"].any()
    # sin datos: DataFrame vacio con las columnas esperadas
    vacio = analytics.detectar_rupturas(analytics.pd.DataFrame())
    assert vacio.empty and list(vacio.columns) == analytics.COLUMNAS_RUPTURA


def test_rupturas_en_evolucion_ranking_y_main():
    d, snaps = _snapshots_con_ruptura()
    df = analytics.cargar_snapshots(snaps)
    ev = analytics.evolucion_por_distrito(df, "regional")  # sin pasar rupturas: las calcula solo
    f1 = ev[(ev["ubigeo"] == "070101") & (ev["agrupacion"] == "PROGRESEMOS")]
    f2 = ev[(ev["ubigeo"] == "070102") & (ev["agrupacion"] == "PROGRESEMOS")]
    assert len(f1) == 1 and bool(f1["cruza_ruptura"].iloc[0]) and int(f1["dif_votos"].iloc[0]) == -8782
    assert len(f2) == 1 and not bool(f2["cruza_ruptura"].iloc[0]) and int(f2["dif_votos"].iloc[0]) == 50
    rk = analytics.ranking_ultimo_corte(df, "regional")
    pr = rk[rk["codigo_agrupacion"] == "10"].iloc[0]
    # ultimo corte: 070101 -> 0, 070102 -> 150, 070103 -> 70 (070104 ya no tiene fila de PROGRESEMOS)
    assert int(pr["votos"]) == 220 and int(pr["distritos"]) == 3 and int(pr["distritos_con_ruptura"]) == 1
    assert analytics.main(["--data-dir", str(d)]) == 0
    out = (d / "rupturas.csv").read_text(encoding="utf-8").splitlines()
    assert len(out) == 3 and out[0].startswith("cargo,ubigeo,distrito"), out  # encabezado + 2 rupturas
    assert "ruptura_serie" in (d / "consolidado_votos.csv").read_text(encoding="utf-8").splitlines()[0]


# --- Lectura partida, reintentos y cuarentena (paso 3) -------------------------------------------------------
# Cliente falso (sin HTTP): sirve guiones de respuestas por distrito; la ultima respuesta se repite. Datos sinteticos.
def _totales(emitidos, fecha, validos=None):
    return {"contabilizadas": 10, "enviadasJee": 0, "pendientesJee": 0, "totalActas": 10, "actasContabilizadas": 100.0,
            "totalVotosEmitidos": emitidos, "totalVotosValidos": emitidos - 100 if validos is None else validos,
            "fechaActualizacion": fecha}


def _votos(a, b, blanco=60, nulo=40, pct=True):
    """Filas como las de ONPE: dos agrupaciones + blancos (80) + nulos (81). Con pct=False el % valido sale en 0."""
    va = a + b
    return [{"codigoAgrupacionPolitica": "10", "nombreAgrupacionPolitica": "AAA", "totalVotosValidos": a,
             "porcentajeVotosValidos": a / va * 100 if pct else 0},
            {"codigoAgrupacionPolitica": "11", "nombreAgrupacionPolitica": "BBB", "totalVotosValidos": b,
             "porcentajeVotosValidos": b / va * 100 if pct else 0},
            {"codigoAgrupacionPolitica": "80", "nombreAgrupacionPolitica": "VOTOS EN BLANCO", "totalVotosValidos": blanco},
            {"codigoAgrupacionPolitica": "81", "nombreAgrupacionPolitica": "VOTOS NULOS", "totalVotosValidos": nulo}]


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

    def last_update(self):
        return {"fechaProceso": self.tx}

    def active_process(self):
        return {"id": 1, "acronimo": "ERM2026"}

    def elections_menu(self, process_id):
        return [{"idEleccion": 1, "nombre": "REGIONAL"}]

    def totales(self, id_eleccion, tipo_filtro, ambito=1, depto=None, prov=None, dist=None):
        return self._sig(self.t[dist], self.n_t, dist)

    def participantes_ubicacion(self, cargo, tipo_filtro, n1=None, n2=None, n3=None, ambito=1):
        return self._sig(self.v[n3], self.n_v, n3)


def _dist(ubigeo, nombre):
    return {"ubigeo": ubigeo, "distrito": nombre, "provincia": "PROV", "departamento": "DEP", "n1": "990000", "n2": "990100"}


T1, T2 = "2026-10-17T16:50:00.000Z", "2026-10-17T17:00:00.000Z"
D1, D2 = _dist("990101", "DIST UNO"), _dist("990102", "DIST DOS")


def test_poller_lectura_partida_reintenta_y_adopta_el_corte_nuevo():
    # ONPE publica un corte nuevo entre la peticion de totales (T1) y la de votos: filas > total emitido.
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1), _totales(1010, T2)], [_votos(610, 300), _votos(610, 300)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, d / "snapshots")
    assert r["guardados"] == 1 and r["cuarentena"] == 0 and r["con_problemas"] == 0, r
    assert c.n_v["990101"] == 2 and c.n_t["990101"] == 2, "1 lectura + 1 reintento (totales y votos)"
    snaps = list((d / "snapshots").glob("*.json"))
    assert len(snaps) == 1 and "20261017T170000Z" in snaps[0].name, "se guarda el corte NUEVO, no el viejo"
    assert not (d / "cuarentena").exists()
    assert estado.ultimo_corte("regional:990101") == T2 and not estado.es_pendiente("regional:990101")


def test_poller_lectura_partida_persistente_va_a_cuarentena_y_se_reintenta():
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1)], [_votos(610, 300)])      # siempre partida
    c.poner("990102", [_totales(1000, T1)], [_votos(600, 300)])      # normal
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r1 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")
    assert (r1["guardados"], r1["cuarentena"]) == (1, 1), r1
    assert c.n_v["990101"] == 3 and c.n_t["990101"] == 3, "1 lectura + 2 reintentos"
    assert [p.name.split("_")[1] for p in (d / "snapshots").glob("*.json")] == ["990102"], "la partida NO entra a snapshots/"
    cuar = list((d / "cuarentena").glob("*.json"))
    assert len(cuar) == 1 and "990101" in cuar[0].name
    assert any("[ERROR]" in x for x in json.loads(cuar[0].read_text(encoding="utf-8"))["problemas"])
    assert estado.ultimo_corte("regional:990101") is None, "no se da por vista"
    assert Estado(d / "estado.json").es_pendiente("regional:990101"), "el pendiente sobrevive en el checkpoint"
    assert estado.datos["ultima_transmision"] == c.TX
    # misma transmision: NO se omite el ciclo y solo se reintenta la pendiente (990102 no se vuelve a pedir)
    r2 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")
    assert not r2["omitido"] and (r2["guardados"], r2["cuarentena"]) == (0, 1), r2
    assert c.n_t["990102"] == 1, "las unidades ya guardadas no se tocan"
    # ONPE ya sirve una lectura coherente: se guarda, deja de ser pendiente y el ciclo vuelve a omitirse
    c.v["990101"], c.n_v["990101"] = [_votos(600, 300)], 0
    r3 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")
    assert (r3["guardados"], r3["cuarentena"]) == (1, 0), r3
    assert sorted(p.name.split("_")[1] for p in (d / "snapshots").glob("*.json")) == ["990101", "990102"]
    assert not estado.es_pendiente("regional:990101") and c.n_t["990102"] == 1
    assert poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")["omitido"]


def test_poller_aviso_no_provoca_reintentos():
    # % validos en 0 (distritos como 120612): sumas correctas, solo AVISO. Un reintento no lo arreglaria.
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1)], [_votos(600, 300, pct=False)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, d / "snapshots")
    assert (r["guardados"], r["con_problemas"], r["cuarentena"]) == (1, 1, 0), r
    assert c.n_v["990101"] == 1 and c.n_t["990101"] == 1, "sin reintentos"
    assert not (d / "cuarentena").exists() and not estado.datos["pendientes"]


def test_analytics_separa_error_de_aviso():
    d = Path(tempfile.mkdtemp())
    snaps = d / "snapshots"
    snaps.mkdir()
    f = [("10", "AAA", 600), ("11", "BBB", 300), ("80", "VOTOS EN BLANCO", 60), ("81", "VOTOS NULOS", 40)]
    _snap(snaps, "070201", "CON ERROR", "2026-10-17T17:00:00.000Z", f, 1000,
          problemas=["[ERROR] suma_emitidos: suma de todas las filas=1010 != totalVotosEmitidos=1000"])
    _snap(snaps, "070202", "SOLO AVISO", "2026-10-17T17:00:00.000Z", f, 1000,
          problemas=["[AVISO] suma_pct_validos: suma % validos=0.000"])
    _snap(snaps, "070203", "LIMPIO", "2026-10-17T17:00:00.000Z", f, 1000)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert analytics.main(["--data-dir", str(d)]) == 0
    assert "1 snapshot(s) con ERROR de validacion y 1 solo con AVISO" in buf.getvalue(), buf.getvalue()[:400]
    df = analytics.cargar_snapshots(snaps)
    assert df.groupby("distrito")["con_error"].any().to_dict() == {"CON ERROR": True, "SOLO AVISO": False, "LIMPIO": False}


# --- Recorrido por departamento y transmision vista por alcance (paso 3b) -----------------------------------
def test_resolver_departamento():
    assert geo.resolver_departamento("Cusco") == "070000" and geo.resolver_departamento("CUSCO") == "070000"
    assert geo.resolver_departamento("La Libertad") == "120000" and geo.resolver_departamento("la_libertad") == "120000"
    assert geo.resolver_departamento("07") == "070000" and geo.resolver_departamento("7") == "070000"
    assert geo.resolver_departamento("070000") == "070000" and geo.resolver_departamento(70000) == "070000"
    assert geo.resolver_departamento("40000") == "040000", "ONPE a veces entrega el codigo sin el cero inicial"
    assert geo.resolver_departamento("Callao") == "240000", "codigos de ONPE, no de INEI"
    for malo in ("070100", "990000", "Atlantis", "", "1234567"):
        try:
            geo.resolver_departamento(malo)
            assert False, f"{malo!r} debia fallar"
        except oc.OnpeError:
            pass


def _geo_depto():
    gj = {"070100": _geojson_sintetico([("070101", "UNO"), ("070102", "DOS")]),
          "070200": _geojson_sintetico([("070201", "TRES")])}
    mc = {"070100": ["070101", "070102"], "070200": ["070201"]}
    return gj, mc


def test_departamento_junta_todas_sus_provincias():
    gj, mc = _geo_depto()
    c = oc.OnpeClient(transport=_transporte_geo(gj, mc, {"070000": ["070200", "070100"]}), min_interval=0, log=lambda m: None)
    cache = Path(tempfile.mkdtemp())
    filas = geo.cargar_distritos_departamento(c, "cusco", cache)
    assert [f["ubigeo"] for f in filas] == ["070101", "070102", "070201"], "orden por provincia y distrito"
    assert {(f["ubigeo"], f["n1"], f["n2"]) for f in filas} == {
        ("070101", "070000", "070100"), ("070102", "070000", "070100"), ("070201", "070000", "070200")}
    assert (cache / "distritos_070100.json").exists() and (cache / "distritos_070200.json").exists()
    # ONPE sin provincias para ese departamento -> error claro, no una lista vacia
    c2 = oc.OnpeClient(transport=_transporte_geo(gj, mc, {}), min_interval=0, log=lambda m: None)
    try:
        geo.cargar_distritos_departamento(c2, "cusco", Path(tempfile.mkdtemp()))
        assert False, "debia fallar"
    except oc.OnpeError as e:
        assert "070000" in str(e) and "CUSCO" in str(e)
    # una provincia de otro departamento en la respuesta se ignora (no se mezclan departamentos)
    gj["140100"] = _geojson_sintetico([("140101", "OTRO")])
    mc["140100"] = ["140101"]
    c3 = oc.OnpeClient(transport=_transporte_geo(gj, mc, {"070000": ["070100", "140100"]}), min_interval=0, log=lambda m: None)
    assert [f["ubigeo"] for f in geo.cargar_distritos_departamento(c3, "070000", Path(tempfile.mkdtemp()))] == ["070101", "070102"]


def test_transmision_vista_por_alcance():
    c = _ClienteFalso()
    for ub in ("990101", "990102"):
        c.poner(ub, [_totales(1000, T1)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    a, b, ambos = (poller.alcance_de(["regional"], x) for x in ([D1], [D2], [D1, D2]))
    assert len({a, b, ambos}) == 3 and ambos == poller.alcance_de(["regional"], [D2, D1]), "distinto por unidades; sin orden"
    assert poller.alcance_de(["regional"], [D1]) != poller.alcance_de(["provincial"], [D1]), "el cargo tambien cuenta"
    snaps = d / "snapshots"
    r1 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps, alcance=a)
    assert r1["guardados"] == 1, r1
    # MISMA transmision, OTRO alcance: antes se omitia sola (marca global); ahora se ejecuta
    r2 = poller.ejecutar_ciclo(c, [D2], ["regional"], estado, snaps, alcance=b)
    assert not r2["omitido"] and r2["guardados"] == 1, r2
    assert poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps, alcance=a)["omitido"], "mismo alcance: se omite"
    r4 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, snaps, alcance=ambos)
    assert not r4["omitido"] and r4["sin_cambios"] == 2, "el alcance completo no se da por visto por haber corrido partes"
    assert estado.datos["ultima_transmision"] is None, "la marca global (sin alcance) no se toca"
    assert Estado(d / "estado.json").transmision(a) == c.TX and Estado(d / "estado.json").transmision(ambos) == c.TX
    # una pendiente de OTRO alcance no impide omitir este
    c.poner("990101", [_totales(1000, T1)], [_votos(610, 300)])           # D1 partida para siempre
    estado.datos["unidades"].pop("regional:990101")
    c.tx = "2026-10-17T17:10:00.000Z"
    assert poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps, alcance=a)["cuarentena"] == 1
    assert poller.ejecutar_ciclo(c, [D2], ["regional"], estado, snaps, alcance=b)["guardados"] == 0
    assert poller.ejecutar_ciclo(c, [D2], ["regional"], estado, snaps, alcance=b)["omitido"], "pendiente ajena: se omite"


class _ClienteDepto(_ClienteFalso):
    """Agrega lo que main() usa para descubrir provincias y distritos de un departamento."""
    def __init__(self):
        super().__init__()
        gj, mc = _geo_depto()
        self.geo, self.mc, self.provs = gj, mc, {"070000": ["070100", "070200"]}

    def participacion_ubigeos_total(self, tipo_filtro="ambito_geografico", ambito=1, n01=None, n02=None):
        return [{"ubigeoNivel02": p} for p in self.provs.get(n01, [])]

    def geodata(self, kind, code):
        return self.geo.get(code)

    def mapa_calor(self, id_eleccion, tipo_filtro, n01=None, n02=None, n03=None, ambito=1):
        return [{"ubigeoNivel03": u} for u in self.mc.get(n02, [])]


def _main(argv, cliente):
    """poller.main con el cliente falso y sin dejar manejadores de log colgados en el logger raiz."""
    raiz, antes, original = logging.getLogger(), list(logging.getLogger().handlers), poller.OnpeClient
    poller.OnpeClient = lambda log=None: cliente
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            return poller.main(argv)
    finally:
        poller.OnpeClient = original
        for h in raiz.handlers[:]:
            if h not in antes:
                raiz.removeHandler(h)
                h.close()


def test_main_departamento_de_punta_a_punta():
    c = _ClienteDepto()
    for ub in ("070101", "070102", "070201"):
        c.poner(ub, [_totales(1000, T1)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    base = ["--una-vez", "--data-dir", str(d)]
    assert _main(["--departamento", "cusco", "--cargos", "regional"] + base, c) == 0
    nombres = sorted(p.name.split("_")[1] for p in (d / "snapshots").glob("*.json"))
    assert nombres == ["070101", "070102", "070201"], "las dos provincias en un solo ciclo"
    assert len(json.loads((d / "estado.json").read_text(encoding="utf-8"))["transmisiones"]) == 1
    # misma transmision y mismo alcance: se omite (no se vuelve a pedir nada)
    antes = dict(c.n_t)
    assert _main(["--departamento", "Cusco", "--cargos", "regional"] + base, c) == 0 and c.n_t == antes
    # otro alcance (se suma el cargo provincial): NO se omite aunque la transmision sea la misma
    assert _main(["--departamento", "070000", "--cargos", "regional", "provincial"] + base, c) == 0
    assert len(list((d / "snapshots").glob("provincial_*.json"))) == 3
    # argumentos incompatibles y departamento invalido: error claro, sin tocar la red
    for malos in (["--departamento", "cusco", "--provincia", "070100"], ["--departamento", "cusco", "--distritos", "UNO"]):
        try:
            _main(malos + base, c)
            assert False, "debia rechazarse"
        except SystemExit as e:
            assert e.code == 2
    assert _main(["--departamento", "Atlantis"] + base, c) == 2


# --- validar.py: snapshots vs totales oficiales agregados (paso 5) -------------------------------------------
# Los totales y votos OFICIALES son respuestas reales de ONPE (provincial de Lima 140100, regional de Arequipa
# 040000); los distritos son sinteticos y suman exactamente esas cifras repartidas en 3 partes.
def _partir(x, n=3):
    base = int(x) // n
    return [base] * (n - 1) + [int(x) - base * (n - 1)]


def _oficial_real():
    pt, pp = FIXTURES["totales_municipal_prov"]["body"]["data"], FIXTURES["participantes_ubic_municipal_prov"]["body"]["data"]
    rt, rp = FIXTURES["totales_regional_depto"]["body"]["data"], FIXTURES["participantes_ubic_regional_depto"]["body"]["data"]
    return {("provincial", "140100"): (pt, pp), ("regional", "040000"): (rt, rp)}


def _escribir_snapshot(directorio, cargo, ubigeo, distrito, provincia, departamento, fecha, totales, filas):
    meta = {"cargo": cargo, "id_eleccion": oc.ROUTES[cargo]["idEleccion"], "ubigeo": ubigeo, "distrito": distrito,
            "provincia": provincia, "departamento": departamento, "tipo_filtro": "ubigeo_nivel_03",
            "fecha_actualizacion": fecha}
    nombre = f"{cargo}_{ubigeo}_{fecha_compacta(fecha)}.json"
    (Path(directorio) / nombre).write_text(json.dumps(
        {"meta": meta, "totales": totales, "participantes": filas, "problemas": []}), encoding="utf-8")


class _ClienteValidar:
    """Cliente falso: ubigeos/geodata para los distritos esperados y respuestas oficiales por (cargo, grupo)."""
    def __init__(self, oficial, provs, geo_, mc):
        self.oficial, self.provs, self.geo, self.mc, self.pedidos = oficial, provs, geo_, mc, []

    def participacion_ubigeos_total(self, tipo_filtro="ambito_geografico", ambito=1, n01=None, n02=None):
        return [{"ubigeoNivel02": p} for p in self.provs.get(n01, [])]

    def geodata(self, kind, code):
        return self.geo.get(code)

    def mapa_calor(self, id_eleccion, tipo_filtro, n01=None, n02=None, n03=None, ambito=1):
        return [{"ubigeoNivel03": u} for u in self.mc.get(n02, [])]

    def _clave(self, id_eleccion_o_cargo, depto, prov):
        cargo = {3: "provincial", 1: "regional"}.get(id_eleccion_o_cargo, id_eleccion_o_cargo)
        return cargo, norm6(prov) if prov else norm6(depto)

    def totales(self, id_eleccion, tipo_filtro, ambito=1, depto=None, prov=None, dist=None):
        cargo, grupo = self._clave(id_eleccion, depto, prov)
        self.pedidos.append(("totales", cargo, grupo, tipo_filtro))
        return self.oficial[(cargo, grupo)][0]

    def participantes_ubicacion(self, cargo, tipo_filtro, n1=None, n2=None, n3=None, ambito=1):
        _, grupo = self._clave(cargo, n1, n2)
        self.pedidos.append(("participantes", cargo, grupo, tipo_filtro))
        return self.oficial[(cargo, grupo)][1]


def _armar_validacion(fecha_snaps=None, restar=0, omitir=(), provincia_extra=False, oficial_none=(), votos_oficial_extra=0,
                      snapshots_extra=False):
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
        oficial[("provincial", "140100")] = (oficial[("provincial", "140100")][0], [
            dict(r, totalVotosValidos=r["totalVotosValidos"] + (votos_oficial_extra if k == 0 else 0))
            for k, r in enumerate(oficial[("provincial", "140100")][1])])
    for clave in oficial_none:
        oficial[clave] = (None, None)
    provs = {"040000": ["040100"]}
    if provincia_extra:
        provs["040000"].append("040200")
        geo_["040200"] = _geojson_sintetico([("040201", "OTRO UNO"), ("040202", "OTRO DOS")])
        mc["040200"] = ["040201", "040202"]
        if snapshots_extra:  # la provincia "extra" SI tiene snapshots, con votos que no estan en el oficial del grupo
            t_reg = dict(oficial[("regional", "040000")][0], **{c: 100 for c in validar.CAMPOS}, fechaActualizacion=fecha_snaps)
            fila = [{"codigoAgrupacionPolitica": "143", "nombreAgrupacionPolitica": "EXTRA", "totalVotosValidos": 100}]
            for ub in ("040201", "040202"):
                _escribir_snapshot(d / "snapshots", "regional", ub, f"OTRO {ub[-2:]}", "PROV", "DEP", fecha_snaps, t_reg, fila)
    return d, _ClienteValidar(oficial, provs, geo_, mc)


def _validar(d, cliente, **kw):
    filas, interrumpido = validar.validar_grupos(cliente, d / "snapshots", ["provincial", "regional"], d / "ubigeos", **kw)
    assert not interrumpido
    return {(f["cargo"], f["grupo"]): f for f in filas}


def test_validar_ok_con_totales_reales_de_onpe():
    d, c = _armar_validacion()
    r = _validar(d, c)
    assert {k: f["estado"] for k, f in r.items()} == {("provincial", "140100"): "OK", ("regional", "040000"): "OK"}
    f = r[("provincial", "140100")]
    assert (f["distritos"], f["esperados"], f["faltan"]) == (3, 3, 0) and f["fecha_oficial"].startswith("2026-10-12")
    assert all(f[f"dif_{x}"] == 0 for x in validar.CAMPOS) and f["agrupaciones_con_dif"] == 0
    assert sorted(c.pedidos) == [("participantes", "provincial", "140100", "ubigeo_nivel_02"),
                                 ("participantes", "regional", "040000", "ubigeo_nivel_01"),
                                 ("totales", "provincial", "140100", "ubigeo_nivel_02"),
                                 ("totales", "regional", "040000", "ubigeo_nivel_01")], "2 peticiones por grupo, en su nivel"


def test_validar_clasifica_desfase_error_aviso():
    fecha_of = _oficial_real()[("provincial", "140100")][0]["fechaActualizacion"]
    casos = {"DESFASE": "2026-10-12T20:00:00.000Z",   # snapshots mas viejos que el oficial: hay que recapturar
             "ERROR": fecha_of,                       # mismo corte y no cuadra: inconsistencia real
             "AVISO": "2026-10-12T22:00:00.000Z"}     # oficial anterior a los snapshots: no comparable ahora
    for esperado, fecha in casos.items():
        d, c = _armar_validacion(fecha_snaps=fecha, restar=5)
        r = _validar(d, c)
        for clave, f in r.items():
            assert f["estado"] == esperado, (esperado, clave, f["estado"])
            assert f["dif_totalVotosEmitidos"] == -5 and f["dif_totalVotosValidos"] == -5 and f["dif_totalActas"] == 0
            assert f["agrupaciones_con_dif"] == 1 and f["max_abs_dif_votos"] == 5 and "-5" in f["detalle"]
    # una coincidencia exacta es concluyente aunque los snapshots sean de otro corte
    d, c = _armar_validacion(fecha_snaps="2026-10-12T20:00:00.000Z")
    assert {f["estado"] for f in _validar(d, c).values()} == {"OK"}
    # totales iguales pero votos por agrupacion distintos: tambien es ERROR (no basta comparar totales)
    d, c = _armar_validacion(votos_oficial_extra=7)
    f = _validar(d, c)[("provincial", "140100")]
    assert f["estado"] == "ERROR" and all(f[f"dif_{x}"] == 0 for x in validar.CAMPOS) and f["agrupaciones_con_dif"] == 1


def test_validar_incompleto_sin_oficial_y_exclusiones():
    # falta un distrito: INCOMPLETO y NO se piden los totales oficiales
    d, c = _armar_validacion(omitir=("140103", "040103"))
    r = _validar(d, c)
    assert {f["estado"] for f in r.values()} == {"INCOMPLETO"} and c.pedidos == []
    f = r[("provincial", "140100")]
    assert (f["distritos"], f["esperados"], f["faltan"]) == (2, 3, 1) and "DIST 03" in f["detalle"]
    # una provincia entera sin snapshots: INCOMPLETO con la pista de --excluir-provincias
    d, c = _armar_validacion(provincia_extra=True)
    f = _validar(d, c)[("regional", "040000")]
    assert f["estado"] == "INCOMPLETO" and f["faltan"] == 2 and "--excluir-provincias regional:040200" in f["detalle"]
    assert _validar(d, c, excluir={"regional": {"040200"}})[("regional", "040000")]["estado"] == "OK"
    # la provincia excluida SI tiene snapshots: sin excluir distorsionan la suma (ERROR); excluida se ignora por completo
    d, c = _armar_validacion(provincia_extra=True, snapshots_extra=True)
    assert _validar(d, c)[("regional", "040000")]["estado"] == "ERROR"
    f = _validar(d, c, excluir={"regional": {"040200"}})[("regional", "040000")]
    assert f["estado"] == "OK" and f["distritos"] == 3 and f["esperados"] == 3 and f["dif_totalVotosEmitidos"] == 0
    # ONPE no publica ese nivel (204): SIN_OFICIAL, sin afectar al otro grupo
    d, c = _armar_validacion(oficial_none=(("provincial", "140100"),))
    r = _validar(d, c)
    assert r[("provincial", "140100")]["estado"] == "SIN_OFICIAL" and r[("regional", "040000")]["estado"] == "OK"


def _main_validar(argv, cliente):
    raiz, antes, original = logging.getLogger(), list(logging.getLogger().handlers), validar.OnpeClient
    validar.OnpeClient = lambda log=None: cliente
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            codigo = validar.main(argv)
    finally:
        validar.OnpeClient = original
        for h in raiz.handlers[:]:
            if h not in antes:
                raiz.removeHandler(h)
                h.close()
    return codigo, buf.getvalue()


def test_validar_main_csv_filtros_y_codigos_de_salida():
    d, c = _armar_validacion()
    codigo, salida = _main_validar(["--data-dir", str(d)], c)
    assert codigo == 0 and "OK" in salida
    csvs = list((d / "validacion").glob("validacion_*.csv"))
    assert len(csvs) == 1
    filas = list(__import__("csv").DictReader(csvs[0].open(encoding="utf-8")))
    assert list(filas[0].keys()) == validar.COLUMNAS_CSV and [f["estado"] for f in filas] == ["OK", "OK"]
    # filtro por departamento: ONPE usa 140000 (Lima) y 040000 (Arequipa)
    d, c = _armar_validacion()
    assert _main_validar(["--data-dir", str(d), "--departamento", "arequipa"], c)[0] == 0
    assert {p[1:3] for p in c.pedidos} == {("regional", "040000")}
    d, c = _armar_validacion()
    assert _main_validar(["--data-dir", str(d), "--departamento", "140000"], c)[0] == 0
    assert {p[1:3] for p in c.pedidos} == {("provincial", "140100")}
    # con ERROR el codigo de salida es 1 y la salida lo explica
    d, c = _armar_validacion(restar=5)
    codigo, salida = _main_validar(["--data-dir", str(d)], c)
    assert codigo == 1 and "[ERROR] provincial 140100" in salida and "totalVotosEmitidos-5" in salida
    # DESFASE no es un error de los datos: codigo 0, pero avisa que hay que recapturar
    d, c = _armar_validacion(fecha_snaps="2026-10-12T20:00:00.000Z", restar=5)
    codigo, salida = _main_validar(["--data-dir", str(d)], c)
    assert codigo == 0 and "desfasados" in salida and "Recaptura" in salida
    # desafio anti-bots: se detiene (no se evade), conserva lo ya validado y sale con 2
    d, c = _armar_validacion()
    original = c.totales

    def totales(id_eleccion, *a, **k):
        if id_eleccion == 1:
            raise oc.ChallengeDetected("prueba")
        return original(id_eleccion, *a, **k)
    c.totales = totales
    codigo, salida = _main_validar(["--data-dir", str(d)], c)
    assert codigo == 2 and "[ERROR]" not in salida and "1 grupo(s)" in salida
    # argumentos invalidos
    d, c = _armar_validacion()
    try:
        _main_validar(["--data-dir", str(d), "--excluir-provincias", "malo"], c)
        assert False, "debia rechazarse"
    except SystemExit as e:
        assert e.code == 2
    assert _main_validar(["--data-dir", str(d), "--departamento", "atlantis"], c)[0] == 2
    assert _main_validar(["--data-dir", str(tempfile.mkdtemp())], c)[0] == 2, "sin snapshots no hay nada que validar"


def test_ciclo_checkpoint_y_validacion():
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    c = cliente()
    r1 = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots")
    assert r1["guardados"] == 1 and r1["con_problemas"] == 0, r1
    snaps = list((d / "snapshots").glob("*.json"))
    assert len(snaps) == 1 and "20261012T210031Z" in snaps[0].name
    meta = json.loads(snaps[0].read_text(encoding="utf-8"))["meta"]
    assert meta["ubigeo"] == "140103" and meta["cargo"] == "provincial" and meta["id_eleccion"] == 3
    r2 = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots")
    assert r2["omitido"], "misma transmision: no debe volver a descargar"
    estado.datos["ultima_transmision"] = None
    r3 = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots")
    assert r3["guardados"] == 0 and r3["sin_cambios"] == 1, r3
    r4 = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots", forzar=True)
    assert r4["guardados"] == 1


def test_regional_y_analytics():
    d = Path(tempfile.mkdtemp())
    c = cliente()
    for cargo, dist in (("provincial", ATE), ("regional", AREQ)):
        est = Estado(d / f"estado_{cargo}.json")
        r = poller.ejecutar_ciclo(c, [dist], [cargo], est, d / "snapshots")
        assert r["guardados"] == 1 and r["con_problemas"] == 0, (cargo, r)
    df = analytics.cargar_snapshots(d / "snapshots")
    assert set(df["cargo"]) == {"provincial", "regional"}
    assert df.groupby("cargo")["ubigeo"].nunique().to_dict() == {"provincial": 1, "regional": 1}
    esp = df[df["es_blanco"] | df["es_nulo"]]
    assert len(esp) == 4, "2 filas especiales por cargo"
    r = analytics.ranking_ultimo_corte(df, "provincial")
    t = FIXTURES["d_totales_E3_140103"]["body"]["data"]
    assert int(r["votos"].sum()) == t["totalVotosValidos"], "el ranking no incluye blancos ni nulos"


def test_lider_ignora_especiales_y_orden():
    filas = FIXTURES["participantes_provincia"]["body"]["data"]      # viene sin ordenar por votos
    assert filas[0]["totalVotosValidos"] != max(r["totalVotosValidos"] for r in filas)
    assert poller.lider(filas)["totalVotosValidos"] == max(r["totalVotosValidos"] for r in filas)
    con_blancos = [dict(codigoAgrupacionPolitica="80", nombreAgrupacionPolitica="VOTOS EN BLANCO",
                        totalVotosValidos=10**9)] + filas
    assert poller.lider(con_blancos)["nombreAgrupacionPolitica"] != "VOTOS EN BLANCO"


def test_desafio_detiene_el_ciclo():
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    c = cliente(extra_status=("/resumen-general/totales", 202, {"x-amzn-waf-action": "challenge"}))
    r = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots")
    assert r["guardados"] == 0 and estado.datos["ultima_transmision"] is None


# --- Fase 4: consejero regional (idEleccion 2) y municipal distrital (idEleccion 4) ---------------------------
# Fixtures f4_*: respuestas REALES de ONPE del 18-oct-2026 (consejero: provincia 060600 y distrito 060601;
# distrital: distrito 140133). Los distritos de las pruebas de validar son sinteticos y suman el oficial real.
D_CONSEJERO = {"ubigeo": "060601", "distrito": "CHOTA", "provincia": "CHOTA", "departamento": "CAJAMARCA",
               "n1": "060000", "n2": "060600"}
D_DISTRITAL = {"ubigeo": "140133", "distrito": "JESUS MARIA", "provincia": "LIMA", "departamento": "LIMA",
               "n1": "140000", "n2": "140100"}
D_CERCADO = {"ubigeo": "140101", "distrito": "LIMA", "provincia": "LIMA", "departamento": "LIMA",
             "n1": "140000", "n2": "140100"}


def test_rutas_consejero_y_distrital():
    assert oc.ROUTES["consejero"] == {"path": "/eleccion-consejero/participantes-ubicacion-geografica-nombre", "idEleccion": 2}
    assert oc.ROUTES["distrital"] == {"path": "/eleccion-distrital/participantes-ubicacion-geografica-nombre", "idEleccion": 4}
    assert validar.NIVEL["consejero"] == validar.NIVEL["distrital"] == "ubigeo_nivel_02"
    assert validar.grupo_de("consejero", "060601") == "060600" and validar.grupo_de("distrital", "140133") == "140100"
    assert validar.grupo_de("regional", "060601") == "060000" and validar.grupo_de("provincial", "060601") == "060600"


def test_poller_consejero_y_distrital_con_respuestas_reales():
    d = Path(tempfile.mkdtemp())
    c = cliente()
    esperado = {"consejero": (D_CONSEJERO, 2, "MOVIMIENTO POLITICO REGIONAL CAJAMARCA RENACE", 6350, 25624),
                "distrital": (D_DISTRITAL, 4, "PARTIDO DEMOCRÁTICO SOMOS PERÚ", 25300, 89307)}
    for cargo, (dist, id_eleccion, lider_esperado, votos_lider, validos) in esperado.items():
        est = Estado(d / f"estado_{cargo}.json")
        r = poller.ejecutar_ciclo(c, [dist], [cargo], est, d / "snapshots")
        assert r == {"guardados": 1, "sin_cambios": 0, "iguales": 0, "vacios": 0, "con_problemas": 0,
                     "cuarentena": 0, "omitido": False, "bloqueado": False}, (cargo, r)
        ruta = next((d / "snapshots").glob(f"{cargo}_{dist['ubigeo']}_*.json"))
        snap = json.loads(ruta.read_text(encoding="utf-8"))
        assert snap["meta"]["cargo"] == cargo and snap["meta"]["id_eleccion"] == id_eleccion
        assert snap["problemas"] == [], "las sumas del distrito cuadran con sus totales"
        top = poller.lider(snap["participantes"])
        assert (top["nombreAgrupacionPolitica"], top["totalVotosValidos"]) == (lider_esperado, votos_lider)
        assert snap["totales"]["totalVotosValidos"] == validos
        assert {str(f["codigoAgrupacionPolitica"]) for f in snap["participantes"]} >= {"80", "81"}


def test_poller_distrital_sin_datos_es_vacio():
    """Un distrito sin eleccion distrital (el cercado) responde 204: cuenta como vacio, no como error.
    El 204 se simula (no hay fixture): el de 140101 a nivel distrito aun no esta capturado."""
    d = Path(tempfile.mkdtemp())
    est = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(cliente(), [D_CERCADO, D_DISTRITAL], ["distrital"], est, d / "snapshots")
    assert (r["guardados"], r["vacios"], r["con_problemas"], r["cuarentena"]) == (1, 1, 0, 0), r
    assert [p.name.split("_")[1] for p in (d / "snapshots").glob("*.json")] == ["140133"]


def test_main_acepta_los_cargos_de_la_fase_4():
    c = _ClienteDepto()
    for ub in ("070101", "070102", "070201"):
        c.poner(ub, [_totales(1000, T1)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    base = ["--una-vez", "--data-dir", str(d)]
    assert _main(["--departamento", "cusco", "--cargos", "consejero", "distrital"] + base, c) == 0
    nombres = sorted(p.name.rsplit("_", 1)[0] for p in (d / "snapshots").glob("*.json"))
    assert nombres == [f"{cargo}_{ub}" for cargo in ("consejero", "distrital") for ub in ("070101", "070102", "070201")]


class _ClienteValidarF4(_ClienteValidar):
    """_ClienteValidar con las claves de consejero (2) y distrital (4) y mapa de calor propio por eleccion."""
    def __init__(self, *a, mc_eleccion=None, **k):
        super().__init__(*a, **k)
        self.mc_eleccion = mc_eleccion or {}

    def _clave(self, id_eleccion_o_cargo, depto, prov):
        return super()._clave({2: "consejero", 4: "distrital"}.get(id_eleccion_o_cargo, id_eleccion_o_cargo), depto, prov)

    def mapa_calor(self, id_eleccion, tipo_filtro, n01=None, n02=None, n03=None, ambito=1):
        if id_eleccion in self.mc_eleccion:
            return [{"ubigeoNivel03": u} for u in self.mc_eleccion[id_eleccion].get(n02, [])]
        return super().mapa_calor(id_eleccion, tipo_filtro, n01, n02, n03, ambito)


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
        _escribir_snapshot(d / "snapshots", "consejero", ub, f"DIST {ub[-2:]}", "PROV", "DEP",
                           t["fechaActualizacion"], tot, part)
    geo_ = {"060600": _geojson_sintetico([(u, f"DIST {u[-2:]}") for u in ubs])}
    return d, _ClienteValidarF4({("consejero", "060600"): (t, filas)}, {"060000": ["060600"]}, geo_, {"060600": ubs})


def test_validar_consejero_por_provincia_con_oficial_real():
    d, c = _armar_validacion_consejero()
    filas, interrumpido = validar.validar_grupos(c, d / "snapshots", ["consejero"], d / "ubigeos")
    assert not interrumpido and len(filas) == 1
    f = filas[0]
    assert (f["cargo"], f["grupo"], f["estado"]) == ("consejero", "060600", "OK")
    assert (f["distritos"], f["esperados"], f["faltan"]) == (3, 3, 0) and f["nombre"] == "PROV", "el grupo es la provincia"
    assert all(f[f"dif_{x}"] == 0 for x in validar.CAMPOS) and f["agrupaciones_con_dif"] == 0
    assert sorted(c.pedidos) == [("participantes", "consejero", "060600", "ubigeo_nivel_02"),
                                 ("totales", "consejero", "060600", "ubigeo_nivel_02")]
    # si falta un distrito: INCOMPLETO y no se pide el oficial
    d, c = _armar_validacion_consejero()
    next((d / "snapshots").glob("consejero_060603_*.json")).unlink()
    f = validar.validar_grupos(c, d / "snapshots", ["consejero"], d / "ubigeos")[0][0]
    assert f["estado"] == "INCOMPLETO" and f["faltan"] == 1 and "DIST 03" in f["detalle"] and c.pedidos == []


def test_validar_distrital_sin_oficial_y_sin_distrito_cercado():
    t = FIXTURES["f4_totales_distrital_dist_140133"]["body"]["data"]
    filas = FIXTURES["f4_participantes_ubic_distrital_dist_140133"]["body"]["data"]
    ubs = ["140101", "140102", "140103"]           # 140101 hace de cercado: sin eleccion distrital ni snapshot

    def armar(mc_eleccion):
        d = Path(tempfile.mkdtemp())
        (d / "snapshots").mkdir()
        for ub in ubs[1:]:
            _escribir_snapshot(d / "snapshots", "distrital", ub, f"DIST {ub[-2:]}", "PROV", "DEP",
                               t["fechaActualizacion"], t, filas)
        geo_ = {"140100": _geojson_sintetico([(u, f"DIST {u[-2:]}") for u in ubs])}
        # ONPE responde 204 a los totales distritales a nivel provincia (visto en Lima)
        return d, _ClienteValidarF4({("distrital", "140100"): (None, None)}, {"140000": ["140100"]}, geo_,
                                    {"140100": ubs}, mc_eleccion=mc_eleccion)
    # con el mapa de calor de la eleccion distrital (sin el cercado) el grupo esta completo: SIN_OFICIAL
    d, c = armar({4: {"140100": ubs[1:]}})
    f = validar.validar_grupos(c, d / "snapshots", ["distrital"], d / "ubigeos")[0][0]
    assert f["estado"] == "SIN_OFICIAL" and (f["distritos"], f["esperados"], f["faltan"]) == (2, 2, 0), f
    assert c.pedidos == [("totales", "distrital", "140100", "ubigeo_nivel_02")]
    # si el mapa de calor de la eleccion no distingue al cercado, cuenta como faltante (no se oculta)
    d, c = armar({})
    f = validar.validar_grupos(c, d / "snapshots", ["distrital"], d / "ubigeos")[0][0]
    assert f["estado"] == "INCOMPLETO" and f["faltan"] == 1 and "DIST 01" in f["detalle"] and c.pedidos == []


def test_validar_main_cargos_fase_4():
    d, c = _armar_validacion_consejero()
    codigo, salida = _main_validar(["--data-dir", str(d), "--cargos", "consejero"], c)
    assert codigo == 0 and "OK" in salida
    csvs = list((d / "validacion").glob("validacion_*.csv"))
    filas = list(__import__("csv").DictReader(csvs[0].open(encoding="utf-8")))
    assert [(f["cargo"], f["grupo"], f["estado"]) for f in filas] == [("consejero", "060600", "OK")]
    # son opcionales: sin --cargos solo se validan provincial y regional (aqui no hay snapshots de esos cargos)
    d, c = _armar_validacion_consejero()
    assert _main_validar(["--data-dir", str(d)], c)[0] == 2
    # --excluir-provincias acepta los cargos nuevos
    assert _main_validar(["--data-dir", str(d), "--cargos", "consejero", "--excluir-provincias", "consejero:060600"], c)[0] == 2


def test_analytics_cargos_fase_4():
    d = Path(tempfile.mkdtemp())
    (d / "snapshots").mkdir()
    t = FIXTURES["f4_totales_consejero_dist_060601"]["body"]["data"]
    filas = FIXTURES["f4_participantes_ubic_consejero_dist_060601"]["body"]["data"]
    _escribir_snapshot(d / "snapshots", "consejero", "060601", "CHOTA", "CHOTA", "CAJAMARCA",
                       t["fechaActualizacion"], t, filas)
    with contextlib.redirect_stdout(io.StringIO()):
        assert analytics.main(["--data-dir", str(d), "--cargo", "consejero"]) == 0
    df = analytics.cargar_snapshots(d / "snapshots")
    r = analytics.ranking_ultimo_corte(df, "consejero")
    assert int(r["votos"].sum()) == t["totalVotosValidos"] and int(r.iloc[0]["votos"]) == 6350
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            analytics.main(["--data-dir", str(d), "--cargo", "alcalde"])
        assert False, "debia rechazar un cargo desconocido"
    except SystemExit as e:
        assert e.code == 2


# --- parche del 20-oct-2026: clasificar con el corte mas viejo y tolerancia de emitidos ------------------------
def test_clasificar_con_el_corte_mas_viejo_del_grupo():
    comp = {"dif_tot": {"totalVotosEmitidos": -5}, "dif_votos": {}}
    viejo, of, nuevo = "2026-10-19T11:28:00.000Z", "2026-10-19T23:46:00.000Z", "2026-10-20T00:36:00.000Z"
    # sin fecha_primero se comporta como antes: grupo de un solo corte
    assert validar.clasificar(comp, of, viejo) == "DESFASE"
    assert validar.clasificar(comp, of, of) == "ERROR"
    assert validar.clasificar(comp, of, nuevo) == "AVISO"
    # caso CUSCO 070101: el mas nuevo ya es el oficial, pero hay un snapshot rezagado -> DESFASE, no ERROR
    assert validar.clasificar(comp, of, of, fecha_primero=viejo) == "DESFASE"
    # todos mas nuevos que el oficial, o el oficial coincide con el mas viejo y hay otros mas nuevos -> AVISO
    assert validar.clasificar(comp, viejo, nuevo, fecha_primero=of) == "AVISO"
    assert validar.clasificar(comp, of, nuevo, fecha_primero=of) == "AVISO"
    # una coincidencia exacta sigue siendo OK sin importar las fechas
    assert validar.clasificar({"dif_tot": {"totalVotosEmitidos": 0}, "dif_votos": {}}, of, nuevo, viejo) == "OK"


def test_validar_snapshot_rezagado_es_desfase_y_se_nombra():
    fecha_of = _oficial_real()[("provincial", "140100")][0]["fechaActualizacion"]
    viejo = "2026-10-12T20:00:00.000Z"
    d, c = _armar_validacion(restar=5)           # todos en el corte oficial y no cuadra
    f0 = _validar(d, c)[("provincial", "140100")]
    assert f0["estado"] == "ERROR" and f0["rezagados"] == ""
    ruta = next((d / "snapshots").glob("provincial_140101_*.json"))
    snap = json.loads(ruta.read_text(encoding="utf-8"))
    snap["meta"]["fecha_actualizacion"] = snap["totales"]["fechaActualizacion"] = viejo
    ruta.unlink()
    (d / "snapshots" / f"provincial_140101_{fecha_compacta(viejo)}.json").write_text(json.dumps(snap), encoding="utf-8")
    f1 = _validar(d, c)[("provincial", "140100")]
    assert f1["estado"] == "DESFASE" and f1["rezagados"] == "DIST 01 (140101)", f1
    assert fecha_of != viejo


def test_emitidos_fuera_por_poco_es_aviso_solo_si_los_validos_cuadran():
    t = _totales(1000, T1)                                   # validos 900
    r = v.check_participantes_ubicacion(_votos(600, 300, nulo=39), t)   # filas 999: -1, validos cuadran
    assert [(i.level, i.code) for i in r] == [("AVISO", "emitidos_dentro_de_tolerancia")], r
    assert "[ERROR]" not in str(r[0]) and not poller.lectura_partida(r)
    r = v.check_participantes_ubicacion(_votos(600, 300, nulo=38), t)   # -2: aun dentro de la tolerancia
    assert [i.level for i in r] == ["AVISO"]
    r = v.check_participantes_ubicacion(_votos(600, 300, nulo=37), t)   # -3: fuera de la tolerancia
    assert ("ERROR", "suma_emitidos") in [(i.level, i.code) for i in r]
    r = v.check_participantes_ubicacion(_votos(601, 300, nulo=38), t)   # filas 999 pero validos NO cuadran: nunca se tolera
    assert {("ERROR", "suma_emitidos"), ("ERROR", "suma_validos")} <= {(i.level, i.code) for i in r}
    assert v.check_participantes_ubicacion(_votos(600, 300), t) == []   # cuadra exacto: sin problemas


def test_poller_emitidos_fuera_por_poco_se_guarda_con_aviso_y_sin_reintentos():
    # MIRAFLORES (140115) distrital: 1 voto de diferencia estable; no es lectura partida
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1)], [_votos(600, 300, nulo=39)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, d / "snapshots")
    assert (r["guardados"], r["con_problemas"], r["cuarentena"]) == (1, 1, 0), r
    assert c.n_v["990101"] == 1 and c.n_t["990101"] == 1, "sin reintentos"
    assert not (d / "cuarentena").exists() and not estado.datos["pendientes"]
    snap = json.loads(next((d / "snapshots").glob("*.json")).read_text(encoding="utf-8"))
    assert [x.split(":")[0] for x in snap["problemas"]] == ["[AVISO] emitidos_dentro_de_tolerancia"]


# --- distritos sin votos contabilizados (20-oct-2026): se muestran tal cual, sin nombrar lider -------------------
def test_lider_sin_votos_es_none():
    ceros = [{"codigoAgrupacionPolitica": "10", "nombreAgrupacionPolitica": "AAA", "totalVotosValidos": 0},
             {"codigoAgrupacionPolitica": "11", "nombreAgrupacionPolitica": "BBB", "totalVotosValidos": 0},
             {"codigoAgrupacionPolitica": "80", "nombreAgrupacionPolitica": "VOTOS EN BLANCO", "totalVotosValidos": 0}]
    assert poller.lider(ceros) is None, "con 0 votos no hay lider"
    assert poller.lider([]) is None
    ceros[1]["totalVotosValidos"] = 1
    assert poller.lider(ceros)["nombreAgrupacionPolitica"] == "BBB"


def test_poller_distrito_sin_votos_se_muestra_tal_cual_sin_lider():
    t = _totales(0, T1, validos=0)
    t.update(contabilizadas=0, pendientesJee=10, actasContabilizadas=0.0)      # como URPAY: 0% de actas
    c = _ClienteFalso()
    c.poner("990101", [t], [_votos(0, 0, blanco=0, nulo=0, pct=False)])
    mensajes = []

    class _Cap(logging.Handler):
        def emit(self, record):
            mensajes.append(record.getMessage())

    cap, lg = _Cap(), logging.getLogger("erm2026.poller")
    nivel_previo = lg.level
    lg.addHandler(cap)
    lg.setLevel(logging.INFO)          # sin basicConfig el nivel efectivo es WARNING y no llegarian los INFO
    try:
        d = Path(tempfile.mkdtemp())
        r = poller.ejecutar_ciclo(c, [D1], ["regional"], Estado(d / "estado.json"), d / "snapshots")
    finally:
        lg.removeHandler(cap)
        lg.setLevel(nivel_previo)
    assert (r["guardados"], r["cuarentena"]) == (1, 0), r
    linea = next(m for m in mensajes if m.startswith("regional DIST UNO:"))
    assert "sin votos contabilizados (0 votos, actas 0.0%)" in linea and "AAA" not in linea, linea


def test_analytics_distritos_sin_votos_se_listan_tal_cual():
    d = Path(tempfile.mkdtemp())
    snaps = d / "snapshots"
    snaps.mkdir()
    c1, c2 = "2026-10-17T17:00:00.000Z", "2026-10-17T17:05:00.000Z"
    ceros = [("10", "AAA", 0), ("11", "BBB", 0), ("80", "VOTOS EN BLANCO", 0), ("81", "VOTOS NULOS", 0)]
    normal = [("10", "AAA", 600), ("11", "BBB", 300), ("80", "VOTOS EN BLANCO", 60), ("81", "VOTOS NULOS", 40)]
    _snap(snaps, "120612", "SIN VOTOS", c1, ceros, 0, actas=0.0)
    _snap(snaps, "120601", "NORMAL", c1, normal, 1000)
    # un distrito con votos en un corte anterior y 0 en el ultimo tambien se muestra (es lo que dice el ultimo corte)
    _snap(snaps, "120602", "SE VACIO", c1, normal, 1000)
    _snap(snaps, "120602", "SE VACIO", c2, ceros, 0, actas=0.0)
    df = analytics.cargar_snapshots(snaps)
    sv = analytics.distritos_sin_votos(df, "regional")
    assert sorted(sv["ubigeo"]) == ["120602", "120612"], sv
    assert (sv["votos"] == 0).all() and (sv["actas_contabilizadas_pct"] == 0.0).all()
    assert analytics.distritos_sin_votos(df, "provincial").empty
    rk = analytics.ranking_ultimo_corte(df, "regional")
    assert rk["distritos"].max() == 3, "siguen contando en el ranking, con 0 votos"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert analytics.main(["--data-dir", str(d)]) == 0
    salida = buf.getvalue()
    assert "Distritos sin votos contabilizados en regional" in salida and "SIN VOTOS" in salida, salida[:600]


# --- deduplicacion por contenido (21-oct-2026) ---------------------------------------------------------------
def test_huella_contenido_ignora_fecha_y_nombres_pero_ve_los_votos():
    from erm2026.snapshots import huella_contenido
    t1, t2 = _totales(1000, T1), _totales(1000, T2)
    assert huella_contenido(t1, _votos(600, 300)) == huella_contenido(t2, _votos(600, 300)), "otra fecha, mismo contenido"
    otras = _votos(600, 300)
    otras[0]["nombreAgrupacionPolitica"] = "OTRO NOMBRE"
    assert huella_contenido(t1, _votos(600, 300)) == huella_contenido(t1, otras), "el nombre no cuenta"
    assert huella_contenido(t1, _votos(600, 300)) == huella_contenido(t1, list(reversed(_votos(600, 300)))), "el orden no cuenta"
    # mismos totales pero votos movidos entre agrupaciones (como en un recuento): contenido distinto
    assert huella_contenido(t1, _votos(600, 300)) != huella_contenido(t1, _votos(610, 290))
    assert huella_contenido(t1, _votos(600, 300)) != huella_contenido(_totales(1001, T1), _votos(600, 300))


def test_poller_contenido_igual_no_guarda_otro_snapshot_aunque_cambie_el_corte():
    T3 = "2026-10-17T17:10:00.000Z"
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1), _totales(1000, T2), _totales(1000, T3)],
            [_votos(600, 300), _votos(600, 300), _votos(610, 290)])    # 3er corte: mismos totales, votos movidos
    d = Path(tempfile.mkdtemp())
    snaps = d / "snapshots"
    estado = Estado(d / "estado.json")
    c.tx = "2026-10-17T17:00:00.000Z"
    r1 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert (r1["guardados"], r1["iguales"]) == (1, 0), r1
    c.tx = "2026-10-17T17:05:00.000Z"                                   # corte nuevo, mismos datos
    r2 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert (r2["guardados"], r2["iguales"], r2["omitido"]) == (0, 1, False), r2
    assert len(list(snaps.glob("*.json"))) == 1, "no se guarda un archivo por cada corte"
    assert estado.ultimo_corte("regional:990101") == T2, "pero el ultimo corte visto se actualiza"
    c.tx = "2026-10-17T17:10:00.000Z"                                   # votos movidos entre agrupaciones
    r3 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert (r3["guardados"], r3["iguales"]) == (1, 0), r3
    assert len(list(snaps.glob("*.json"))) == 2
    # la huella sobrevive en el checkpoint: otra instancia de Estado ve el mismo contenido como ya guardado
    assert Estado(d / "estado.json").huella("regional:990101") == estado.huella("regional:990101")
    # --forzar guarda siempre (aqui sobrescribe el archivo del mismo corte)
    r4 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps, forzar=True)
    assert (r4["guardados"], r4["iguales"]) == (1, 0), r4
    assert len(list(snaps.glob("*.json"))) == 2


def test_geo_catalogo_resuelve_sin_nombre_y_id_repetido():
    # El GeoJSON no trae 070916 y repite 070918 (MANITEA / KUMPIRUSHIATO): el catalogo estatico los resuelve.
    gj = {"070900": _geojson_sintetico([("070901", "TRES"), ("070918", "MANITEA"), ("070918", "KUMPIRUSHIATO")])}
    mc = {"070900": ["070901", "070916", "070918"]}
    c = oc.OnpeClient(transport=_transporte_geo(gj, mc), min_interval=0, log=lambda m: None)
    d = Path(tempfile.mkdtemp())
    (d / "v1.json").write_text(json.dumps([
        {"c_ubigeo": "070916", "c_nombre": "Kumpirushiato"},
        {"c_ubigeo": "070918", "c_nombre": "MANITEA"},
        {"c_ubigeo": None, "c_nombre": "ROTO"},          # un elemento invalido no rompe la lectura
    ]), encoding="utf-8")
    b = {f["ubigeo"]: f for f in geo.cargar_distritos(c, "070900", d)}
    assert b["070916"]["distrito"] == "KUMPIRUSHIATO" and b["070916"]["fuente_nombre"] == "catalogo", b["070916"]
    assert b["070918"]["distrito"] == "MANITEA" and b["070918"]["fuente_nombre"] == "catalogo", b["070918"]
    assert b["070901"]["distrito"] == "TRES" and b["070901"]["fuente_nombre"] == "geojson", "los normales no cambian"


def test_geo_sin_catalogo_conserva_los_rotulos_y_avisa():
    gj = {"070900": _geojson_sintetico([("070901", "TRES"), ("070918", "CUATRO"), ("070918", "CINCO")])}
    mc = {"070900": ["070901", "070916", "070918"]}
    c = oc.OnpeClient(transport=_transporte_geo(gj, mc), min_interval=0, log=lambda m: None)
    cap = _Captura()
    logger = logging.getLogger("erm2026.geo")
    logger.addHandler(cap)
    try:
        b = {f["ubigeo"]: f for f in geo.cargar_distritos(c, "070900", Path(tempfile.mkdtemp()))}
    finally:
        logger.removeHandler(cap)
    assert b["070916"]["distrito"] == "SIN NOMBRE 070916" and b["070916"]["fuente_nombre"] == "geojson", b["070916"]
    assert b["070918"]["distrito"] == "CUATRO | CINCO (AMBIGUO)", b["070918"]["distrito"]
    avisos = [m for m in cap.mensajes if m.startswith("Catalogo de ubigeos no encontrado")]
    assert len(avisos) == 1, cap.mensajes  # se avisa una vez por provincia, no una por distrito


def test_geo_catalogo_solo_elige_entre_los_candidatos_del_geojson():
    gj = {"070900": _geojson_sintetico([("070918", "CUATRO"), ("070918", "CINCO")])}
    mc = {"070900": ["070918"]}
    c = oc.OnpeClient(transport=_transporte_geo(gj, mc), min_interval=0, log=lambda m: None)
    # un nombre del catalogo que no esta entre los del GeoJSON no se acepta: sigue AMBIGUO
    ajeno = Path(tempfile.mkdtemp())
    (ajeno / "v1.json").write_text(json.dumps([{"c_ubigeo": "070918", "c_nombre": "OTRO NOMBRE"}]), encoding="utf-8")
    b = {f["ubigeo"]: f for f in geo.cargar_distritos(c, "070900", ajeno)}
    assert b["070918"]["distrito"] == "CUATRO | CINCO (AMBIGUO)", b["070918"]
    assert b["070918"]["fuente_nombre"] == "geojson", b["070918"]
    # si coincide (sin tildes ni mayusculas) se elige el nombre tal como viene en el GeoJSON
    propio = Path(tempfile.mkdtemp())
    (propio / "v1.json").write_text(json.dumps([{"c_ubigeo": "070918", "c_nombre": "cínco"}]), encoding="utf-8")
    b = {f["ubigeo"]: f for f in geo.cargar_distritos(c, "070900", propio)}
    assert b["070918"]["distrito"] == "CINCO" and b["070918"]["fuente_nombre"] == "catalogo", b["070918"]


def test_geo_tabla_nombres_lee_solo_las_caches_de_distritos():
    d = Path(tempfile.mkdtemp())
    (d / "distritos_070900.json").write_text(json.dumps([
        {"ubigeo": "070916", "distrito": "KUMPIRUSHIATO"}, {"ubigeo": 70918, "distrito": "MANITEA"}]), encoding="utf-8")
    (d / "distritos_120100.json").write_text("{roto", encoding="utf-8")          # cache ilegible: se salta con aviso
    (d / "v1.json").write_text(json.dumps([{"c_ubigeo": "999999", "c_nombre": "NO"}]), encoding="utf-8")  # no es cache
    cap = _Captura()
    logger = logging.getLogger("erm2026.ubigeos")
    logger.addHandler(cap)
    try:
        t = tabla_nombres(d)
    finally:
        logger.removeHandler(cap)
    assert t == {"070916": "KUMPIRUSHIATO", "070918": "MANITEA"}, t
    assert len(cap.mensajes) == 1 and "distritos_120100.json" in cap.mensajes[0], cap.mensajes
    # el mismo ubigeo con nombres distintos en dos caches queda fuera: no se adivina
    (d / "distritos_120100.json").unlink()
    (d / "distritos_999999.json").write_text(json.dumps([{"ubigeo": "070916", "distrito": "OTRO"}]), encoding="utf-8")
    assert tabla_nombres(d) == {"070918": "MANITEA"}


def test_cliente_retry_after_tiene_tope():
    pausas = []
    respuestas = iter([(429, {"retry-after": "3600"}, b""), (200, {}, b'{"success": true, "data": 1}')])
    c = oc.OnpeClient(transport=lambda *a: next(respuestas), min_interval=0, log=lambda m: None)
    original = oc.time.sleep
    oc.time.sleep = pausas.append
    try:
        assert c.data("/x") == 1
    finally:
        oc.time.sleep = original
    assert pausas and max(pausas) <= oc.ESPERA_MAXIMA, pausas


def test_check_totales_pct_tol_se_aplica_tal_cual():
    t = {"totalActas": 1000, "contabilizadas": 900, "enviadasJee": 50, "pendientesJee": 50,
         "actasContabilizadas": 90.5, "totalVotosEmitidos": 100, "totalVotosValidos": 90}
    assert [i.code for i in v.check_totales(t, pct_tol=0.1)] == ["pct_actas"]   # dif 0.5 > 0.1
    t["actasContabilizadas"] = 90.05                                            # dif 0.05 <= 0.1
    assert v.check_totales(t, pct_tol=0.1) == []
    t["actasContabilizadas"] = 90.5
    assert [i.code for i in v.check_totales(t)] == ["pct_actas"]                # el valor por defecto tambien es 0.1


def test_norm6_rechaza_departamento_00():
    for malo in ("0", "00", "000000", 0):
        try:
            norm6(malo)
        except ValueError:
            continue
        raise AssertionError(f"norm6({malo!r}) debio fallar")
    assert norm6(40000) == "040000" and norm6("140113") == "140113"


def test_fecha_compacta_valida_la_entrada():
    assert fecha_compacta("2026-10-12T21:00:31.822Z") == "20261012T210031Z"
    for mala in ("", "2026-10-12", None):
        try:
            fecha_compacta(mala)
        except ValueError:
            continue
        raise AssertionError(f"fecha_compacta({mala!r}) debio fallar")


def test_poller_errores_de_onpe_no_matan_el_ciclo():
    d = Path(tempfile.mkdtemp())
    for exc in (oc.NotJsonError("html de la SPA"), oc.ApiError("HTTP 503"), oc.ChallengeDetected("waf")):
        class Roto(_ClienteFalso):
            def last_update(self):
                raise exc
        estado = Estado(d / "estado.json")
        r = poller.ejecutar_ciclo(Roto(), [D1], ["regional"], estado, d / "snapshots")
        assert r["guardados"] == 0 and r["omitido"] is False, (exc, r)
        assert estado.transmision(None) is None, "un ciclo fallido no marca la transmision como vista"


def test_poller_unidad_con_respuesta_no_json_no_detiene_a_las_demas():
    class Roto(_ClienteFalso):
        def totales(self, id_eleccion, tipo_filtro, ambito=1, depto=None, prov=None, dist=None):
            if dist == "990101":
                raise oc.NotJsonError("html")
            return super().totales(id_eleccion, tipo_filtro, ambito, depto, prov, dist)
    c = Roto()
    c.poner("990101", [_totales(1000, T2)], [_votos(600, 300)])
    c.poner("990102", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")
    assert r["guardados"] == 1, r
    assert estado.ultimo_corte("regional:990101") is None
    assert estado.ultimo_corte("regional:990102") == T2


def test_poller_falla_el_chequeo_del_proceso_pero_sigue_descargando():
    class Roto(_ClienteFalso):
        def active_process(self):
            raise oc.NotJsonError("html")
    c = Roto()
    c.poner("990101", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    r = poller.ejecutar_ciclo(c, [D1], ["regional"], Estado(d / "estado.json"), d / "snapshots")
    assert r["guardados"] == 1, r


def test_geo_cache_ilegible_se_vuelve_a_leer_y_se_reescribe():
    c = cliente()
    d = Path(tempfile.mkdtemp())
    (d / "distritos_140100.json").write_text('[{"ubigeo": "1401', encoding="utf-8")   # cache truncada
    cap = _Captura()
    logger = logging.getLogger("erm2026.geo")
    logger.addHandler(cap)
    try:
        filas = geo.cargar_distritos(c, "140100", d)
    finally:
        logger.removeHandler(cap)
    assert len(filas) == 43
    assert any("distritos_140100.json" in m for m in cap.mensajes), cap.mensajes
    assert len(json.loads((d / "distritos_140100.json").read_text(encoding="utf-8"))) == 43
    assert not list(d.glob("*.tmp")), "no debe quedar el temporal de la escritura atomica"


def test_evolucion_no_parte_un_distrito_cuyo_nombre_cambia_entre_cortes():
    import pandas as pd

    def fila(corte, nombre, cod, ag, votos):
        return {"fecha_actualizacion": pd.Timestamp(corte), "cargo": "provincial", "ubigeo": "990101",
                "distrito": nombre, "codigo_agrupacion": cod, "agrupacion": ag, "votos": votos,
                "pct_validos": 50.0, "es_blanco": False, "es_nulo": False}
    df = pd.DataFrame([
        fila(T1, "(sin nombre 990101)", "1", "PARTIDO A", 100), fila(T1, "(sin nombre 990101)", "2", "PARTIDO B", 50),
        fila(T1, "(sin nombre 990101)", "3", "PARTIDO C", 20),
        fila(T2, "DIST UNO", "1", "PARTIDO A", 130), fila(T2, "DIST UNO", "2", "PARTIDO B", 60),
        fila(T2, "DIST UNO", "3", "PARTIDO C", pd.NA)])
    df["votos"] = df["votos"].astype("Int64")
    vacio = pd.DataFrame(columns=analytics.COLUMNAS_RUPTURA)
    ev = analytics.evolucion_por_distrito(df, "provincial", rupturas=vacio)
    assert len(ev) == 3, ev
    assert set(ev["distrito"]) == {"DIST UNO"}, "se usa el nombre del corte mas reciente"
    assert dict(zip(ev["agrupacion"], ev["dif_votos"])) == {"PARTIDO A": 30, "PARTIDO B": 10, "PARTIDO C": -20}


def test_transporte_por_defecto_pide_instalar_curl_cffi():
    guardado = sys.modules.get("curl_cffi")
    sys.modules["curl_cffi"] = None        # con None en sys.modules, `import curl_cffi` lanza ImportError
    try:
        oc.default_transport("GET", "https://example.invalid", {}, {})
    except oc.OnpeError as e:
        assert "curl_cffi" in str(e), e
    else:
        raise AssertionError("debio fallar sin curl_cffi")
    finally:
        if guardado is None:
            sys.modules.pop("curl_cffi", None)
        else:
            sys.modules["curl_cffi"] = guardado


def test_cargos_coinciden_con_las_rutas_del_cliente():
    from erm2026.constantes import CARGOS
    assert sorted(CARGOS) == sorted(oc.ROUTES), "un cargo nuevo se anade a CARGOS y a ROUTES"


def test_issue_es_inmutable():
    i = v.Issue("ERROR", "x", "m")
    try:
        i.level = "AVISO"
    except AttributeError:
        return
    raise AssertionError("Issue deberia ser inmutable")


class _Intermitente(_ClienteFalso):
    """Falla con NotJsonError en la unidad 990101 mientras `fallar` sea True."""
    fallar = True

    def totales(self, id_eleccion, tipo_filtro, ambito=1, depto=None, prov=None, dist=None):
        if dist == "990101" and self.fallar:
            raise oc.NotJsonError("html")
        return super().totales(id_eleccion, tipo_filtro, ambito, depto, prov, dist)


def test_poller_unidad_fallida_queda_pendiente_y_se_reintenta_sin_transmision_nueva():
    c = _Intermitente()
    c.poner("990101", [_totales(1000, T2)], [_votos(600, 300)])
    c.poner("990102", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    snaps, estado = d / "snapshots", Estado(d / "estado.json")
    r1 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, snaps)
    assert r1["guardados"] == 1, r1
    assert estado.es_pendiente("regional:990101") and not estado.es_pendiente("regional:990102")
    c.fallar = False                                                    # misma transmision: solo se reintenta la pendiente
    r2 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, snaps)
    assert (r2["guardados"], r2["omitido"]) == (1, False), r2
    assert not estado.es_pendiente("regional:990101")
    r3 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, snaps)
    assert r3["omitido"] is True, r3


def test_poller_pendiente_se_limpia_si_el_corte_ya_estaba_guardado():
    c = _Intermitente()
    c.poner("990101", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    snaps, estado = d / "snapshots", Estado(d / "estado.json")
    c.fallar = False
    assert poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)["guardados"] == 1
    c.tx, c.fallar = "2026-10-17T17:05:00.000Z", True                  # transmision nueva, pero la unidad falla
    poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert estado.es_pendiente("regional:990101")
    c.fallar = False                                                    # el reintento encuentra el mismo corte ya guardado
    r3 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert (r3["sin_cambios"], r3["omitido"]) == (1, False), r3
    assert not estado.es_pendiente("regional:990101"), "no debe quedar pendiente para siempre"
    assert poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)["omitido"] is True


def test_poller_ciclo_marca_bloqueado_solo_ante_desafio():
    d = Path(tempfile.mkdtemp())
    for exc, esperado in ((oc.ChallengeDetected("waf"), True), (oc.NotJsonError("html"), False)):
        class Roto(_ClienteFalso):
            def last_update(self):
                raise exc
        r = poller.ejecutar_ciclo(Roto(), [D1], ["regional"], Estado(d / "estado.json"), d / "snapshots")
        assert r["bloqueado"] is esperado, (exc, r)


def test_poller_main_termina_con_codigo_2_ante_desafio_anti_bots():
    class Bloqueado(_ClienteFalso):
        def last_update(self):
            raise oc.ChallengeDetected("waf")

    def no_dormir(segundos):
        raise AssertionError("el poller no debia esperar al siguiente ciclo tras un desafio anti-bots")

    d = tempfile.mkdtemp()
    guardados = (poller.OnpeClient, poller.cargar_distritos, poller.time.sleep)
    poller.OnpeClient = lambda log=None: Bloqueado()
    poller.cargar_distritos = lambda client, provincia, cache_dir, refrescar=False: [D1]
    poller.time.sleep = no_dormir
    raiz = logging.getLogger()
    antes = list(raiz.handlers)
    try:
        assert poller.main(["--data-dir", d, "--cargos", "regional"]) == 2                  # modo continuo
        assert poller.main(["--data-dir", d, "--cargos", "regional", "--una-vez"]) == 2
    finally:
        poller.OnpeClient, poller.cargar_distritos, poller.time.sleep = guardados
        for h in list(raiz.handlers):                                   # main() anade un FileHandler al logger raiz
            if h not in antes:
                raiz.removeHandler(h)
                h.close()


def test_estado_encapsula_pendientes_proceso_y_menu():
    d = Path(tempfile.mkdtemp())
    e = Estado(d / "estado.json")
    assert e.proceso_visto() is None and e.menu_visto() == []
    e.marcar_proceso(7)
    e.marcar_menu([(1, "REGIONAL"), (3, "PROVINCIAL")])
    e.marcar_pendiente("regional:140103")
    e.marcar_pendiente("distrital:140103")
    e.guardar()
    otro = Estado(d / "estado.json")
    assert otro.proceso_visto() == 7
    assert otro.menu_visto() == [(1, "REGIONAL"), (3, "PROVINCIAL")], "vuelve como tuplas aunque JSON guarde listas"
    assert otro.pendientes_de({"regional:140103", "regional:999999"}) == ["regional:140103"]


def test_analytics_no_arrastra_la_capa_de_red():
    import subprocess
    codigo = ("import sys, erm2026.analytics; "
              "assert 'erm2026.onpe_client' not in sys.modules, sorted(m for m in sys.modules if m.startswith('erm2026'))")
    r = subprocess.run([sys.executable, "-c", codigo], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_geo_cargar_distritos_rechaza_codigos_que_no_son_provincia():
    c = cliente()
    for malo in ("140103", "140000"):
        try:
            geo.cargar_distritos(c, malo, Path(tempfile.mkdtemp()))
        except oc.OnpeError as e:
            assert "no es una provincia" in str(e), e
        else:
            raise AssertionError(f"{malo} debio rechazarse")


def test_ubigeos_sin_ambiguos_descarta_los_que_tienen_nombres_distintos():
    from erm2026.ubigeos import sin_ambiguos
    tabla, dudosos = sin_ambiguos([("070916", "A"), ("070918", "B"), ("070918", "C"), ("070916", "A")])
    assert tabla == {"070916": "A"} and dudosos == {"070918"}, (tabla, dudosos)


class _FallaSalvo(_ClienteFalso):
    """Toda unidad falla con NotJsonError salvo las de `bien`; cuenta las peticiones de totales."""

    def __init__(self, bien=()):
        super().__init__()
        self.bien = set(bien)
        self.llamadas = 0

    def totales(self, id_eleccion, tipo_filtro, ambito=1, depto=None, prov=None, dist=None):
        self.llamadas += 1
        if dist not in self.bien:
            raise oc.NotJsonError("html")
        return super().totales(id_eleccion, tipo_filtro, ambito, depto, prov, dist)


def _distritos(n):
    return [_dist(f"9901{i:02d}", f"DIST {i}") for i in range(1, n + 1)]


def test_poller_se_detiene_tras_cinco_fallos_seguidos():
    c = _FallaSalvo()
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, _distritos(6), ["regional"], estado, d / "snapshots")
    assert c.llamadas == 5, "tras 5 fallos seguidos no se pide la sexta unidad"
    assert r["guardados"] == 0
    assert estado.transmision(None) is None, "un ciclo detenido no marca la transmision como vista"


def test_poller_un_guardado_reinicia_la_cuenta_de_fallos():
    c = _FallaSalvo(bien={"990105"})
    c.poner("990105", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, _distritos(9), ["regional"], estado, d / "snapshots")
    assert c.llamadas == 9, "4 fallos, un guardado y otros 4: nunca llega a 5 seguidos"
    assert r["guardados"] == 1, r
    assert estado.transmision(None) == c.tx, "el ciclo termino completo"


def test_procesar_unidad_devuelve_que_paso():
    class Sin204(_ClienteFalso):
        def totales(self, *args, **kwargs):
            return None
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    destino = dict(directorio=d / "snapshots", cuarentena=d / "cuarentena", forzar=False)
    assert poller._procesar_unidad(Sin204(), "regional", D1, "regional:990101", estado, **destino) == "vacio"
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1), _totales(1000, T2), _totales(1000, T2)], [_votos(600, 300)])
    clave = "regional:990101"
    assert poller._procesar_unidad(c, "regional", D1, clave, estado, **destino) == "guardado"
    assert poller._procesar_unidad(c, "regional", D1, clave, estado, **destino) == "igual"       # corte nuevo, mismos datos
    assert poller._procesar_unidad(c, "regional", D1, clave, estado, **destino) == "sin_cambios"  # mismo corte ya visto


def test_leer_snapshots_en_orden_y_filtrado_por_cargo():
    from erm2026.snapshots import guardar_snapshot, leer_snapshots
    d = Path(tempfile.mkdtemp())
    for cargo, ub, fecha in (("regional", "990102", T2), ("provincial", "990101", T1), ("regional", "990101", T1)):
        guardar_snapshot(d, {"cargo": cargo, "ubigeo": ub}, {"fechaActualizacion": fecha}, [], [])
    nombres = [ruta.name for ruta, _ in leer_snapshots(d)]
    assert len(nombres) == 3 and nombres == sorted(nombres), nombres
    regionales = [s["meta"]["ubigeo"] for _, s in leer_snapshots(d, "regional")]
    assert regionales == ["990101", "990102"], regionales


def test_el_paquete_se_importa_desde_cualquier_carpeta():
    import subprocess
    r = subprocess.run([sys.executable, "-c", "import erm2026; print(erm2026.__version__)"],
                       cwd=tempfile.mkdtemp(), capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip(), r.stderr


def test_geo_descargar_geojson_guarda_el_archivo_de_la_provincia():
    c = cliente()
    ruta = Path(tempfile.mkdtemp()) / "geo" / "provincia_140100.geojson"
    gj = geo.descargar_geojson(c, "140100", ruta)
    guardado = json.loads(ruta.read_text(encoding="utf-8"))
    assert guardado == gj and guardado["features"], "se guarda lo mismo que se devuelve"
    assert not list(ruta.parent.glob("*.tmp"))
    try:
        geo.descargar_geojson(c, "140103", ruta.parent / "otro.geojson")
    except oc.OnpeError as e:
        assert "no es una provincia" in str(e), e
    else:
        raise AssertionError("un distrito no es una provincia")


def test_avance_actas_escribe_en_la_carpeta_de_salida_indicada():
    import subprocess
    from erm2026.snapshots import guardar_snapshot
    d = Path(tempfile.mkdtemp())
    meta = {"cargo": "regional", "ubigeo": "990101", "distrito": "DIST UNO", "provincia": "PROV",
            "departamento": "DEP", "fecha_actualizacion": T1}
    tot = {"fechaActualizacion": T1, "totalActas": 10, "contabilizadas": 8, "enviadasJee": 1, "pendientesJee": 1}
    guardar_snapshot(d / "data" / "snapshots", meta, tot, [], [])
    salida = d / "salidas"
    r = subprocess.run([sys.executable, str(ROOT / "analisis" / "avance_actas.py"), "--data-dir", str(d / "data"),
                        "--sin-graficos", "--salida", str(salida)], capture_output=True, text=True, cwd=d)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (salida / "01_avance_por_cargo_departamento.csv").exists()
    assert not (d / "analisis").exists(), "no debe escribir en analisis/ de la carpeta actual"


def test_mapa_jee_lima_sugiere_descargar_el_geojson_si_falta():
    import subprocess
    d = tempfile.mkdtemp()
    r = subprocess.run([sys.executable, str(ROOT / "analisis" / "mapa_jee_lima.py"), "--data-dir", d],
                       capture_output=True, text=True, cwd=d)
    assert r.returncode == 1 and "--descargar-geojson" in r.stdout, r.stdout + r.stderr


if __name__ == "__main__":
    pruebas = [f for n, f in sorted(globals().items()) if n.startswith("test_")]
    for f in pruebas:
        f()
        print("OK  ", f.__name__)
    print(f"\n{len(pruebas)} pruebas pasaron")
