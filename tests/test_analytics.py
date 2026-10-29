"""Pruebas de erm2026.analytics. Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

from ayudantes import (
    AREQ,
    ATE,
    FIXTURES,
    ROOT,
    T1,
    T2,
    _escribir_snapshot,
    _snap,
    _snapshots_con_ruptura,
    cliente,
)
from erm2026 import analytics, poller
from erm2026.snapshots import Estado


def test_rupturas_deteccion_y_marcas():
    _, snaps = _snapshots_con_ruptura()
    df = analytics.cargar_snapshots(snaps)
    rup = analytics.detectar_rupturas(df)
    assert list(rup["ubigeo"]) == ["070101", "070104"], list(rup["ubigeo"])  # ni el normal ni el de un corte
    r1, r4 = rup.iloc[0], rup.iloc[1]
    assert (r1["codigo_agrupacion"], r1["votos_previo"], r1["votos_actual"], r1["dif_votos"]) == ("10", 8782, 0, -8782)
    assert r1["nulos_dif"] == 8782 and bool(r1["coincide_con_nulos"]) and r1["emitidos_dif"] == 0
    assert not bool(r1["ausente_en_corte_actual"])
    assert r4["dif_votos"] == -500 and r4["nulos_dif"] == 500 and bool(r4["ausente_en_corte_actual"])
    assert "causa por confirmar" in r1["nota"], "no se afirma la causa"
    # marca de serie: TODAS las filas de la serie rota (070101: 2 cortes; 070104: solo el corte donde existia la fila)
    m = analytics.marcar_rupturas(df, rup)
    marcadas = m[m["ruptura_serie"]]
    assert sorted(zip(marcadas["ubigeo"], marcadas["codigo_agrupacion"])) == [
        ("070101", "10"),
        ("070101", "10"),
        ("070104", "10"),
    ]
    assert not m.loc[m["ubigeo"].isin(["070102", "070103"]), "ruptura_serie"].any()
    # sin datos: DataFrame vacio con las columnas esperadas
    vacio = analytics.detectar_rupturas(analytics.pd.DataFrame())
    assert vacio.empty and list(vacio.columns) == analytics.COLUMNAS_RUPTURA


def test_rupturas_en_evolucion_ranking_y_main():
    d, snaps = _snapshots_con_ruptura()
    df = analytics.cargar_snapshots(snaps)
    ev = analytics.evolucion_por_distrito(df, "regional")  # sin pasar rupturas: las calcula solo
    f1 = ev[(ev["ubigeo"] == "070101") & (ev["agrupacion"] == "PROGRESEMOS")]
    f2 = ev[(ev["ubigeo"] == "070102") & (ev["agrupacion"] == "PROGRESEMOS")]
    assert len(f1) == 1 and bool(f1["cruza_ruptura"].iloc[0]) and int(f1["dif_votos"].iloc[0]) == -8782
    assert len(f2) == 1 and not bool(f2["cruza_ruptura"].iloc[0]) and int(f2["dif_votos"].iloc[0]) == 50
    rk = analytics.ranking_ultimo_corte(df, "regional")
    pr = rk[rk["codigo_agrupacion"] == "10"].iloc[0]
    # ultimo corte: 070101 -> 0, 070102 -> 150, 070103 -> 70 (070104 ya no tiene fila de PROGRESEMOS)
    assert int(pr["votos"]) == 220 and int(pr["distritos"]) == 3 and int(pr["distritos_con_ruptura"]) == 1
    assert analytics.main(["--data-dir", str(d)]) == 0
    out = (d / "rupturas.csv").read_text(encoding="utf-8").splitlines()
    assert len(out) == 3 and out[0].startswith("cargo,ubigeo,distrito"), out  # encabezado + 2 rupturas
    assert "ruptura_serie" in (d / "consolidado_votos.csv").read_text(encoding="utf-8").splitlines()[0]


def test_analytics_separa_error_de_aviso():
    d = Path(tempfile.mkdtemp())
    snaps = d / "snapshots"
    snaps.mkdir()
    f = [("10", "AAA", 600), ("11", "BBB", 300), ("80", "VOTOS EN BLANCO", 60), ("81", "VOTOS NULOS", 40)]
    _snap(
        snaps,
        "070201",
        "CON ERROR",
        "2026-10-17T17:00:00.000Z",
        f,
        1000,
        problemas=["[ERROR] suma_emitidos: suma de todas las filas=1010 != totalVotosEmitidos=1000"],
    )
    _snap(
        snaps,
        "070202",
        "SOLO AVISO",
        "2026-10-17T17:00:00.000Z",
        f,
        1000,
        problemas=["[AVISO] suma_pct_validos: suma % validos=0.000"],
    )
    _snap(snaps, "070203", "LIMPIO", "2026-10-17T17:00:00.000Z", f, 1000)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert analytics.main(["--data-dir", str(d)]) == 0
    assert "1 snapshot(s) con ERROR de validacion y 1 solo con AVISO" in buf.getvalue(), buf.getvalue()[:400]
    df = analytics.cargar_snapshots(snaps)
    assert df.groupby("distrito")["con_error"].any().to_dict() == {
        "CON ERROR": True,
        "SOLO AVISO": False,
        "LIMPIO": False,
    }


def test_regional_y_analytics():
    d = Path(tempfile.mkdtemp())
    c = cliente()
    for cargo, dist in (("provincial", ATE), ("regional", AREQ)):
        est = Estado(d / f"estado_{cargo}.json")
        r = poller.ejecutar_ciclo(c, [dist], [cargo], est, d / "snapshots")
        assert r["guardados"] == 1 and r["con_problemas"] == 0, (cargo, r)
    df = analytics.cargar_snapshots(d / "snapshots")
    assert set(df["cargo"]) == {"provincial", "regional"}
    assert df.groupby("cargo")["ubigeo"].nunique().to_dict() == {"provincial": 1, "regional": 1}
    esp = df[df["es_blanco"] | df["es_nulo"]]
    assert len(esp) == 4, "2 filas especiales por cargo"
    r = analytics.ranking_ultimo_corte(df, "provincial")
    t = FIXTURES["d_totales_E3_140103"]["body"]["data"]
    assert int(r["votos"].sum()) == t["totalVotosValidos"], "el ranking no incluye blancos ni nulos"


def test_analytics_cargos_fase_4():
    d = Path(tempfile.mkdtemp())
    (d / "snapshots").mkdir()
    t = FIXTURES["f4_totales_consejero_dist_060601"]["body"]["data"]
    filas = FIXTURES["f4_participantes_ubic_consejero_dist_060601"]["body"]["data"]
    _escribir_snapshot(
        d / "snapshots", "consejero", "060601", "CHOTA", "CHOTA", "CAJAMARCA", t["fechaActualizacion"], t, filas
    )
    with contextlib.redirect_stdout(io.StringIO()):
        assert analytics.main(["--data-dir", str(d), "--cargo", "consejero"]) == 0
    df = analytics.cargar_snapshots(d / "snapshots")
    r = analytics.ranking_ultimo_corte(df, "consejero")
    assert int(r["votos"].sum()) == t["totalVotosValidos"] and int(r.iloc[0]["votos"]) == 6350
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            analytics.main(["--data-dir", str(d), "--cargo", "alcalde"])
        assert False, "debia rechazar un cargo desconocido"
    except SystemExit as e:
        assert e.code == 2


def test_analytics_distritos_sin_votos_se_listan_tal_cual():
    d = Path(tempfile.mkdtemp())
    snaps = d / "snapshots"
    snaps.mkdir()
    c1, c2 = "2026-10-17T17:00:00.000Z", "2026-10-17T17:05:00.000Z"
    ceros = [("10", "AAA", 0), ("11", "BBB", 0), ("80", "VOTOS EN BLANCO", 0), ("81", "VOTOS NULOS", 0)]
    normal = [("10", "AAA", 600), ("11", "BBB", 300), ("80", "VOTOS EN BLANCO", 60), ("81", "VOTOS NULOS", 40)]
    _snap(snaps, "120612", "SIN VOTOS", c1, ceros, 0, actas=0.0)
    _snap(snaps, "120601", "NORMAL", c1, normal, 1000)
    # un distrito con votos en un corte anterior y 0 en el ultimo tambien se muestra (es lo que dice el ultimo corte)
    _snap(snaps, "120602", "SE VACIO", c1, normal, 1000)
    _snap(snaps, "120602", "SE VACIO", c2, ceros, 0, actas=0.0)
    df = analytics.cargar_snapshots(snaps)
    sv = analytics.distritos_sin_votos(df, "regional")
    assert sorted(sv["ubigeo"]) == ["120602", "120612"], sv
    assert (sv["votos"] == 0).all() and (sv["actas_contabilizadas_pct"] == 0.0).all()
    assert analytics.distritos_sin_votos(df, "provincial").empty
    rk = analytics.ranking_ultimo_corte(df, "regional")
    assert rk["distritos"].max() == 3, "siguen contando en el ranking, con 0 votos"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert analytics.main(["--data-dir", str(d)]) == 0
    salida = buf.getvalue()
    assert "Distritos sin votos contabilizados en regional" in salida and "SIN VOTOS" in salida, salida[:600]


def test_evolucion_no_parte_un_distrito_cuyo_nombre_cambia_entre_cortes():
    import pandas as pd

    def fila(corte, nombre, cod, ag, votos):
        return {
            "fecha_actualizacion": pd.Timestamp(corte),
            "cargo": "provincial",
            "ubigeo": "990101",
            "distrito": nombre,
            "codigo_agrupacion": cod,
            "agrupacion": ag,
            "votos": votos,
            "pct_validos": 50.0,
            "es_blanco": False,
            "es_nulo": False,
        }

    df = pd.DataFrame(
        [
            fila(T1, "(sin nombre 990101)", "1", "PARTIDO A", 100),
            fila(T1, "(sin nombre 990101)", "2", "PARTIDO B", 50),
            fila(T1, "(sin nombre 990101)", "3", "PARTIDO C", 20),
            fila(T2, "DIST UNO", "1", "PARTIDO A", 130),
            fila(T2, "DIST UNO", "2", "PARTIDO B", 60),
            fila(T2, "DIST UNO", "3", "PARTIDO C", pd.NA),
        ]
    )
    df["votos"] = df["votos"].astype("Int64")
    vacio = pd.DataFrame(columns=analytics.COLUMNAS_RUPTURA)
    ev = analytics.evolucion_por_distrito(df, "provincial", rupturas=vacio)
    assert len(ev) == 3, ev
    assert set(ev["distrito"]) == {"DIST UNO"}, "se usa el nombre del corte mas reciente"
    assert dict(zip(ev["agrupacion"], ev["dif_votos"])) == {"PARTIDO A": 30, "PARTIDO B": 10, "PARTIDO C": -20}


def test_analytics_no_arrastra_la_capa_de_red():
    import subprocess

    codigo = (
        "import sys, erm2026.analytics; "
        "assert 'erm2026.cliente_onpe' not in sys.modules, sorted(m for m in sys.modules if m.startswith('erm2026'))"
    )
    r = subprocess.run([sys.executable, "-c", codigo], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
