"""Pruebas de erm2026/participacion.py: unidades, verificacion, Lima, descarga y comando. Sin red."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
from pathlib import Path

from erm2026 import participacion as pa
from erm2026.cliente_onpe import DesafioDetectado, ErrorOnpe

# (electores, asistentes, ausentes) por provincia; los departamentos son la suma de las suyas.
PROVINCIAS = {
    "010000": {"010100": (1000, 760, 240), "010200": (500, 330, 170)},
    "140000": {"140100": (8000, 6000, 2000), "140200": (700, 500, 190)},
    "240000": {"240100": (900, 700, 200)},
}


def _fila(h, a, u):
    return {
        "totalElectoresHabiles": h,
        "totalAsistentes": a,
        "totalAusentes": u,
        "porcentajeAsistentes": round(100 * a / h, 3),
        "porcentajeAusentes": round(100 * u / h, 3),
    }


def _suma(tuplas):
    return tuple(sum(t[i] for t in tuplas) for i in range(3))


class _Cliente:
    """ONPE de juguete con la forma real de las respuestas (codigos numericos como 10100)."""

    def __init__(self, provincias=None, *, fallar_en=None, ajuste_departamento=None):
        self.provincias = provincias or PROVINCIAS
        self.llamadas = []
        self.fallar_en = fallar_en
        self.ajuste = ajuste_departamento or {}

    def _registrar(self, nombre):
        self.llamadas.append(nombre)
        if self.fallar_en == len(self.llamadas):
            raise DesafioDetectado("desafio de prueba")

    def ultima_actualizacion(self):
        self._registrar("ultima")
        return {"fecha": "2026-11-12T17:25:26.000Z"}

    def participacion_ubigeos_total(self, tipo_filtro="ambito_geografico", ambito=1, nivel1=None, nivel2=None):
        self._registrar(f"lista:{tipo_filtro}:{nivel1}")
        if tipo_filtro == "ambito_geografico":
            return [{"ubigeoNivel01": int(d), "ubigeoNivel02": None} for d in self.provincias]
        return [{"ubigeoNivel01": int(nivel1), "ubigeoNivel02": int(p)} for p in self.provincias[nivel1]]

    def participacion_totales(self, tipo_filtro="ambito_geografico", ambito=1, nivel1=None, nivel2=None, nivel3=None):
        self._registrar(f"totales:{tipo_filtro}:{nivel1}:{nivel2}")
        if tipo_filtro == "ambito_geografico":
            return _fila(*_suma([_suma(list(p.values())) for p in self.provincias.values()]))
        if tipo_filtro == "ubigeo_nivel_01":
            h, a, u = _suma(list(self.provincias[nivel1].values()))
            return _fila(h + self.ajuste.get(nivel1, 0), a, u)
        return _fila(*self.provincias[nivel1][nivel2])


def test_unidad_calcula_porcentajes_y_pendientes():
    u = pa.unidad(_fila(26314724, 19803835, 6501600))
    assert u["pct_asistentes"] == 75.258 and u["pct_ausentes"] == 24.707
    assert u["pendientes"] == 9289, "electores - asistentes - ausentes"


def test_unidad_rechaza_respuestas_incompletas_o_incoherentes():
    for fila in (None, {}, {"totalElectoresHabiles": 10}, _fila(10, 8, 5) | {"totalAsistentes": 8}):
        try:
            pa.unidad(fila, "la provincia 010100")
        except ErrorOnpe as exc:
            assert "010100" in str(exc) or "Participacion incoherente" in str(exc)
        else:
            raise AssertionError(f"debio rechazar {fila!r}")


def test_descarga_completa_trae_pais_departamentos_y_provincias():
    c = _Cliente()
    datos = pa.descargar(c, departamentos_esperados=3)
    assert set(datos["departamentos"]) == {"010000", "140000", "240000"}
    assert set(datos["provincias"]) == {"010100", "010200", "140100", "140200", "240100"}
    assert datos["provincias"]["010100"]["departamento"] == "010000"
    assert datos["nacional"]["electores"] == 1000 + 500 + 8000 + 700 + 900
    assert datos["verificacion"]["ok"] and datos["avisos"] == []
    assert datos["peticiones"] == len(c.llamadas) == 1 + 1 + 1 + 3 + 3 + 5, (
        "ultima, pais, lista, 3 deptos, 3 listas, 5 provincias"
    )
    assert datos["esquema"] == 1 and datos["alcance"] == "completo"
    assert datos["onpe_ultima_actualizacion"]["fecha"].startswith("2026-11-12")


def test_los_codigos_numericos_de_onpe_se_normalizan_a_seis_digitos():
    datos = pa.descargar(_Cliente(), departamentos_esperados=3)
    assert "010100" in datos["provincias"] and "10100" not in datos["provincias"]


def test_solo_departamentos_baja_unicamente_la_provincia_de_lima():
    c = _Cliente()
    datos = pa.descargar(c, solo_departamentos=True, departamentos_esperados=3)
    assert set(datos["provincias"]) == {"140100"} and datos["alcance"] == "solo_departamentos"
    assert datos["peticiones"] == 1 + 1 + 1 + 3 + 1
    assert datos["verificacion"]["ok"]
    assert set(pa.regiones(datos)) == {"010000", "140000", "140100", "240000"}


def test_regiones_separa_lima_region_de_lima_metropolitana():
    datos = pa.descargar(_Cliente(), departamentos_esperados=3)
    reg = pa.regiones(datos)
    assert set(reg) == {"010000", "140000", "140100", "240000"}
    assert reg["140100"]["electores"] == 8000 and "departamento" not in reg["140100"]
    assert reg["140000"]["electores"] == 700, "Lima (region) = departamento menos la provincia de Lima"
    assert reg["140000"]["pct_asistentes"] == round(100 * 500 / 700, 3), "porcentajes recalculados"
    assert reg["010000"]["electores"] == 1500


def test_la_verificacion_detecta_electores_que_no_cuadran():
    datos = pa.descargar(_Cliente(ajuste_departamento={"010000": 7}), departamentos_esperados=3)
    v = datos["verificacion"]
    assert not v["ok"] and v["departamentos_con_diferencia_en_provincias"] == ["010000"]
    assert v["electores_departamentos"] == v["electores_pais"] + 7


def test_un_aviso_si_los_asistentes_se_mueven_durante_la_descarga():
    datos = pa.descargar(_Cliente(), departamentos_esperados=3)
    datos["nacional"]["asistentes"] -= 100  # como si ONPE hubiera contabilizado actas despues de pedir el total
    v, avisos = pa.verificar(datos)
    assert v["diferencia_asistentes"] == 100 and v["ok"], "los asistentes solo avisan"
    assert avisos and "avanzo el conteo" in avisos[0]


def test_ignora_provincias_de_otro_departamento():
    class _Raro(_Cliente):
        def participacion_ubigeos_total(self, tipo_filtro="ambito_geografico", ambito=1, nivel1=None, nivel2=None):
            filas = super().participacion_ubigeos_total(tipo_filtro, ambito, nivel1, nivel2)
            if nivel1 == "010000":
                filas.append({"ubigeoNivel01": 10000, "ubigeoNivel02": 240100})
            return filas

    datos = pa.descargar(_Raro(), departamentos_esperados=3)
    assert datos["provincias"]["240100"]["departamento"] == "240000", "la provincia ajena no se asigna a Amazonas"


def test_un_porcentaje_distinto_al_de_onpe_deja_un_aviso():
    class _Distinto(_Cliente):
        def participacion_totales(self, *args, **kwargs):
            fila = super().participacion_totales(*args, **kwargs)
            return fila | {"porcentajeAsistentes": fila["porcentajeAsistentes"] + 1}

    datos = pa.descargar(_Distinto(), departamentos_esperados=3)
    assert any("difiere del" in a for a in datos["avisos"])


def _correr(argv, cliente):
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        codigo = pa.main(argv, cliente=cliente)
    return codigo, salida.getvalue()


def test_main_escribe_un_archivo_que_se_puede_leer_de_vuelta():
    d = Path(tempfile.mkdtemp())
    codigo, texto = _correr(["--data-dir", str(d)], _Cliente())
    assert codigo == 0 and "Verificacion: la suma" in texto and "peticiones" in texto
    ruta = pa.ultimo_archivo(d)
    assert ruta.parent == d / "participacion" and ruta.name.startswith("participacion_")
    assert pa.cargar(ruta)["nacional"]["electores"] == 11100
    assert not list(ruta.parent.glob("*.tmp"))


def test_main_con_verificacion_fallida_guarda_y_sale_con_1():
    d = Path(tempfile.mkdtemp())
    codigo, texto = _correr(["--data-dir", str(d)], _Cliente(ajuste_departamento={"010000": 7}))
    assert codigo == 1 and "VERIFICACION FALLIDA" in texto
    assert pa.cargar(pa.ultimo_archivo(d))["verificacion"]["ok"] is False


def test_una_falla_a_mitad_no_escribe_nada_y_sale_con_2():
    d = Path(tempfile.mkdtemp())
    codigo, texto = _correr(["--data-dir", str(d)], _Cliente(fallar_en=6))
    assert codigo == 2 and "No se pudo descargar" in texto
    assert pa.ultimo_archivo(d) is None and not (d / "participacion").exists()


def test_ultimo_archivo_elige_el_mas_reciente_y_cargar_rechaza_otros_esquemas():
    d = Path(tempfile.mkdtemp()) / "participacion"
    d.mkdir()
    for nombre in ("participacion_20261105T120000Z.json", "participacion_20261112T172526Z.json"):
        (d / nombre).write_text(json.dumps({"esquema": 1}), encoding="utf-8")
    assert pa.ultimo_archivo(d.parent).name == "participacion_20261112T172526Z.json"
    (d / "participacion_20261113T000000Z.json").write_text(json.dumps({"esquema": 2}), encoding="utf-8")
    try:
        pa.cargar(pa.ultimo_archivo(d.parent))
    except ErrorOnpe as exc:
        assert "esquema" in str(exc)
    else:
        raise AssertionError("debio rechazar un esquema desconocido")
    assert pa.ultimo_archivo(Path(tempfile.mkdtemp())) is None


def test_el_aviso_de_departamentos_esperados_no_impide_guardar():
    d = Path(tempfile.mkdtemp())
    codigo, texto = _correr(["--data-dir", str(d)], _Cliente())
    assert codigo == 0 and "AVISO: ONPE devolvio 3 departamentos (se esperaban 25)." in texto
