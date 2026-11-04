"""Pruebas de analisis/construir_mapa_base.py: union, regla de Lima, geometrias invalidas, cache y comprobacion. Sin red."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
from pathlib import Path

from shapely.geometry import Point, shape

from ayudantes import ROOT


def _modulo():
    ruta = ROOT / "analisis" / "construir_mapa_base.py"
    spec = importlib.util.spec_from_file_location("construir_mapa_base_prueba", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


MOD = _modulo()


def _rect(x0, y0, x1, y1):
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]


def _geo(*poligonos):
    return {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"ID": "x"}, "geometry": {"type": "Polygon", "coordinates": p}}
            for p in poligonos
        ],
    }


def _datos(invalido_en=None):
    """Un cuadrado de 1x1 por departamento (partido en dos provincias); Lima es un rectangulo de 4x4 con su provincia
    de Lima a la derecha. `invalido_en` reemplaza ese departamento por un poligono en forma de corbata (invalido)."""
    deptos = {}
    for i, (codigo, _, _, tipo) in enumerate(MOD.REGIONES):
        if tipo != "departamento":
            continue
        x = 10.0 * (i + 1)
        deptos[codigo] = _geo(_rect(x, 0, x + 0.5, 1), _rect(x + 0.5, 0, x + 1, 1))
    deptos["140000"] = _geo(_rect(0, 0, 2, 4), _rect(2, 0, 4, 4))
    if invalido_en:
        x = 10.0 * ([r[0] for r in MOD.REGIONES].index(invalido_en) + 1)
        corbata = [[[x, 0], [x + 1, 1], [x + 1, 0], [x, 1], [x, 0]]]
        deptos[invalido_en] = _geo(corbata)
    return deptos, _geo(_rect(2, 0, 4, 4))


class _ClienteGeo:
    def __init__(self, deptos, provincia, *, sin=()):
        self.deptos, self.provincia, self.sin, self.pedidos = deptos, provincia, set(sin), []

    def geodatos(self, tipo, codigo):
        self.pedidos.append((tipo, codigo))
        if codigo in self.sin:
            return None
        return self.deptos.get(codigo) if tipo == "departamentos" else self.provincia


def _correr(argv, cliente):
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        codigo = MOD.main(argv, cliente=cliente)
    return codigo, salida.getvalue()


def _por_codigo(mapa):
    return {f["properties"]["codigo"]: f for f in mapa["features"]}


def test_construye_las_26_regiones_con_sus_propiedades():
    mapa = MOD.construir(*_datos())
    feats = mapa["features"]
    assert [f["properties"]["codigo"] for f in feats] == [r[0] for r in MOD.REGIONES]
    assert len(feats) == 26
    assert sum(f["properties"]["tipo"] == "departamento" for f in feats) == 25
    assert set(feats[0]["properties"]) == {"codigo", "tipo", "nombre", "abrev", "etiqueta_lon", "etiqueta_lat"}
    assert all(shape(f["geometry"]).is_valid for f in feats)


def test_lima_region_es_el_departamento_menos_la_provincia_de_lima():
    por = _por_codigo(MOD.construir(*_datos()))
    region, metro = shape(por["140000"]["geometry"]), shape(por["140100"]["geometry"])
    assert abs(region.area - 8.0) < 0.01, "Lima region es la mitad izquierda del rectangulo de 4x4"
    assert abs(metro.area - 8.0) < 0.01
    assert region.intersection(metro).area < 1e-6, "no se solapan: la provincia de Lima no esta dentro de la region"


def test_las_geometrias_invalidas_se_reparan():
    por = _por_codigo(MOD.construir(*_datos(invalido_en="200000")))
    puno = shape(por["200000"]["geometry"])
    assert puno.is_valid
    assert abs(puno.area - 0.5) < 1e-3, "la corbata se separa en dos triangulos y conserva su area"


def test_la_etiqueta_cae_dentro_de_la_region():
    for f in MOD.construir(*_datos())["features"]:
        p = f["properties"]
        assert shape(f["geometry"]).buffer(1e-3).contains(Point(p["etiqueta_lon"], p["etiqueta_lat"])), p["codigo"]


def test_main_escribe_usa_la_cache_y_no_sobrescribe_sin_permiso():
    d = Path(tempfile.mkdtemp())
    ruta = d / "geo" / "peru_base.geojson"
    c1 = _ClienteGeo(*_datos())
    assert _correr(["--data-dir", str(d)], c1)[0] == 0
    assert len(json.loads(ruta.read_text(encoding="utf-8"))["features"]) == 26
    assert len(c1.pedidos) == 26, "25 departamentos y la provincia de Lima"
    assert not list(ruta.parent.glob("*.tmp"))
    primero = ruta.read_text(encoding="utf-8")

    c2 = _ClienteGeo(*_datos())
    codigo, texto = _correr(["--data-dir", str(d)], c2)
    assert codigo == 1 and "Ya existe" in texto
    assert c2.pedidos == [] and ruta.read_text(encoding="utf-8") == primero, "no descarga ni escribe"

    c3 = _ClienteGeo(*_datos())
    assert _correr(["--data-dir", str(d), "--sobrescribir"], c3)[0] == 0
    assert c3.pedidos == [], "la segunda vez sale todo de data/geo"
    assert ruta.read_text(encoding="utf-8") == primero, "regenerar da el mismo archivo"

    c4 = _ClienteGeo(*_datos())
    assert _correr(["--data-dir", str(d), "--sobrescribir", "--refrescar"], c4)[0] == 0
    assert len(c4.pedidos) == 26, "--refrescar vuelve a bajar todo"


def test_comprobar_acepta_el_mapa_regenerado_y_detecta_cambios():
    d = Path(tempfile.mkdtemp())
    ruta = d / "geo" / "peru_base.geojson"
    assert _correr(["--data-dir", str(d), "--comprobar"], _ClienteGeo(*_datos()))[0] == 1, (
        "sin archivo no hay con que comparar"
    )
    _correr(["--data-dir", str(d)], _ClienteGeo(*_datos()))
    codigo, texto = _correr(["--data-dir", str(d), "--comprobar"], _ClienteGeo(*_datos()))
    assert codigo == 0 and "coincide" in texto

    mapa = json.loads(ruta.read_text(encoding="utf-8"))
    mapa["features"][0]["properties"]["nombre"] = "Otro"
    mapa["features"][1]["geometry"] = {"type": "Polygon", "coordinates": _rect(0, 0, 5, 5)}
    ruta.write_text(json.dumps(mapa), encoding="utf-8")
    codigo, texto = _correr(["--data-dir", str(d), "--comprobar"], _ClienteGeo(*_datos()))
    assert codigo == 1 and "nombre distinto" in texto and "la geometria difiere" in texto
    assert json.loads(ruta.read_text(encoding="utf-8")) == mapa, "--comprobar no escribe"


def test_si_onpe_no_devuelve_un_departamento_falla_sin_escribir():
    d = Path(tempfile.mkdtemp())
    codigo, texto = _correr(["--data-dir", str(d)], _ClienteGeo(*_datos(), sin=["250000"]))
    assert codigo == 2 and "250000" in texto
    assert not (d / "geo" / "peru_base.geojson").exists()
