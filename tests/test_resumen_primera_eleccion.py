"""Resumen de la primera eleccion: datos inventados, sin tocar los archivos reales."""

import importlib.util
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "analisis"))
_spec = importlib.util.spec_from_file_location(
    "resumen_primera_eleccion", RAIZ / "analisis" / "resumen_primera_eleccion.py"
)
MOD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MOD)

BASE = {
    "features": [
        {"properties": {"codigo": "010000", "nombre": "Amazonas"}},
        {"properties": {"codigo": "020000", "nombre": "Ancash"}},
        {"properties": {"codigo": "030000", "nombre": "Apurimac"}},
        {"properties": {"codigo": "140100", "nombre": "Lima Metropolitana"}},
    ]
}


def _res(votos):
    total = sum(v for _, v in votos)
    ranking = [
        {"agrupacion": n, "votos": v, "pct": 100 * v / total} for n, v in sorted(votos, key=lambda p: (-p[1], p[0]))
    ]
    return {
        "distritos": 2,
        "votos_validos": total,
        "ranking": ranking,
        "actas_contabilizadas": 9,
        "actas_totales": 10,
        "corte_min": "2026-10-31T10:00:00Z",
        "corte_max": "2026-11-01T10:00:00Z",
    }


def test_el_resumen_marca_las_regiones_que_van_a_segunda_y_omite_las_vacias():
    reparto = [("A", 25), ("B", 24), ("C", 23), ("D", 28)]  # el primero no llega al 30 %
    resultados = {
        "010000": _res(reparto),
        "020000": _res([("A", 60), ("B", 40)]),
        "030000": None,
        "140100": _res(reparto),
    }
    resumen = MOD.construir_resumen(BASE, resultados, "2026-12-14")
    regiones = resumen["regiones"]
    assert set(regiones) == {"010000", "020000", "140100"}
    assert regiones["010000"]["va_a_segunda"] is True
    assert regiones["010000"]["ranking"][0] == {"agrupacion": "D", "votos": 28, "pct": 28.0}
    assert regiones["020000"]["va_a_segunda"] is False
    assert regiones["140100"]["va_a_segunda"] is False  # Lima Metropolitana elige alcalde
    assert regiones["140100"]["cargo"] == "Alcalde provincial"
    assert regiones["010000"]["cargo"] == "Gobernador regional"
    assert json.loads(json.dumps(resumen)) == resumen


def test_los_cortes_de_la_segunda_eleccion_se_detectan():
    snapshots = {
        ("regional", "010101"): {"meta": {"fecha_actualizacion": "2026-11-23T19:00:32.1Z"}},
        ("regional", "020101"): {"meta": {"fecha_actualizacion": "2026-12-08T04:05:00.0Z"}},
    }
    assert MOD.cortes_fuera_de_rango(snapshots) == ["020101"]
    assert MOD.cortes_fuera_de_rango({k: v for k, v in snapshots.items() if k[1] == "010101"}) == []
