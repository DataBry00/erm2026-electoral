"""Pruebas de analisis/dashboard.py: avance, participacion, mapa, tarjetas, eleccion de archivo y HTML. Sin red."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import sys
import tempfile
from pathlib import Path
from unittest import mock

from ayudantes import ROOT
from erm2026 import participacion as pa


def _cargar(nombre: str):
    """Carga un script de analisis/ y lo registra, porque dashboard importa a sus hermanos por nombre."""
    spec = importlib.util.spec_from_file_location(nombre, ROOT / "analisis" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nombre] = modulo
    spec.loader.exec_module(modulo)
    return modulo


_cargar("construir_mapa_base")
NAC = _cargar("mapa_nacional")
MOD = _cargar("dashboard")

SOMOS, APP, POPULAR = "SOMOS PERÚ", "ALIANZA PARA EL PROGRESO", "RENOVACIÓN POPULAR PERÚ"
CORTE = "2026-10-31T22:05:00.000Z"
PROVINCIAS = {"010100": "CHACHAPOYAS", "010200": "BAGUA", "140100": "LIMA", "140200": "BARRANCA", "240100": "CALLAO"}


def _rect(x0, y0, x1, y1):
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]


def _poligono(coords):
    return {"type": "Polygon", "coordinates": coords}


def _base():
    def region(codigo, nombre, tipo, geom):
        return {
            "type": "Feature",
            "properties": {"codigo": codigo, "nombre": nombre, "tipo": tipo, "abrev": nombre[:3].upper()},
            "geometry": geom,
        }

    return {
        "type": "FeatureCollection",
        "features": [
            region("010000", "Amazonas", "departamento", _poligono(_rect(0, 0, 2, 2))),
            region("140000", "Lima (región)", "departamento", _poligono(_rect(3, 0, 5, 2))),
            region("140100", "Lima Metropolitana", "provincia", _poligono(_rect(5, 0, 5.3, 0.3))),
            region("240000", "Callao", "departamento", _poligono(_rect(6, 0, 6.1, 0.1))),
        ],
    }


def _geo(*piezas):
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"ID": i, "PROVINCIA": n, "DISTRITO": n, "DEPARTAMEN": "X"},
                "geometry": _poligono(c),
            }
            for i, n, c in piezas
        ],
    }


def _geo_deptos():
    return {
        "010000": _geo(("010100", "CHACHAPOYAS", _rect(0, 0, 1, 2)), ("010200", "BAGUA", _rect(1, 0, 2, 2))),
        "140000": _geo(
            ("140100", "LIMA", _rect(3, 0, 4, 2)),
            ("140200", "BARRANCA", _rect(4, 0, 5, 1)),
            ("140300", "CAJATAMBO", _rect(4, 1, 5, 2)),
        ),
        "240000": _geo(("240100", "CALLAO", _rect(6, 0, 6.1, 0.1))),
    }


def _geo_lima():
    return _geo(
        ("140101", "LIMA", _rect(5, 0, 5.1, 0.3)),
        ("140102", "ANCÓN", _rect(5.1, 0, 5.2, 0.3)),
        ("140103", "ATE", _rect(5.2, 0, 5.3, 0.3)),
    )


def _snap(cargo, ubigeo, votos, total=10, jee=0, pend=0, participacion=None, emitidos=None, validos=None):
    totales = {"totalActas": total, "contabilizadas": total - jee - pend, "enviadasJee": jee, "pendientesJee": pend}
    if participacion is not None:
        totales["participacionCiudadana"] = participacion
    if emitidos is not None:
        totales["totalVotosEmitidos"] = emitidos
        totales["totalVotosValidos"] = validos
    return {
        "meta": {
            "cargo": cargo,
            "ubigeo": ubigeo,
            "distrito": f"DIST {ubigeo}",
            "provincia": PROVINCIAS.get(ubigeo[:4] + "00", "SIN NOMBRE"),
            "fecha_actualizacion": CORTE,
            "capturado_en": CORTE,
        },
        "totales": totales,
        "participantes": [
            {"codigoAgrupacionPolitica": str(10 + k), "nombreAgrupacionPolitica": n, "totalVotosValidos": v}
            for k, (n, v) in enumerate(votos.items())
        ]
        + [{"codigoAgrupacionPolitica": "80", "nombreAgrupacionPolitica": "VOTOS EN BLANCO", "totalVotosValidos": 999}],
        "problemas": [],
    }


def _snapshots():
    s = [
        _snap("regional", "010101", {SOMOS: 100, APP: 50}, emitidos=180, validos=150),
        _snap("regional", "010102", {SOMOS: 10, APP: 5}, jee=2, emitidos=20, validos=15),
        _snap("regional", "010201", {APP: 80, SOMOS: 20}, emitidos=120, validos=100),
        _snap("regional", "140105", {POPULAR: 100000}),  # provincia de Lima: no elige gobernador
        _snap("regional", "140201", {SOMOS: 30, APP: 25, POPULAR: 5}),
        _snap("regional", "240101", {POPULAR: 70, SOMOS: 60}, jee=1),
        _snap("provincial", "140101", {APP: 90, SOMOS: 10}, participacion=75.5),
        _snap("provincial", "140102", {SOMOS: 70, APP: 69}, jee=3, participacion=60.25),
        _snap("provincial", "010101", {SOMOS: 5, APP: 4}),
        _snap("provincial", "010201", {APP: 3, SOMOS: 1}),
        _snap("distrital", "010101", {SOMOS: 5}),
        _snap("distrital", "140101", {APP: 50, SOMOS: 20, POPULAR: 5}, participacion=70.0),
    ]
    return {(x["meta"]["cargo"], x["meta"]["ubigeo"]): x for x in s}


def _participacion(alcance="completo", ok=True):
    def prov(dep, h, a, u):
        return {"departamento": dep, **pa.armar(h, a, u)}

    return {
        "esquema": 1,
        "alcance": alcance,
        "capturado_en": "2026-11-13T00:46:37+00:00",
        "nacional": pa.armar(11100, 8290, 2800),
        "departamentos": {
            "010000": pa.armar(1500, 1090, 410),
            "140000": pa.armar(8700, 6500, 2190),
            "240000": pa.armar(900, 700, 200),
        },
        "provincias": {
            "010100": prov("010000", 1000, 760, 240),
            "010200": prov("010000", 500, 330, 170),
            "140100": prov("140000", 8000, 6000, 2000),
            "140200": prov("140000", 700, 500, 190),
            "240100": prov("240000", 900, 700, 200),
        },
        "verificacion": {"ok": ok},
        "avisos": [],
    }


def _datos(part="si"):
    return MOD.construir(_base(), _snapshots(), _geo_deptos(), _geo_lima(), _participacion() if part == "si" else None)


def _nac(datos):
    return {u["i"]: u for u in datos["nacional"]["unidades"]}


def _tarjetas(datos):
    return {t["id"]: t for t in datos["tarjetas"]}


# --- mapa nacional y detalle -------------------------------------------------------------------------------


def test_avance_por_cargo_suma_las_actas_de_los_ultimos_snapshots():
    av = _datos()["avance"]
    assert set(av) == {"provincial", "regional", "distrital"}, "no hay consejero: no aparece"
    assert av["provincial"]["t"] == 40 and av["provincial"]["j"] == 3 and av["provincial"]["c"] == 37
    assert av["regional"]["t"] == 60 and av["regional"]["j"] == 3 and av["regional"]["p"] == 0
    assert av["provincial"]["distritos"] == 4 and av["provincial"]["corte_texto"] == "31/10/2026 22:05 UTC"


def test_la_vista_nacional_trae_participacion_actas_y_blancos_nulos_de_cada_region():
    nac = _nac(_datos())
    assert nac["010000"]["p"] == {"e": 1500, "a": 1090, "x": 410, "pct": round(100 * 1090 / 1500, 3)}
    assert nac["140100"]["p"]["e"] == 8000, "Lima Metropolitana sale de la provincia de Lima"
    assert nac["140000"]["p"]["e"] == 700, "Lima (region) = departamento de Lima menos la provincia de Lima"
    assert nac["010000"]["a"] == {"t": 30, "c": 28, "j": 2, "p": 0} and nac["140100"]["a"]["j"] == 3
    assert nac["010000"]["em"] == 320 and nac["010000"]["bn"] == round(100 * (320 - 265) / 320, 2)
    assert nac["010000"]["ab"] == "AMA" and nac["240000"]["bn"] is None, "sin totales de votos no se inventa el %"


def test_el_detalle_por_provincia_lleva_votos_participacion_y_actas():
    det = {u["i"]: u for u in _datos()["detalle"]["010000"]["unidades"]}
    chach, bagua = det["010100"], det["010200"]
    assert chach["f"]["top"][0]["p"] == "Somos Perú" and chach["f"]["votos"] == 165
    assert chach["p"]["e"] == 1000 and chach["a"] == {"t": 20, "c": 18, "j": 2, "p": 0}
    assert bagua["f"]["top"][0]["p"] == "Alianza para el Progreso" and bagua["f"]["margen"] == 60.0


def test_lima_region_no_incluye_la_provincia_de_lima_en_votos_ni_en_detalle():
    datos = _datos()
    assert [u["i"] for u in datos["detalle"]["140000"]["unidades"]] == ["140200", "140300"]
    assert _nac(datos)["140000"]["f"]["top"][0]["p"] == "Somos Perú", (
        "los 100000 votos de la provincia de Lima no entran"
    )
    assert datos["detalle"]["140000"]["sub"].endswith("(sin la provincia de Lima)")


def test_los_distritos_de_lima_metropolitana_traen_la_participacion_de_sus_actas():
    det = {u["i"]: u for u in _datos()["detalle"]["140100"]["unidades"]}
    assert det["140101"]["p"] == {"e": None, "a": None, "x": None, "pct": 75.5}
    assert det["140102"]["a"]["j"] == 3 and det["140102"]["f"]["cerrado"]
    assert det["140103"]["p"] is None and det["140103"]["a"] is None and det["140103"]["f"] is None


def test_sin_participacion_la_pagina_igual_se_construye():
    datos = _datos(part=None)
    assert datos["participacion"] is None
    assert all(u["p"] is None for u in datos["nacional"]["unidades"])
    assert all(t["p"] is None or t["nv"] == "D" for t in datos["tarjetas"])


def test_el_bloque_de_participacion_lleva_captura_y_verificacion():
    p = _datos()["participacion"]
    assert p["electores"] == 11100 and p["pct_asistentes"] == round(100 * 8290 / 11100, 3)
    assert (
        p["verificada"] is True
        and p["captura_texto"] == "13/11/2026 00:46 UTC"
        and p["pendientes"] == 11100 - 8290 - 2800
    )


def test_los_avisos_cubren_participacion_incompleta_o_sin_verificar_y_actas_que_no_suman():
    datos = MOD.construir(
        _base(), _snapshots(), _geo_deptos(), _geo_lima(), _participacion("solo_departamentos", ok=False)
    )
    avisos = " ".join(datos["meta"]["avisos"])
    assert "no coincide con los totales de ONPE" in avisos and "solo incluye departamentos" in avisos
    snaps = _snapshots()
    snaps[("provincial", "140103")] = _snap("provincial", "140103", {SOMOS: 1})
    snaps[("provincial", "140103")]["totales"]["contabilizadas"] = 1
    datos = MOD.construir(_base(), snaps, _geo_deptos(), _geo_lima(), _participacion())
    assert any("no suman el total de actas" in a for a in datos["meta"]["avisos"])


def test_geometria_cargos_y_marca_de_regiones_diminutas():
    datos = _datos()
    assert [c["k"] for c in datos["cargos"]] == ["provincial", "regional", "consejero", "distrital"]
    assert datos["meta"]["otros"] == NAC.OTROS and "240000" not in datos["detalle"]
    nac = _nac(datos)
    assert nac["240000"]["chico"] and not nac["010000"]["chico"] and nac["010000"]["d"] == "010000"
    assert nac["140100"]["c"] == "Alcalde provincial" and nac["010000"]["c"] == "Gobernador regional"
    for u in datos["nacional"]["unidades"]:
        for poligono in u["g"]:
            for anillo in poligono:
                assert len(anillo) % 2 == 0 and anillo[:2] == anillo[-2:]


# --- votos y tarjetas ---------------------------------------------------------------------------------------


def test_ficha_lista_las_cinco_primeras_y_agrupa_el_resto():
    ranking = [{"agrupacion": f"LISTA {i}", "votos": 100 - 10 * i, "pct": float(100 - 10 * i) / 4.0} for i in range(7)]
    res = {"ranking": ranking, "actas_totales": 10, "actas_contabilizadas": 9, "votos_validos": 400}
    f = MOD.ficha(res)
    assert len(f["top"]) == 5 and f["top"][0]["v"] == 100 and f["top"][4]["v"] == 60
    assert f["otros"] == {"pct": round(12.5 + 10.0, 2), "v": 50 + 40}
    assert f["margen"] == 2.5 and f["actas"] == 90.0 and f["cerrado"] is False
    assert MOD.ficha({**res, "ranking": ranking[:3]})["otros"] is None and MOD.ficha(None) is None


def test_blancos_y_nulos_salen_de_votos_emitidos_menos_validos():
    snaps = [
        _snap("regional", "010101", {SOMOS: 1}, emitidos=1000, validos=900),
        _snap("regional", "010102", {SOMOS: 1}, emitidos=500, validos=450),
    ]
    assert MOD.votos_emitidos(snaps) == (1500, 10.0)
    assert MOD.votos_emitidos([_snap("regional", "010101", {SOMOS: 1})]) == (0, None), "sin totales no hay porcentaje"
    assert MOD.votos_emitidos([_snap("regional", "010101", {SOMOS: 1}, emitidos=10, validos=20)])[1] is None


def test_hay_una_tarjeta_por_gobernador_alcalde_provincial_y_alcalde_distrital():
    datos = _datos()
    por_nivel = {n: [t["id"] for t in datos["tarjetas"] if t["nv"] == n] for n in "RPD"}
    assert por_nivel["R"] == ["R010000", "R140000", "R240000"]
    assert sorted(por_nivel["P"]) == ["P010100", "P010200", "P140100"] and sorted(por_nivel["D"]) == [
        "D010101",
        "D140101",
    ]
    assert [t["nv"] for t in datos["tarjetas"]] == ["R", "R", "R", "P", "P", "P", "D", "D"], (
        "regional, provincial y distrital"
    )


def test_cada_tarjeta_sabe_a_que_region_del_mapa_pertenece():
    t = _tarjetas(_datos())
    assert t["R010000"]["reg"] == "010000" and t["R010000"]["r"] == "Amazonas" and t["R140000"]["r"] == "Lima (región)"
    assert t["P140100"]["reg"] == "140100" and t["P140100"]["r"] == "Lima Metropolitana", "la provincia de Lima"
    assert t["D140101"]["reg"] == "140100" and t["D140101"]["prov"] == "140100" and t["D140101"]["dis"] == "140101"
    assert t["P010100"]["reg"] == "010000" and t["P010100"]["prov"] == "010100" and t["P010100"]["dis"] is None
    assert t["R010000"]["prov"] is None and t["R010000"]["dis"] is None


def test_las_tarjetas_traen_nombre_votos_participacion_y_actas_de_su_nivel():
    t = _tarjetas(_datos())
    assert t["P010100"]["n"] == "Chachapoyas" and t["D140101"]["n"] == "Dist 140101"
    assert t["P010100"]["f"]["top"][0]["p"] == "Somos Perú" and t["P010100"]["f"]["top"][0]["pct"] == round(
        100 * 5 / 9, 2
    )
    assert t["R010000"]["p"]["e"] == 1500 and t["P140100"]["p"]["e"] == 8000, "participacion de ONPE con cantidades"
    assert t["D140101"]["p"] == {"e": None, "a": None, "x": None, "pct": 70.0}, "de un distrito solo el porcentaje"
    assert t["P140100"]["a"]["j"] == 3 and t["P140100"]["dist"] == 2 and t["D140101"]["dist"] == 1
    assert t["R010000"]["bn"] == round(100 * (320 - 265) / 320, 2) and t["R010000"]["em"] == 320


def test_solo_el_gobernador_tiene_la_marca_de_segunda_eleccion():
    snaps = _snapshots()
    snaps[("regional", "240101")] = _snap(
        "regional", "240101", {SOMOS: 26, APP: 25, POPULAR: 25, "AHORA NACIÓN": 24}, jee=1
    )
    snaps[("provincial", "010101")] = _snap(
        "provincial", "010101", {SOMOS: 26, APP: 25, POPULAR: 25, "AHORA NACIÓN": 24}
    )
    t = _tarjetas(MOD.construir(_base(), snaps, _geo_deptos(), _geo_lima(), _participacion()))
    assert t["R240000"]["s"] is True and t["R010000"]["s"] is False
    assert t["P010100"]["s"] is False, "el 30 % es solo para gobernador regional"


def test_una_circunscripcion_sin_votos_no_tiene_tarjeta():
    snaps = _snapshots()
    snaps[("distrital", "010101")] = _snap("distrital", "010101", {})
    assert "D010101" not in _tarjetas(MOD.construir(_base(), snaps, _geo_deptos(), _geo_lima(), None))


def test_elegir_participacion_prefiere_el_ultimo_archivo_con_provincias():
    d = Path(tempfile.mkdtemp())
    carpeta = d / "participacion"
    carpeta.mkdir()
    assert MOD.elegir_participacion(d)[0] is None and "No hay participacion" in MOD.elegir_participacion(d)[1]
    viejo, nuevo = _participacion("completo"), _participacion("solo_departamentos")
    (carpeta / "participacion_20261112T100000Z.json").write_text(json.dumps(viejo), encoding="utf-8")
    (carpeta / "participacion_20261113T100000Z.json").write_text(json.dumps(nuevo), encoding="utf-8")
    datos, aviso = MOD.elegir_participacion(d)
    assert datos["alcance"] == "completo" and aviso is None, "el mas reciente que tiene provincias"
    (carpeta / "participacion_20261112T100000Z.json").unlink()
    datos, aviso = MOD.elegir_participacion(d)
    assert datos["alcance"] == "solo_departamentos" and "solo de departamentos" in aviso
    (carpeta / "participacion_20261114T100000Z.json").write_text(json.dumps({"esquema": 9}), encoding="utf-8")
    assert MOD.elegir_participacion(d)[0]["alcance"] == "solo_departamentos", "un esquema desconocido se salta"


# --- HTML y comando -----------------------------------------------------------------------------------------


def test_el_html_incrusta_los_datos_y_escapa_las_etiquetas():
    datos = _datos()
    datos["nacional"]["unidades"][0]["n"] = "Raro </script><b>x</b>"
    ruta = Path(tempfile.mkdtemp()) / "a.html"
    MOD.escribir_html(datos, ruta)
    html = ruta.read_text(encoding="utf-8")
    assert html.count("</script>") == 2 and MOD.MARCADOR not in html
    carga = re.search(r'<script id="datos" type="application/json">(.*?)</script>', html, re.S).group(1)
    assert json.loads(carga) == datos


def test_la_plantilla_tiene_un_unico_marcador_y_los_ids_que_usa_el_script():
    plantilla = MOD.PLANTILLA.read_text(encoding="utf-8")
    assert plantilla.count(MOD.MARCADOR) == 1
    usados = set(re.findall(r'\$\("([A-Za-z-]+)"\)', plantilla))
    definidos = set(re.findall(r'\bid="([A-Za-z-]+)"', plantilla))
    # ids que el propio script crea en tiempo de ejecucion (caja.id = "...")
    definidos |= set(re.findall(r'\.id\s*=\s*"([A-Za-z-]+)"', plantilla))
    assert usados and usados <= definidos, usados - definidos


def test_la_plantilla_no_depende_de_servidores_externos():
    plantilla = MOD.PLANTILLA.read_text(encoding="utf-8")
    externos = re.findall(r"""(?:src|href)=["']https?://[^"']*""", plantilla)
    assert not externos, externos
    for prohibido in ("fonts.googleapis", "cdn.jsdelivr", "raw.githubusercontent", "fetch("):
        assert prohibido not in plantilla, prohibido


def _correr(argv):
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        codigo = MOD.main(argv)
    return codigo, salida.getvalue()


def _carpeta(con_base=True, con_participacion=True):
    d = Path(tempfile.mkdtemp())
    (d / "geo").mkdir()
    if con_base:
        (d / "geo" / "peru_base.geojson").write_text(json.dumps(_base()), encoding="utf-8")
    for codigo, geo in _geo_deptos().items():
        (d / "geo" / f"departamento_{codigo}.geojson").write_text(json.dumps(geo), encoding="utf-8")
    (d / "geo" / "provincia_140100.geojson").write_text(json.dumps(_geo_lima()), encoding="utf-8")
    if con_participacion:
        (d / "participacion").mkdir()
        ruta = d / "participacion" / "participacion_20261113T004637Z.json"
        ruta.write_text(json.dumps(_participacion()), encoding="utf-8")
    return d


def test_main_escribe_el_dashboard_y_resume_en_pantalla():
    d = _carpeta()
    salida = d / "salidas"
    with mock.patch.object(MOD, "ultimos", return_value=_snapshots()):
        codigo, texto = _correr(["--data-dir", str(d), "--salida", str(salida)])
    assert codigo == 0, texto
    html = (salida / "04_dashboard.html").read_text(encoding="utf-8")
    assert 'id="escenario"' in html and "Amazonas" in html
    assert "Alcalde provincial" in texto and "Participacion: 74.685 %" in texto and "Escrito:" in texto
    assert "Tarjetas: 3 regionales, 3 provinciales, 2 distritales" in texto
    assert "Callao" in texto, "Callao se lista como region sin detalle"


def test_main_permite_elegir_la_carpeta_y_el_nombre_del_archivo():
    d = _carpeta()
    with mock.patch.object(MOD, "ultimos", return_value=_snapshots()):
        codigo, texto = _correr(["--data-dir", str(d), "--salida", str(d / "docs"), "--nombre", "index.html"])
    assert codigo == 0, texto
    assert (d / "docs" / "index.html").exists() and not (d / "docs" / "04_dashboard.html").exists()


def test_main_sin_participacion_avisa_y_sigue():
    d = _carpeta(con_participacion=False)
    with mock.patch.object(MOD, "ultimos", return_value=_snapshots()):
        codigo, texto = _correr(["--data-dir", str(d), "--salida", str(d / "s")])
    assert codigo == 0 and "Participacion: sin datos" in texto and "python -m erm2026.participacion" in texto


def test_main_sin_mapa_base_sale_con_2_y_sin_snapshots_con_1():
    codigo, texto = _correr(["--data-dir", str(_carpeta(con_base=False))])
    assert codigo == 2 and "construir_mapa_base.py" in texto
    with mock.patch.object(MOD, "ultimos", return_value={}):
        codigo, texto = _correr(["--data-dir", str(_carpeta())])
    assert codigo == 1 and "No hay snapshots" in texto


def _snap_nulo(emitidos=2417, validos=0, actas=100.0, primero="VOTOS NULOS"):
    return {
        "totales": {
            "totalVotosEmitidos": emitidos,
            "totalVotosValidos": validos,
            "actasContabilizadas": actas,
            "participacionCiudadana": 100.0,
        },
        "participantes": [
            {"nombreAgrupacionPolitica": primero, "totalVotosValidos": emitidos if primero == "VOTOS NULOS" else 10}
        ],
    }


def test_registro_nulo_se_detecta():
    assert MOD.es_registro_nulo(_snap_nulo())


def test_registro_nulo_no_marca_casos_normales_ni_parciales():
    assert not MOD.es_registro_nulo(None)
    assert not MOD.es_registro_nulo(_snap_nulo(actas=38.462))
    assert not MOD.es_registro_nulo(_snap_nulo(validos=525))
    assert not MOD.es_registro_nulo(_snap_nulo(emitidos=0))
    assert not MOD.es_registro_nulo(_snap_nulo(primero="ALIANZA PARA EL PROGRESO"))


def test_votos_emitidos_ignora_registro_nulo():
    normal = {"totales": {"totalVotosEmitidos": 1000, "totalVotosValidos": 800}}
    assert MOD.votos_emitidos([_snap_nulo(), normal]) == (1000, 20.0)


def test_participacion_distrito_ignora_registro_nulo():
    assert MOD.participacion_distrito(_snap_nulo()) is None


def test_aviso_registros_nulos_lista_distrito_y_cargos():
    snap = _snap_nulo()
    snap["meta"] = {"distrito": "BALSAPUERTO", "provincia": "ALTO AMAZONAS", "departamento": "LORETO"}
    normal = {"totales": {"totalVotosEmitidos": 10, "totalVotosValidos": 8}, "meta": {}}
    texto = MOD.aviso_registros_nulos(
        {("regional", "150202"): snap, ("provincial", "150202"): snap, ("regional", "999999"): normal}
    )
    assert "Balsapuerto" in texto and "Loreto" in texto and "999999" not in texto
    assert MOD.aviso_registros_nulos({("regional", "999999"): normal}) is None


def test_n_registros_nulos_cuenta_solo_los_nulos():
    normal = {"totales": {"totalVotosEmitidos": 10, "totalVotosValidos": 8}}
    assert MOD.n_registros_nulos([_snap_nulo(), normal, _snap_nulo()]) == 2
    assert MOD.n_registros_nulos([normal]) == 0


def test_los_textos_de_la_cabecera_se_pueden_cambiar_y_se_escapan(tmp_path):
    meta = {"eyebrow": "Segunda eleccion", "titulo": "Titulo <b>", "nota": "Corte del 23/11."}
    ruta = tmp_path / "x.html"
    MOD.escribir_html({"meta": meta}, ruta)
    html = ruta.read_text(encoding="utf-8")
    assert "Segunda eleccion" in html and "Titulo &lt;b&gt;" in html
    assert MOD.TITULO_BASE not in html and MOD.EYEBROW_BASE not in html
    assert MOD.NOTA_BASE + " Corte del 23/11." in html


def test_sin_textos_nuevos_la_plantilla_queda_igual(tmp_path):
    ruta = tmp_path / "y.html"
    MOD.escribir_html({}, ruta)
    esperado = MOD.PLANTILLA.read_text(encoding="utf-8").replace(MOD.MARCADOR, "{}")
    assert ruta.read_text(encoding="utf-8") == esperado


def test_el_enlace_entre_paginas_se_escapa_y_aparece_una_vez(tmp_path):
    meta = {"enlace_texto": "Ver <b>otra</b>", "enlace_url": "segunda-eleccion.html?a=1&b=2"}
    ruta = tmp_path / "z.html"
    MOD.escribir_html({"meta": meta}, ruta)
    html = ruta.read_text(encoding="utf-8")
    assert '<p class="lead-copy"><a href="segunda-eleccion.html?a=1&amp;b=2"' in html
    assert "Ver &lt;b&gt;otra&lt;/b&gt; &rarr;</a>" in html
    assert html.count(MOD.LEAD_META) == 1


def test_el_enlace_rechaza_esquemas_ejecutables(tmp_path):
    meta = {"enlace_texto": "x", "enlace_url": "javascript:alert(1)"}
    try:
        MOD.escribir_html({"meta": meta}, tmp_path / "w.html")
    except ValueError:
        return
    raise AssertionError("debio rechazar javascript:")


def test_el_historial_de_la_primera_eleccion_se_agrega_a_la_region_y_a_su_tarjeta():
    historial = {
        "regiones": {
            "010000": {
                "va_a_segunda": True,
                "corte": "2026-11-23T19:00:00.000Z",
                "votos_validos": 100,
                "actas_contabilizadas": 9,
                "actas_totales": 10,
                "ranking": [
                    {"agrupacion": "PARTIDO A", "votos": 60, "pct": 60.0},
                    {"agrupacion": "PARTIDO B", "votos": 40, "pct": 40.0},
                ],
            }
        }
    }
    h = MOD.ficha_historial(historial, "010000")
    assert h["va"] is True and h["f"]["votos"] == 100 and h["f"]["actas"] == 90.0
    assert [x["pct"] for x in h["f"]["top"]] == [60.0, 40.0]
    assert MOD.ficha_historial(historial, "020000") is None
    assert MOD.ficha_historial(None, "010000") is None
    tarjetas = [{"nv": "R", "reg": "010000"}, {"nv": "P", "reg": "010000"}, {"nv": "R", "reg": "020000"}]
    salida = MOD.con_historial(tarjetas, historial)
    assert "h" in salida[0] and "h" not in salida[1] and "h" not in salida[2]


def test_la_plantilla_distingue_la_pagina_de_la_segunda_eleccion():
    plantilla = MOD.PLANTILLA.read_text(encoding="utf-8")
    assert 'D.meta.modo === "segunda"' in plantilla
    assert "Sin segunda elección" in plantilla
    assert "Cargo en disputa: Gobernador regional" in plantilla


def test_la_plantilla_muestra_la_primera_eleccion_en_tarjetas_y_expediente():
    plantilla = MOD.PLANTILLA.read_text(encoding="utf-8")
    assert "Primera elección · corte " in plantilla
    assert "Primera elección (historial)" in plantilla
