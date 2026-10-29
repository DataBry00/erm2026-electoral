"""Pruebas de erm2026.validadores. Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""

from __future__ import annotations

from ayudantes import T1, _totales, _votos
from erm2026 import poller
from erm2026 import validadores as v


def test_emitidos_fuera_por_poco_es_aviso_solo_si_los_validos_cuadran():
    t = _totales(1000, T1)  # validos 900
    r = v.verificar_participantes_ubicacion(_votos(600, 300, nulo=39), t)  # filas 999: -1, validos cuadran
    assert [(i.nivel, i.codigo) for i in r] == [("AVISO", "emitidos_dentro_de_tolerancia")], r
    assert "[ERROR]" not in str(r[0]) and not poller.lectura_partida(r)
    r = v.verificar_participantes_ubicacion(_votos(600, 300, nulo=38), t)  # -2: aun dentro de la tolerancia
    assert [i.nivel for i in r] == ["AVISO"]
    r = v.verificar_participantes_ubicacion(_votos(600, 300, nulo=37), t)  # -3: fuera de la tolerancia
    assert ("ERROR", "suma_emitidos") in [(i.nivel, i.codigo) for i in r]
    r = v.verificar_participantes_ubicacion(
        _votos(601, 300, nulo=38), t
    )  # filas 999 pero validos NO cuadran: nunca se tolera
    assert {("ERROR", "suma_emitidos"), ("ERROR", "suma_validos")} <= {(i.nivel, i.codigo) for i in r}
    assert v.verificar_participantes_ubicacion(_votos(600, 300), t) == []  # cuadra exacto: sin problemas


def test_check_totales_pct_tol_se_aplica_tal_cual():
    t = {
        "totalActas": 1000,
        "contabilizadas": 900,
        "enviadasJee": 50,
        "pendientesJee": 50,
        "actasContabilizadas": 90.5,
        "totalVotosEmitidos": 100,
        "totalVotosValidos": 90,
    }
    assert [i.codigo for i in v.verificar_totales(t, pct_tol=0.1)] == ["pct_actas"]  # dif 0.5 > 0.1
    t["actasContabilizadas"] = 90.05  # dif 0.05 <= 0.1
    assert v.verificar_totales(t, pct_tol=0.1) == []
    t["actasContabilizadas"] = 90.5
    assert [i.codigo for i in v.verificar_totales(t)] == ["pct_actas"]  # el valor por defecto tambien es 0.1


def test_issue_es_inmutable():
    i = v.Hallazgo("ERROR", "x", "m")
    try:
        i.nivel = "AVISO"
    except AttributeError:
        return
    raise AssertionError("Hallazgo deberia ser inmutable")
