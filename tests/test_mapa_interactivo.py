"""Pruebas de analisis/mapa_interactivo.py: suma por provincia, casos de Lima y Callao, geometria y HTML. Sin red."""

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


def _cargar(nombre: str):
    """Carga un script de analisis/ y lo registra, porque mapa_interactivo importa a sus hermanos por nombre."""
    spec = importlib.util.spec_from_file_location(nombre, ROOT / "analisis" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nombre] = modulo
    spec.loader.exec_module(modulo)
    return modulo


_cargar("construir_mapa_base")
NAC = _cargar("mapa_nacional")
MOD = _cargar("mapa_interactivo")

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
    """GeoJSON de ONPE de juguete: (ID, nombre, coordenadas) por feature."""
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


def _snap(cargo, ubigeo, votos, contabilizadas=10, total=10):
    return {
        "meta": {"cargo": cargo, "ubigeo": ubigeo, "fecha_actualizacion": CORTE, "capturado_en": CORTE},
        "totales": {"contabilizadas": contabilizadas, "totalActas": total},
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
        _snap("regional", "010102", {SOMOS: 10, APP: 5}),
        _snap("regional", "010201", {APP: 80, SOMOS: 20}, contabilizadas=9),
        _snap("regional", "140105", {POPULAR: 100000}),  # provincia de Lima: no aporta a ninguna region con gobernador
        _snap("regional", "140201", {SOMOS: 30, APP: 25, POPULAR: 5}),
        _snap("regional", "240101", {POPULAR: 70, SOMOS: 60}),
        _snap("provincial", "140101", {APP: 90, SOMOS: 10}),
        _snap("provincial", "140102", {SOMOS: 70, APP: 69}),
    ]
    return {(x["meta"]["cargo"], x["meta"]["ubigeo"]): x for x in s}


def _datos():
    return MOD.construir(_base(), _snapshots(), _geo_deptos(), _geo_lima())


def _nacional(datos):
    return {u["i"]: u for u in datos["nacional"]["unidades"]}


def test_la_provincia_suma_los_votos_de_sus_distritos():
    det = {u["i"]: u for u in _datos()["detalle"]["010000"]["unidades"]}
    chach, bagua = det["010100"]["f"], det["010200"]["f"]
    assert chach["top"][0]["p"] == "Somos Perú" and chach["top"][0]["pct"] == round(100 * 110 / 165, 2)
    assert bagua["top"][0]["p"] == "Alianza para el Progreso" and bagua["margen"] == 60.0
    assert bagua["actas"] == 90.0, "9 de 10 actas contabilizadas"
    assert chach["votos"] == 165, "el voto en blanco no cuenta"


def test_lima_region_no_incluye_la_provincia_de_lima():
    datos = _datos()
    ids = [u["i"] for u in datos["detalle"]["140000"]["unidades"]]
    assert ids == ["140200", "140300"]
    lima = _nacional(datos)["140000"]["f"]
    assert lima["top"][0]["p"] == "Somos Perú", "los 100000 votos de la provincia de Lima no entran a Lima (region)"
    assert datos["detalle"]["140000"]["sub"].endswith("(sin la provincia de Lima)")


def test_provincia_sin_snapshots_queda_sin_datos():
    det = {u["i"]: u for u in _datos()["detalle"]["140000"]["unidades"]}
    assert det["140300"]["f"] is None
    assert det["140200"]["f"] is not None


def test_lima_metropolitana_muestra_distritos_con_el_voto_provincial():
    det = _datos()["detalle"]["140100"]
    assert det["unidad"] == "distritos" and det["sub"] == "Distritos · alcalde provincial"
    por_id = {u["i"]: u for u in det["unidades"]}
    assert por_id["140101"]["f"]["top"][0]["p"] == "Alianza para el Progreso"
    assert por_id["140102"]["f"]["top"][0]["p"] == "Somos Perú" and por_id["140102"]["f"]["cerrado"]
    assert por_id["140103"]["f"] is None


def test_el_callao_no_tiene_detalle():
    datos = _datos()
    assert "240000" not in datos["detalle"]
    assert _nacional(datos)["240000"]["d"] is None
    assert _nacional(datos)["010000"]["d"] == "010000"


def test_la_vista_nacional_coincide_con_mapa_nacional():
    base, snaps = _base(), _snapshots()
    esperado = NAC.resultados_por_region(base, snaps)
    por_id = _nacional(MOD.construir(base, snaps, _geo_deptos(), _geo_lima()))
    for codigo, res in esperado.items():
        primero = res["ranking"][0]
        assert por_id[codigo]["f"]["top"][0]["p"] == NAC.estilo_partido(primero["agrupacion"])[0]
        assert por_id[codigo]["f"]["votos"] == res["votos_validos"]


