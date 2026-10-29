"""Pruebas de los scripts de analisis/ (en subproceso) y el paquete instalado. Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from ayudantes import ROOT, T1


def test_el_paquete_se_importa_desde_cualquier_carpeta():
    import subprocess

    r = subprocess.run(
        [sys.executable, "-c", "import erm2026; print(erm2026.__version__)"],
        cwd=tempfile.mkdtemp(),
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and r.stdout.strip(), r.stderr


def test_avance_actas_escribe_en_la_carpeta_de_salida_indicada():
    import subprocess

    from erm2026.snapshots import guardar_snapshot

    d = Path(tempfile.mkdtemp())
    meta = {
        "cargo": "regional",
        "ubigeo": "990101",
        "distrito": "DIST UNO",
        "provincia": "PROV",
        "departamento": "DEP",
        "fecha_actualizacion": T1,
    }
    tot = {"fechaActualizacion": T1, "totalActas": 10, "contabilizadas": 8, "enviadasJee": 1, "pendientesJee": 1}
    guardar_snapshot(d / "data" / "snapshots", meta, tot, [], [])
    salida = d / "salidas"
    r = subprocess.run(
        [
            sys.executable,
            str(ROOT / "analisis" / "avance_actas.py"),
            "--data-dir",
            str(d / "data"),
            "--sin-graficos",
            "--salida",
            str(salida),
        ],
        capture_output=True,
        text=True,
        cwd=d,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert (salida / "01_avance_por_cargo_departamento.csv").exists()
    assert not (d / "analisis").exists(), "no debe escribir en analisis/ de la carpeta actual"


def test_mapa_jee_lima_sugiere_descargar_el_geojson_si_falta():
    import subprocess

    d = tempfile.mkdtemp()
    r = subprocess.run(
        [sys.executable, str(ROOT / "analisis" / "mapa_jee_lima.py"), "--data-dir", d],
        capture_output=True,
        text=True,
        cwd=d,
    )
    assert r.returncode == 1 and "--descargar-geojson" in r.stdout, r.stdout + r.stderr
