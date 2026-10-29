"""Pruebas de erm2026.ubigeos. Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""

from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path

from ayudantes import _Captura
from erm2026.ubigeos import normalizar6, tabla_nombres


def test_tabla_nombres_lee_solo_las_caches_de_distritos():
    d = Path(tempfile.mkdtemp())
    (d / "distritos_070900.json").write_text(
        json.dumps([{"ubigeo": "070916", "distrito": "KUMPIRUSHIATO"}, {"ubigeo": 70918, "distrito": "MANITEA"}]),
        encoding="utf-8",
    )
    (d / "distritos_120100.json").write_text("{roto", encoding="utf-8")  # cache ilegible: se salta con aviso
    (d / "v1.json").write_text(json.dumps([{"c_ubigeo": "999999", "c_nombre": "NO"}]), encoding="utf-8")  # no es cache
    cap = _Captura()
    logger = logging.getLogger("erm2026.ubigeos")
    logger.addHandler(cap)
    try:
        t = tabla_nombres(d)
    finally:
        logger.removeHandler(cap)
    assert t == {"070916": "KUMPIRUSHIATO", "070918": "MANITEA"}, t
    assert len(cap.mensajes) == 1 and "distritos_120100.json" in cap.mensajes[0], cap.mensajes
    # el mismo ubigeo con nombres distintos en dos caches queda fuera: no se adivina
    (d / "distritos_120100.json").unlink()
    (d / "distritos_999999.json").write_text(json.dumps([{"ubigeo": "070916", "distrito": "OTRO"}]), encoding="utf-8")
    assert tabla_nombres(d) == {"070918": "MANITEA"}


def test_norm6_rechaza_departamento_00():
    for malo in ("0", "00", "000000", 0):
        try:
            normalizar6(malo)
        except ValueError:
            continue
        raise AssertionError(f"normalizar6({malo!r}) debio fallar")
    assert normalizar6(40000) == "040000" and normalizar6("140113") == "140113"


def test_ubigeos_sin_ambiguos_descarta_los_que_tienen_nombres_distintos():
    from erm2026.ubigeos import sin_ambiguos

    tabla, dudosos = sin_ambiguos([("070916", "A"), ("070918", "B"), ("070918", "C"), ("070916", "A")])
    assert tabla == {"070916": "A"} and dudosos == {"070918"}, (tabla, dudosos)