def test_marca_de_segunda_eleccion_solo_en_la_vista_nacional():
    snaps = _snapshots()
    reparto = {SOMOS: 26, APP: 25, POPULAR: 25, "AHORA NACIÓN": 24}  # el primero llega solo al 26 %
    snaps[("regional", "240101")] = _snap("regional", "240101", reparto)
    datos = MOD.construir(_base(), snaps, _geo_deptos(), _geo_lima())
    nac = _nacional(datos)
    assert nac["240000"]["s"] is True
    assert nac["010000"]["s"] is False and nac["140100"]["s"] is False, (
        "Amazonas supera el 30 %; Lima Metropolitana elige alcalde"
    )
    assert not any(u["s"] for det in datos["detalle"].values() for u in det["unidades"])


def test_la_vista_nacional_indica_el_cargo_que_se_mide_y_el_color_de_otros():
    datos = _datos()
    nac = _nacional(datos)
    assert nac["010000"]["c"] == "Gobernador regional" and nac["140100"]["c"] == "Alcalde provincial"
    assert datos["otros"] == NAC.OTROS and datos["nacional"]["n"] == "Primer lugar por región"
    assert datos["nacional"]["sub"] == "Resultados parciales al 31/10/2026 22:05 UTC"
    assert all(u["c"] is None for det in datos["detalle"].values() for u in det["unidades"])


def test_la_geometria_es_compacta_y_cerrada():
    for u in _datos()["nacional"]["unidades"]:
        for poligono in u["g"]:
            for anillo in poligono:
                assert len(anillo) % 2 == 0 and len(anillo) >= 8, "al menos 4 puntos: lon y lat planos"
                assert anillo[:2] == anillo[-2:], "anillo cerrado"


def test_las_regiones_diminutas_se_marcan():
    nac = _nacional(_datos())
    assert nac["240000"]["chico"] and nac["140100"]["chico"]
    assert not nac["010000"]["chico"]


def test_una_geometria_invalida_se_repara():
    corbata = [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]  # se cruza a si misma
    g = MOD.simplificar(_poligono(corbata), 0.001, 3)
    assert g.is_valid and abs(g.area - 0.5) < 1e-6


def test_el_html_incrusta_los_datos_y_escapa_las_etiquetas():
    datos = _datos()
    datos["nacional"]["unidades"][0]["n"] = "Raro </script><b>x</b>"
    ruta = Path(tempfile.mkdtemp()) / "a.html"
    MOD.escribir_html(datos, ruta)
    html = ruta.read_text(encoding="utf-8")
    assert html.count("</script>") == 2, "solo los dos cierres reales de la plantilla"
    carga = re.search(r'<script id="datos" type="application/json">(.*?)</script>', html, re.S).group(1)
    assert json.loads(carga) == datos
    assert MOD.MARCADOR not in html


def test_la_plantilla_tiene_un_unico_marcador_y_los_ids_que_usa_el_script():
    plantilla = MOD.PLANTILLA.read_text(encoding="utf-8")
    assert plantilla.count(MOD.MARCADOR) == 1
    for ident in ("mapa", "tarjeta", "titulo", "sub", "volver", "leyenda", "pie", "datos"):
        assert f'id="{ident}"' in plantilla, ident


def _correr(argv):
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        codigo = MOD.main(argv)
    return codigo, salida.getvalue()


def _carpeta_con_geo(con_base=True):
    d = Path(tempfile.mkdtemp())
    (d / "geo").mkdir()
    if con_base:
        (d / "geo" / "peru_base.geojson").write_text(json.dumps(_base()), encoding="utf-8")
    for codigo, geo in _geo_deptos().items():
        (d / "geo" / f"departamento_{codigo}.geojson").write_text(json.dumps(geo), encoding="utf-8")
    (d / "geo" / "provincia_140100.geojson").write_text(json.dumps(_geo_lima()), encoding="utf-8")
    return d


def test_main_escribe_el_html():
    d = _carpeta_con_geo()
    salida = d / "salidas"
    with mock.patch.object(NAC, "ultimos_snapshots", return_value=_snapshots()):
        codigo, texto = _correr(["--data-dir", str(d), "--salida", str(salida)])
    assert codigo == 0, texto
    html = (salida / "04_mapa_interactivo.html").read_text(encoding="utf-8")
    assert "<svg" in html and "Amazonas" in html and "Escrito:" in texto
    assert "Sin detalle" in texto and "Callao" in texto


def test_main_sin_mapa_base_sale_con_2_y_sin_snapshots_con_1():
    codigo, texto = _correr(["--data-dir", str(_carpeta_con_geo(con_base=False))])
    assert codigo == 2 and "construir_mapa_base.py" in texto
    with mock.patch.object(NAC, "ultimos_snapshots", return_value={}):
        codigo, texto = _correr(["--data-dir", str(_carpeta_con_geo())])
    assert codigo == 1 and "No hay snapshots" in texto


def test_una_region_sin_geojson_queda_sin_detalle():
    datos = MOD.construir(_base(), _snapshots(), {}, None)
    assert datos["detalle"] == {}
    assert all(u["d"] is None for u in datos["nacional"]["unidades"])
