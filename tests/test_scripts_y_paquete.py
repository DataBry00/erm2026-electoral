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


def test_los_comandos_del_readme_funcionan_con_los_datos_de_ejemplo(tmp_path):
    import shutil
    import subprocess

    ejemplo = ROOT / "data" / "ejemplo"
    geojson = ROOT / "data" / "geo" / "provincia_140100.geojson"

    def correr(*args):
        r = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, cwd=tmp_path)
        assert r.returncode == 0, (args, r.stdout[-600:], r.stderr[-600:])

    correr(ROOT / "analisis" / "avance_actas.py", "--data-dir", ejemplo, "--salida", tmp_path / "s1")
    assert (tmp_path / "s1" / "01_avance_por_cargo_departamento.csv").exists()
    assert (tmp_path / "s1" / "01_pct_en_jee.png").exists()
    correr(ROOT / "analisis" / "margenes.py", "--data-dir", ejemplo, "--salida", tmp_path / "s2")
    assert (tmp_path / "s2" / "02_margenes_actuales_factor1.0.csv").exists()
    assert (tmp_path / "s2" / "02_histograma_margenes.png").exists()
    correr(
        ROOT / "analisis" / "mapa_jee_lima.py", "--data-dir", ejemplo, "--geojson", geojson, "--salida", tmp_path / "s3"
    )
    assert (tmp_path / "s3" / "03_mapa_jee_lima_distrital.csv").exists()
    copia = tmp_path / "ejemplo"  # analytics escribe en la carpeta de datos: se prueba sobre una copia
    shutil.copytree(ejemplo, copia)
    correr("-m", "erm2026.analytics", "--data-dir", copia)
    assert (copia / "consolidado_votos.csv").exists()
