"""Pruebas de erm2026.geo. Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""

from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path

from ayudantes import _Captura, _geo_depto, _geojson_sintetico, _transporte_geo, cliente
from erm2026 import cliente_onpe as oc
from erm2026 import geo


def test_geo_y_nombres():
    c = cliente()
    filas = geo.cargar_distritos(c, "140100", Path(tempfile.mkdtemp()))
    assert len(filas) == 43
    assert geo.filtrar_por_nombre(filas, ["San_Isidro"])[0]["ubigeo"] == "140124"
    assert geo.filtrar_por_nombre(filas, ["Chorrillos"])[0]["ubigeo"] == "140108"
    try:
        geo.filtrar_por_nombre(filas, ["Atlantis"])
        assert False, "debia fallar con un distrito inexistente"
    except oc.ErrorOnpe:
        pass


def test_geo_distrito_sin_nombre_y_id_repetido():
    # Caso A (como 120113): mapa-calor lo lista pero el GeoJSON no trae ese ID.
    # Caso B (como 070916/070918): el GeoJSON repite un ID con dos nombres y falta el otro ID.
    gj = {
        "120100": _geojson_sintetico([("120101", "UNO"), ("120102", "DOS")]),
        "070900": _geojson_sintetico([("070901", "TRES"), ("070918", "CUATRO"), ("070918", "CINCO")]),
    }
    mc = {"120100": ["120101", "120102", "120113"], "070900": ["070901", "070916", "070918"]}
    c = oc.ClienteOnpe(transporte=_transporte_geo(gj, mc), intervalo_minimo=0, log=lambda m: None)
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
    except oc.ErrorOnpe:
        pass


def test_geo_refrescar_cache():
    d = Path(tempfile.mkdtemp())
    mc = {"120100": ["120101", "120113"]}
    viejo = {"120100": _geojson_sintetico([("120101", "UNO")])}  # falta 120113
    nuevo = {"120100": _geojson_sintetico([("120101", "UNO"), ("120113", "SEIS")])}  # ONPE lo corrige
    c1 = oc.ClienteOnpe(transporte=_transporte_geo(viejo, mc), intervalo_minimo=0, log=lambda m: None)
    c2 = oc.ClienteOnpe(transporte=_transporte_geo(nuevo, mc), intervalo_minimo=0, log=lambda m: None)
    assert {f["ubigeo"]: f["distrito"] for f in geo.cargar_distritos(c1, "120100", d)}["120113"] == "SIN NOMBRE 120113"
    # sin refrescar manda la cache, aunque ONPE ya haya corregido el GeoJSON
    assert {f["ubigeo"]: f["distrito"] for f in geo.cargar_distritos(c2, "120100", d)}["120113"] == "SIN NOMBRE 120113"
    # con refrescar se vuelve a leer y se sobrescribe la cache
    assert {f["ubigeo"]: f["distrito"] for f in geo.cargar_distritos(c2, "120100", d, refrescar=True)}[
        "120113"
    ] == "SEIS"
    assert {f["ubigeo"]: f["distrito"] for f in geo.cargar_distritos(c1, "120100", d)}["120113"] == "SEIS", (
        "la cache quedo actualizada"
    )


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
        except oc.ErrorOnpe:
            pass


def test_departamento_junta_todas_sus_provincias():
    gj, mc = _geo_depto()
    c = oc.ClienteOnpe(
        transporte=_transporte_geo(gj, mc, {"070000": ["070200", "070100"]}), intervalo_minimo=0, log=lambda m: None
    )
    cache = Path(tempfile.mkdtemp())
    filas = geo.cargar_distritos_departamento(c, "cusco", cache)
    assert [f["ubigeo"] for f in filas] == ["070101", "070102", "070201"], "orden por provincia y distrito"
    assert {(f["ubigeo"], f["n1"], f["n2"]) for f in filas} == {
        ("070101", "070000", "070100"),
        ("070102", "070000", "070100"),
        ("070201", "070000", "070200"),
    }
    assert (cache / "distritos_070100.json").exists() and (cache / "distritos_070200.json").exists()
    # ONPE sin provincias para ese departamento -> error claro, no una lista vacia
    c2 = oc.ClienteOnpe(transporte=_transporte_geo(gj, mc, {}), intervalo_minimo=0, log=lambda m: None)
    try:
        geo.cargar_distritos_departamento(c2, "cusco", Path(tempfile.mkdtemp()))
        assert False, "debia fallar"
    except oc.ErrorOnpe as e:
        assert "070000" in str(e) and "CUSCO" in str(e)
    # una provincia de otro departamento en la respuesta se ignora (no se mezclan departamentos)
    gj["140100"] = _geojson_sintetico([("140101", "OTRO")])
    mc["140100"] = ["140101"]
    c3 = oc.ClienteOnpe(
        transporte=_transporte_geo(gj, mc, {"070000": ["070100", "140100"]}), intervalo_minimo=0, log=lambda m: None
    )
    assert [f["ubigeo"] for f in geo.cargar_distritos_departamento(c3, "070000", Path(tempfile.mkdtemp()))] == [
        "070101",
        "070102",
    ]


def test_geo_catalogo_resuelve_sin_nombre_y_id_repetido():
    # El GeoJSON no trae 070916 y repite 070918 (MANITEA / KUMPIRUSHIATO): el catalogo estatico los resuelve.
    gj = {"070900": _geojson_sintetico([("070901", "TRES"), ("070918", "MANITEA"), ("070918", "KUMPIRUSHIATO")])}
    mc = {"070900": ["070901", "070916", "070918"]}
    c = oc.ClienteOnpe(transporte=_transporte_geo(gj, mc), intervalo_minimo=0, log=lambda m: None)
    d = Path(tempfile.mkdtemp())
    (d / "v1.json").write_text(
        json.dumps(
            [
                {"c_ubigeo": "070916", "c_nombre": "Kumpirushiato"},
                {"c_ubigeo": "070918", "c_nombre": "MANITEA"},
                {"c_ubigeo": None, "c_nombre": "ROTO"},  # un elemento invalido no rompe la lectura
            ]
        ),
        encoding="utf-8",
    )
    b = {f["ubigeo"]: f for f in geo.cargar_distritos(c, "070900", d)}
    assert b["070916"]["distrito"] == "KUMPIRUSHIATO" and b["070916"]["fuente_nombre"] == "catalogo", b["070916"]
    assert b["070918"]["distrito"] == "MANITEA" and b["070918"]["fuente_nombre"] == "catalogo", b["070918"]
    assert b["070901"]["distrito"] == "TRES" and b["070901"]["fuente_nombre"] == "geojson", "los normales no cambian"


def test_geo_sin_catalogo_conserva_los_rotulos_y_avisa():
    gj = {"070900": _geojson_sintetico([("070901", "TRES"), ("070918", "CUATRO"), ("070918", "CINCO")])}
    mc = {"070900": ["070901", "070916", "070918"]}
    c = oc.ClienteOnpe(transporte=_transporte_geo(gj, mc), intervalo_minimo=0, log=lambda m: None)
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
    c = oc.ClienteOnpe(transporte=_transporte_geo(gj, mc), intervalo_minimo=0, log=lambda m: None)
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


def test_geo_cache_ilegible_se_vuelve_a_leer_y_se_reescribe():
    c = cliente()
    d = Path(tempfile.mkdtemp())
    (d / "distritos_140100.json").write_text('[{"ubigeo": "1401', encoding="utf-8")  # cache truncada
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


def test_geo_cargar_distritos_rechaza_codigos_que_no_son_provincia():
    c = cliente()
    for malo in ("140103", "140000"):
        try:
            geo.cargar_distritos(c, malo, Path(tempfile.mkdtemp()))
        except oc.ErrorOnpe as e:
            assert "no es una provincia" in str(e), e
        else:
            raise AssertionError(f"{malo} debio rechazarse")


def test_geo_descargar_geojson_guarda_el_archivo_de_la_provincia():
    c = cliente()
    ruta = Path(tempfile.mkdtemp()) / "geo" / "provincia_140100.geojson"
    gj = geo.descargar_geojson(c, "140100", ruta)
    guardado = json.loads(ruta.read_text(encoding="utf-8"))
    assert guardado == gj and guardado["features"], "se guarda lo mismo que se devuelve"
    assert not list(ruta.parent.glob("*.tmp"))
    try:
        geo.descargar_geojson(c, "140103", ruta.parent / "otro.geojson")
    except oc.ErrorOnpe as e:
        assert "no es una provincia" in str(e), e
    else:
        raise AssertionError("un distrito no es una provincia")
