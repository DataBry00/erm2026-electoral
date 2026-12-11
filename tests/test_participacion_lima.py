"""Lima (region) cuando ONPE no devuelve la provincia de Lima (p. ej. la segunda eleccion regional)."""

from erm2026 import participacion as P


def test_lima_sin_provincia_se_toma_como_el_departamento_completo():
    lima = {"electores": 100, "asistentes": 80, "ausentes": 20}
    datos = {"departamentos": {P.LIMA_REGION: lima, "010000": {"electores": 5}}, "provincias": {}}
    salida = P.regiones(datos)
    assert salida[P.LIMA_REGION] == lima
    assert P.LIMA_PROVINCIA not in salida
    assert salida["010000"] == {"electores": 5}
