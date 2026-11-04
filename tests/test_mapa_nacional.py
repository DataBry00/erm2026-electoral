"""Pruebas de analisis/mapa_nacional.py: suma por region, marcas y ejecucion en subproceso. Sin red y con datos sinteticos."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

from ayudantes import ROOT
from erm2026.snapshots import guardar_snapshot

FECHA_VIEJA = "2026-10-15T12:00:00.000Z"
FECHA_NUEVA = "2026-10-16T12:00:00.000Z"


def _modulo():
    ruta = ROOT / "analisis" / "mapa_nacional.py"
    spec = importlib.util.spec_from_file_location("mapa_nacional_prueba", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _base(ruta: Path) -> dict:
    """Mapa base de juguete con tres regiones: Amazonas, Lima (region) y Lima Metropolitana."""

    def region(codigo, nombre, abrev, x):
        anillo = [[x, -5.0], [x + 1, -5.0], [x + 1, -4.0], [x, -4.0], [x, -5.0]]
        return {
            "type": "Feature",
            "properties": {
                "codigo": codigo,
                "tipo": "departamento",
                "nombre": nombre,
                "abrev": abrev,
                "etiqueta_lon": x + 0.5,
                "etiqueta_lat": -4.5,
            },
            "geometry": {"type": "Polygon", "coordinates": [anillo]},
        }

    base = {
        "type": "FeatureCollection",
        "features": [
            region("010000", "Amazonas", "AMA", -78.0),
            region("140000", "Lima (región)", "LIM", -76.5),
            region("140100", "Lima Metropolitana", "LMA", -75.0),
        ],
    }
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(base), encoding="utf-8")
    return base


def _snapshot(data: Path, cargo: str, ubigeo: str, votos: dict, fecha: str = FECHA_NUEVA, blancos: int = 0) -> None:
    filas = [
        {"codigoAgrupacionPolitica": str(100 + i), "nombreAgrupacionPolitica": n, "totalVotosValidos": v}
        for i, (n, v) in enumerate(votos.items())
    ]
    if blancos:
        filas.append(
            {
                "codigoAgrupacionPolitica": "80",
                "nombreAgrupacionPolitica": "VOTOS EN BLANCO",
                "totalVotosValidos": blancos,
            }
        )
    meta = {
        "cargo": cargo,
        "ubigeo": ubigeo,
        "distrito": "D" + ubigeo,
        "provincia": "P",
        "departamento": "DEP",
        "fecha_actualizacion": fecha,
    }
    totales = {"fechaActualizacion": fecha, "totalActas": 10, "contabilizadas": 9, "enviadasJee": 1, "pendientesJee": 0}
    guardar_snapshot(data / "snapshots", meta, totales, filas, [])


def _resultados(data: Path, base: dict) -> dict:
    m = _modulo()
    return m.resultados_por_region(base, m.ultimos_snapshots(data / "snapshots"))


def test_la_region_suma_los_distritos_y_deja_fuera_blancos_y_nulos():
    d = Path(tempfile.mkdtemp())
    base = _base(d / "geo" / "base.geojson")
    _snapshot(d, "regional", "010101", {"PARTIDO A": 60, "PARTIDO B": 30}, blancos=500)
    _snapshot(d, "regional", "010102", {"PARTIDO A": 40, "PARTIDO B": 40}, blancos=500)
    res = _resultados(d, base)["010000"]
    assert [r["agrupacion"] for r in res["ranking"]] == ["PARTIDO A", "PARTIDO B"]
    assert [r["votos"] for r in res["ranking"]] == [100, 70]
    assert res["votos_validos"] == 170, "los votos en blanco (codigo 80) no cuentan"
    assert res["distritos"] == 2 and res["actas_contabilizadas"] == 18 and res["actas_totales"] == 20
    assert round(res["ranking"][0]["pct"], 2) == 58.82
    assert _modulo().margen(res) == (res["ranking"][0]["pct"] - res["ranking"][1]["pct"], 30)


def test_usa_solo_el_ultimo_snapshot_de_cada_distrito():
    d = Path(tempfile.mkdtemp())
    base = _base(d / "geo" / "base.geojson")
    _snapshot(d, "regional", "010101", {"PARTIDO A": 10, "PARTIDO B": 50}, fecha=FECHA_VIEJA)
    _snapshot(d, "regional", "010101", {"PARTIDO A": 70, "PARTIDO B": 50}, fecha=FECHA_NUEVA)
    res = _resultados(d, base)["010000"]
    assert res["ranking"][0] == {"agrupacion": "PARTIDO A", "votos": 70, "pct": 70 / 120 * 100}
    assert res["corte_max"] == FECHA_NUEVA


def test_lima_metropolitana_sale_de_la_provincial_y_lima_region_no_incluye_la_provincia_de_lima():
    d = Path(tempfile.mkdtemp())
    base = _base(d / "geo" / "base.geojson")
    _snapshot(d, "provincial", "140101", {"PARTIDO A": 80, "PARTIDO B": 20})
    _snapshot(d, "provincial", "140201", {"PARTIDO A": 5, "PARTIDO B": 95})  # otra provincia: no cuenta
    _snapshot(d, "regional", "140201", {"PARTIDO A": 5, "PARTIDO B": 95})
    _snapshot(d, "regional", "140101", {"PARTIDO A": 999, "PARTIDO B": 1})  # no deberia existir: se ignora
    res = _resultados(d, base)
    assert res["140100"]["votos_validos"] == 100 and res["140100"]["ranking"][0]["agrupacion"] == "PARTIDO A"
    assert res["140000"]["votos_validos"] == 100 and res["140000"]["ranking"][0]["agrupacion"] == "PARTIDO B"


def test_una_region_sin_votos_queda_sin_datos():
    d = Path(tempfile.mkdtemp())
    base = _base(d / "geo" / "base.geojson")
    _snapshot(d, "regional", "010101", {"PARTIDO A": 0, "PARTIDO B": 0})
    assert _resultados(d, base) == {"010000": None, "140000": None, "140100": None}


def test_marca_segunda_eleccion_si_el_primer_lugar_no_llega_al_30_por_ciento():
    m = _modulo()

    def res(pct):
        return {"ranking": [{"agrupacion": "A", "votos": 1, "pct": pct}, {"agrupacion": "B", "votos": 1, "pct": 5.0}]}

    assert m.va_a_segunda_eleccion("010000", res(29.9)) is True
    assert m.va_a_segunda_eleccion("010000", res(30.0)) is False
    assert m.va_a_segunda_eleccion("010000", None) is False
    assert m.va_a_segunda_eleccion("140100", res(20.0)) is False, "Lima Metropolitana elige alcalde, no gobernador"


def _ejecutar(d: Path, *extra: str) -> subprocess.CompletedProcess:
    base = d / "base.geojson"
    _base(base)
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "analisis" / "mapa_nacional.py"),
            "--data-dir",
            str(d),
            "--geojson",
            str(base),
            *extra,
        ],
        capture_output=True,
        text=True,
        cwd=d,
    )


def test_el_script_escribe_el_csv_y_el_mapa_en_la_carpeta_de_salida_indicada():
    d = Path(tempfile.mkdtemp())
    _snapshot(d, "regional", "010101", {"PARTIDO A": 60, "PARTIDO B": 30})
    _snapshot(d, "provincial", "140101", {"RENOVACIÓN POPULAR PERÚ": 70, "AVANZA PAÍS": 69, "OTRO": 10})
    salida = d / "salidas"
    r = _ejecutar(d, "--salida", str(salida))
    assert r.returncode == 0, r.stdout + r.stderr
    df = pd.read_csv(salida / "04_ganadores_por_region.csv", dtype={"codigo": str})
    assert list(df["codigo"]) == ["010000", "140000", "140100"]
    ama = df[df["codigo"] == "010000"].iloc[0]
    assert ama["primero"] == "PARTIDO A" and ama["votos_primero"] == 60 and ama["margen_votos"] == 30
    assert bool(ama["segunda_eleccion"]) is False
    lima = df[df["codigo"] == "140100"].iloc[0]
    assert lima["margen_pp"] < 1.0
    assert pd.isna(df[df["codigo"] == "140000"].iloc[0]["primero"]), "Lima (region) no tiene datos en este caso"
    assert (salida / "04_mapa_nacional.png").stat().st_size > 10_000
    assert not (d / "analisis").exists(), "no debe escribir en analisis/ de la carpeta actual"


def test_con_sin_graficos_no_crea_el_mapa():
    d = Path(tempfile.mkdtemp())
    _snapshot(d, "regional", "010101", {"PARTIDO A": 60, "PARTIDO B": 30})
    salida = d / "salidas"
    r = _ejecutar(d, "--salida", str(salida), "--sin-graficos")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (salida / "04_ganadores_por_region.csv").exists()
    assert not (salida / "04_mapa_nacional.png").exists()


def test_sin_snapshots_o_sin_mapa_base_termina_con_error_y_un_mensaje():
    d = Path(tempfile.mkdtemp())
    r = _ejecutar(d, "--salida", str(d / "salidas"))
    assert r.returncode == 1 and "No hay snapshots" in r.stdout
    r = subprocess.run(
        [sys.executable, str(ROOT / "analisis" / "mapa_nacional.py"), "--data-dir", str(d)],
        capture_output=True,
        text=True,
        cwd=d,
    )
    assert r.returncode == 2 and "No existe el mapa base" in r.stdout
