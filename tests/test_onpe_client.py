"""Pruebas de erm2026.onpe_client y constantes. Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""

from __future__ import annotations

import sys

from erm2026 import onpe_client as oc
from erm2026 import validar


def test_rutas_consejero_y_distrital():
    assert oc.ROUTES["consejero"] == {
        "path": "/eleccion-consejero/participantes-ubicacion-geografica-nombre",
        "idEleccion": 2,
    }
    assert oc.ROUTES["distrital"] == {
        "path": "/eleccion-distrital/participantes-ubicacion-geografica-nombre",
        "idEleccion": 4,
    }
    assert validar.NIVEL["consejero"] == validar.NIVEL["distrital"] == "ubigeo_nivel_02"
    assert validar.grupo_de("consejero", "060601") == "060600" and validar.grupo_de("distrital", "140133") == "140100"
    assert validar.grupo_de("regional", "060601") == "060000" and validar.grupo_de("provincial", "060601") == "060600"


def test_cliente_retry_after_tiene_tope():
    pausas = []
    respuestas = iter([(429, {"retry-after": "3600"}, b""), (200, {}, b'{"success": true, "data": 1}')])
    c = oc.OnpeClient(transport=lambda *a: next(respuestas), min_interval=0, log=lambda m: None)
    original = oc.time.sleep
    oc.time.sleep = pausas.append
    try:
        assert c.data("/x") == 1
    finally:
        oc.time.sleep = original
    assert pausas and max(pausas) <= oc.ESPERA_MAXIMA, pausas


def test_transporte_por_defecto_pide_instalar_curl_cffi():
    guardado = sys.modules.get("curl_cffi")
    sys.modules["curl_cffi"] = None  # con None en sys.modules, `import curl_cffi` lanza ImportError
    try:
        oc.default_transport("GET", "https://example.invalid", {}, {})
    except oc.OnpeError as e:
        assert "curl_cffi" in str(e), e
    else:
        raise AssertionError("debio fallar sin curl_cffi")
    finally:
        if guardado is None:
            sys.modules.pop("curl_cffi", None)
        else:
            sys.modules["curl_cffi"] = guardado


def test_cargos_coinciden_con_las_rutas_del_cliente():
    from erm2026.constantes import CARGOS

    assert sorted(CARGOS) == sorted(oc.ROUTES), "un cargo nuevo se anade a CARGOS y a ROUTES"
