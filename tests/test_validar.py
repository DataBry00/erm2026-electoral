"""Pruebas de erm2026.validar. Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from erm2026 import onpe_client as oc, validar
from erm2026.snapshots import fecha_compacta

from ayudantes import (
    FIXTURES,
    _ClienteValidarF4,
    _armar_validacion,
    _armar_validacion_consejero,
    _escribir_snapshot,
    _geojson_sintetico,
    _main_validar,
    _oficial_real,
    _validar,
)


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
