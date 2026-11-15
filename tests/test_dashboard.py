"""Pruebas de analisis/dashboard.py: avance, participacion, detalle, resumen, eleccion de archivo y HTML. Sin red."""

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


def _snap(cargo, ubigeo, votos, total=10, jee=0, pend=0, participacion=None):
    totales = {
        "totalActas": total,
        "contabilizadas": total - jee - pend,
        "enviadasJee": jee,
        "pendientesJee": pend,
    }
    if participacion is not None:
        totales["participacionCiudadana"] = participacion
    return {
        "meta": {"cargo": cargo, "ubigeo": ubigeo, "fecha_actualizacion": CORTE, "capturado_en": CORTE},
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
        _snap("regional", "010101", {SOMOS: 100, APP: 50}),
        _snap("regional", "010102", {SOMOS: 10, APP: 5}, jee=2),
        _snap("regional", "010201", {APP: 80, SOMOS: 20}),
        _snap("regional", "140105", {POPULAR: 100000}),  # provincia de Lima: no aporta a ninguna region con gobernador
        _snap("regional", "140201", {SOMOS: 30, APP: 25, POPULAR: 5}),
        _snap("regional", "240101", {POPULAR: 70, SOMOS: 60}, jee=1),
        _snap("provincial", "140101", {APP: 90, SOMOS: 10}, participacion=75.5),
        _snap("provincial", "140102", {SOMOS: 70, APP: 69}, jee=3, participacion=60.25),
        _snap("provincial", "010101", {SOMOS: 5, APP: 4}),
        _snap("distrital", "010101", {SOMOS: 5}),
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
    return MOD.construir(
        _base(),
        _snapshots(),
        _geo_deptos(),
        _geo_lima(),
        _participacion() if part == "si" else None,
    )


def _nac(datos):
    return {u["i"]: u for u in datos["nacional"]["unidades"]}


def test_avance_por_cargo_suma_las_actas_de_los_ultimos_snapshots():
    av = _datos()["avance"]
    assert set(av) == {"provincial", "regional", "distrital"}, "no hay consejero: no aparece"
    assert av["provincial"]["t"] == 30 and av["provincial"]["j"] == 3 and av["provincial"]["c"] == 27
    assert av["regional"]["t"] == 60 and av["regional"]["j"] == 3 and av["regional"]["p"] == 0
    assert av["provincial"]["distritos"] == 3 and av["provincial"]["corte_texto"] == "31/10/2026 22:05 UTC"


def test_la_vista_nacional_trae_participacion_y_actas_de_cada_region():
    nac = _nac(_datos())
    assert nac["010000"]["p"] == {"e": 1500, "a": 1090, "x": 410, "pct": round(100 * 1090 / 1500, 3)}
    assert nac["140100"]["p"]["e"] == 8000, "Lima Metropolitana sale de la provincia de Lima"
    assert nac["140000"]["p"]["e"] == 700, "Lima (region) = departamento de Lima menos la provincia de Lima"
    assert nac["010000"]["a"] == {"t": 30, "c": 28, "j": 2, "p": 0}
    assert nac["140100"]["a"]["j"] == 3 and nac["240000"]["a"]["j"] == 1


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


def test_sin_participacion_la_pagina_igual_se_construye_y_lo_dice():
    datos = _datos(part=None)
    assert datos["participacion"] is None
    assert all(u["p"] is None for u in datos["nacional"]["unidades"])
    assert datos["detalle"]["010000"]["unidades"][0]["p"] is None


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


def test_el_resumen_cuenta_lideres_ajustados_segunda_eleccion_y_actas_en_el_jee():
    snaps = _snapshots()
    snaps[("regional", "240101")] = _snap(
        "regional", "240101", {SOMOS: 26, APP: 25, POPULAR: 25, "AHORA NACIÓN": 24}, jee=1
    )
    snaps[("regional", "010101")] = _snap("regional", "010101", {"MOVIMIENTO REGIONAL X": 100, SOMOS: 50})
    datos = MOD.construir(_base(), snaps, _geo_deptos(), _geo_lima(), _participacion())
    r = datos["resumen"]
    por_nombre = {x["p"]: x for x in r["partidos"]}
    assert por_nombre["Somos Perú"]["n"] >= 1 and r["partidos"][-1]["p"] == "Otros partidos y movimientos"
    assert r["regiones"] == 4 and r["segunda_eleccion"] == 1 and r["sin_datos"] == 0
    assert [x["n"] for x in r["jee"]][:1] == ["Lima Metropolitana"] and r["jee"][0]["j"] == 3
    assert all(x["j"] > 0 for x in r["jee"])


def test_geometria_cargos_y_color_de_otros_para_la_interfaz():
    datos = _datos()
    assert [c["k"] for c in datos["cargos"]] == ["provincial", "regional", "consejero", "distrital"]
    assert datos["meta"]["otros"] == NAC.OTROS and "Callao" not in [d["n"] for d in datos["detalle"].values()]
    assert "240000" not in datos["detalle"] and _nac(datos)["240000"]["chico"] and not _nac(datos)["010000"]["chico"]
    for u in datos["nacional"]["unidades"]:
        for poligono in u["g"]:
            for anillo in poligono:
                assert len(anillo) % 2 == 0 and anillo[:2] == anillo[-2:]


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
    ids = (
        "tema",
        "avance-cargos",
        "avance-cuerpo",
        "part-cuerpo",
        "res-partidos",
        "res-datos",
        "ruta",
        "volver",
        "modos",
        "mapa",
        "leyenda",
        "buscar",
        "csv",
        "tabla",
        "acerca-cuerpo",
        "tarjeta",
        "datos",
    )
    for ident in ids:
        assert f'id="{ident}"' in plantilla, ident
    usados = set(re.findall(r'\$\("([a-z-]+)"\)', plantilla))
    assert usados <= set(ids), usados - set(ids)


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
    assert "<svg" in html and "Amazonas" in html
    assert "Alcalde provincial" in texto and "Participacion: 74.685 %" in texto and "Escrito:" in texto
    assert "Callao" in texto, "Callao se lista como region sin detalle"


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
