"""Pruebas de erm2026.snapshots (Estado, huellas, lectura de snapshots). Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""

from __future__ import annotations

import tempfile
from pathlib import Path

from ayudantes import T1, T2, _totales, _votos
from erm2026.snapshots import Estado, fecha_compacta


# --- deduplicacion por contenido (21-oct-2026) ---------------------------------------------------------------
def test_huella_contenido_ignora_fecha_y_nombres_pero_ve_los_votos():
    from erm2026.snapshots import huella_contenido

    t1, t2 = _totales(1000, T1), _totales(1000, T2)
    assert huella_contenido(t1, _votos(600, 300)) == huella_contenido(t2, _votos(600, 300)), (
        "otra fecha, mismo contenido"
    )
    otras = _votos(600, 300)
    otras[0]["nombreAgrupacionPolitica"] = "OTRO NOMBRE"
    assert huella_contenido(t1, _votos(600, 300)) == huella_contenido(t1, otras), "el nombre no cuenta"
    assert huella_contenido(t1, _votos(600, 300)) == huella_contenido(t1, list(reversed(_votos(600, 300)))), (
        "el orden no cuenta"
    )
    # mismos totales pero votos movidos entre agrupaciones (como en un recuento): contenido distinto
    assert huella_contenido(t1, _votos(600, 300)) != huella_contenido(t1, _votos(610, 290))
    assert huella_contenido(t1, _votos(600, 300)) != huella_contenido(_totales(1001, T1), _votos(600, 300))


def test_fecha_compacta_valida_la_entrada():
    assert fecha_compacta("2026-10-12T21:00:31.822Z") == "20261012T210031Z"
    for mala in ("", "2026-10-12", None):
        try:
            fecha_compacta(mala)
        except ValueError:
            continue
        raise AssertionError(f"fecha_compacta({mala!r}) debio fallar")


def test_estado_encapsula_pendientes_proceso_y_menu():
    d = Path(tempfile.mkdtemp())
    e = Estado(d / "estado.json")
    assert e.proceso_visto() is None and e.menu_visto() == []
    e.marcar_proceso(7)
    e.marcar_menu([(1, "REGIONAL"), (3, "PROVINCIAL")])
    e.marcar_pendiente("regional:140103")
    e.marcar_pendiente("distrital:140103")
    e.guardar()
    otro = Estado(d / "estado.json")
    assert otro.proceso_visto() == 7
    assert otro.menu_visto() == [(1, "REGIONAL"), (3, "PROVINCIAL")], "vuelve como tuplas aunque JSON guarde listas"
    assert otro.pendientes_de({"regional:140103", "regional:999999"}) == ["regional:140103"]


def test_leer_snapshots_en_orden_y_filtrado_por_cargo():
    from erm2026.snapshots import guardar_snapshot, leer_snapshots

    d = Path(tempfile.mkdtemp())
    for cargo, ub, fecha in (("regional", "990102", T2), ("provincial", "990101", T1), ("regional", "990101", T1)):
        guardar_snapshot(d, {"cargo": cargo, "ubigeo": ub}, {"fechaActualizacion": fecha}, [], [])
    nombres = [ruta.name for ruta, _ in leer_snapshots(d)]
    assert len(nombres) == 3 and nombres == sorted(nombres), nombres
    regionales = [s["meta"]["ubigeo"] for _, s in leer_snapshots(d, "regional")]
    assert regionales == ["990101", "990102"], regionales
