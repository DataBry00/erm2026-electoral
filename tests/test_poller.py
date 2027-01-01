"""Pruebas de erm2026.poller. Sin red: usan las respuestas reales de ONPE guardadas en tests/fixtures."""

from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path

from ayudantes import (
    ATE,
    D1,
    D2,
    D_CERCADO,
    D_CONSEJERO,
    D_DISTRITAL,
    FIXTURES,
    T1,
    T2,
    _ClienteDepto,
    _ClienteFalso,
    _distritos,
    _FallaSalvo,
    _Intermitente,
    _main,
    _totales,
    _votos,
    cliente,
)
from erm2026 import cliente_onpe as oc
from erm2026 import poller
from erm2026.snapshots import Estado


def test_poller_lectura_partida_reintenta_y_adopta_el_corte_nuevo():
    # ONPE publica un corte nuevo entre la peticion de totales (T1) y la de votos: filas > total emitido.
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1), _totales(1010, T2)], [_votos(610, 300), _votos(610, 300)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, d / "snapshots")
    assert r["guardados"] == 1 and r["cuarentena"] == 0 and r["con_problemas"] == 0, r
    assert c.n_v["990101"] == 2 and c.n_t["990101"] == 2, "1 lectura + 1 reintento (totales y votos)"
    snaps = list((d / "snapshots").glob("*.json"))
    assert len(snaps) == 1 and "20261017T170000Z" in snaps[0].name, "se guarda el corte NUEVO, no el viejo"
    assert not (d / "cuarentena").exists()
    assert estado.ultimo_corte("regional:990101") == T2 and not estado.es_pendiente("regional:990101")


def test_poller_lectura_partida_persistente_va_a_cuarentena_y_se_reintenta():
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1)], [_votos(610, 300)])  # siempre partida
    c.poner("990102", [_totales(1000, T1)], [_votos(600, 300)])  # normal
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r1 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")
    assert (r1["guardados"], r1["cuarentena"]) == (1, 1), r1
    assert c.n_v["990101"] == 3 and c.n_t["990101"] == 3, "1 lectura + 2 reintentos"
    assert [p.name.split("_")[1] for p in (d / "snapshots").glob("*.json")] == ["990102"], (
        "la partida NO entra a snapshots/"
    )
    cuar = list((d / "cuarentena").glob("*.json"))
    assert len(cuar) == 1 and "990101" in cuar[0].name
    assert any("[ERROR]" in x for x in json.loads(cuar[0].read_text(encoding="utf-8"))["problemas"])
    assert estado.ultimo_corte("regional:990101") is None, "no se da por vista"
    assert Estado(d / "estado.json").es_pendiente("regional:990101"), "el pendiente sobrevive en el checkpoint"
    assert estado.datos["ultima_transmision"] == c.TX
    # misma transmision: NO se omite el ciclo y solo se reintenta la pendiente (990102 no se vuelve a pedir)
    r2 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")
    assert not r2["omitido"] and (r2["guardados"], r2["cuarentena"]) == (0, 1), r2
    assert c.n_t["990102"] == 1, "las unidades ya guardadas no se tocan"
    # ONPE ya sirve una lectura coherente: se guarda, deja de ser pendiente y el ciclo vuelve a omitirse
    c.v["990101"], c.n_v["990101"] = [_votos(600, 300)], 0
    r3 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")
    assert (r3["guardados"], r3["cuarentena"]) == (1, 0), r3
    assert sorted(p.name.split("_")[1] for p in (d / "snapshots").glob("*.json")) == ["990101", "990102"]
    assert not estado.es_pendiente("regional:990101") and c.n_t["990102"] == 1
    assert poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")["omitido"]


def test_poller_aviso_no_provoca_reintentos():
    # % validos en 0 (distritos como 120612): sumas correctas, solo AVISO. Un reintento no lo arreglaria.
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1)], [_votos(600, 300, pct=False)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, d / "snapshots")
    assert (r["guardados"], r["con_problemas"], r["cuarentena"]) == (1, 1, 0), r
    assert c.n_v["990101"] == 1 and c.n_t["990101"] == 1, "sin reintentos"
    assert not (d / "cuarentena").exists() and not estado.datos["pendientes"]


def test_transmision_vista_por_alcance():
    c = _ClienteFalso()
    for ub in ("990101", "990102"):
        c.poner(ub, [_totales(1000, T1)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    a, b, ambos = (poller.alcance_de(["regional"], x) for x in ([D1], [D2], [D1, D2]))
    assert len({a, b, ambos}) == 3 and ambos == poller.alcance_de(["regional"], [D2, D1]), (
        "distinto por unidades; sin orden"
    )
    assert poller.alcance_de(["regional"], [D1]) != poller.alcance_de(["provincial"], [D1]), "el cargo tambien cuenta"
    snaps = d / "snapshots"
    r1 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps, alcance=a)
    assert r1["guardados"] == 1, r1
    # MISMA transmision, OTRO alcance: antes se omitia sola (marca global); ahora se ejecuta
    r2 = poller.ejecutar_ciclo(c, [D2], ["regional"], estado, snaps, alcance=b)
    assert not r2["omitido"] and r2["guardados"] == 1, r2
    assert poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps, alcance=a)["omitido"], "mismo alcance: se omite"
    r4 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, snaps, alcance=ambos)
    assert not r4["omitido"] and r4["sin_cambios"] == 2, (
        "el alcance completo no se da por visto por haber corrido partes"
    )
    assert estado.datos["ultima_transmision"] is None, "la marca global (sin alcance) no se toca"
    assert Estado(d / "estado.json").transmision(a) == c.TX and Estado(d / "estado.json").transmision(ambos) == c.TX
    # una pendiente de OTRO alcance no impide omitir este
    c.poner("990101", [_totales(1000, T1)], [_votos(610, 300)])  # D1 partida para siempre
    estado.datos["unidades"].pop("regional:990101")
    c.tx = "2026-10-17T17:10:00.000Z"
    assert poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps, alcance=a)["cuarentena"] == 1
    assert poller.ejecutar_ciclo(c, [D2], ["regional"], estado, snaps, alcance=b)["guardados"] == 0
    assert poller.ejecutar_ciclo(c, [D2], ["regional"], estado, snaps, alcance=b)["omitido"], (
        "pendiente ajena: se omite"
    )


def test_main_departamento_de_punta_a_punta():
    c = _ClienteDepto()
    for ub in ("070101", "070102", "070201"):
        c.poner(ub, [_totales(1000, T1)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    base = ["--una-vez", "--data-dir", str(d)]
    assert _main(["--departamento", "cusco", "--cargos", "regional"] + base, c) == 0
    nombres = sorted(p.name.split("_")[1] for p in (d / "snapshots").glob("*.json"))
    assert nombres == ["070101", "070102", "070201"], "las dos provincias en un solo ciclo"
    assert len(json.loads((d / "estado.json").read_text(encoding="utf-8"))["transmisiones"]) == 1
    # misma transmision y mismo alcance: se omite (no se vuelve a pedir nada)
    antes = dict(c.n_t)
    assert _main(["--departamento", "Cusco", "--cargos", "regional"] + base, c) == 0 and c.n_t == antes
    # otro alcance (se suma el cargo provincial): NO se omite aunque la transmision sea la misma
    assert _main(["--departamento", "070000", "--cargos", "regional", "provincial"] + base, c) == 0
    assert len(list((d / "snapshots").glob("provincial_*.json"))) == 3
    # argumentos incompatibles y departamento invalido: error claro, sin tocar la red
    for malos in (
        ["--departamento", "cusco", "--provincia", "070100"],
        ["--departamento", "cusco", "--distritos", "UNO"],
    ):
        try:
            _main(malos + base, c)
            assert False, "debia rechazarse"
        except SystemExit as e:
            assert e.code == 2
    assert _main(["--departamento", "Atlantis"] + base, c) == 2


def test_ciclo_checkpoint_y_validacion():
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    c = cliente()
    r1 = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots")
    assert r1["guardados"] == 1 and r1["con_problemas"] == 0, r1
    snaps = list((d / "snapshots").glob("*.json"))
    assert len(snaps) == 1 and "20261012T210031Z" in snaps[0].name
    meta = json.loads(snaps[0].read_text(encoding="utf-8"))["meta"]
    assert meta["ubigeo"] == "140103" and meta["cargo"] == "provincial" and meta["id_eleccion"] == 3
    r2 = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots")
    assert r2["omitido"], "misma transmision: no debe volver a descargar"
    estado.datos["ultima_transmision"] = None
    r3 = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots")
    assert r3["guardados"] == 0 and r3["sin_cambios"] == 1, r3
    r4 = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots", forzar=True)
    assert r4["guardados"] == 1


def test_lider_ignora_especiales_y_orden():
    filas = FIXTURES["participantes_provincia"]["body"]["data"]  # viene sin ordenar por votos
    assert filas[0]["totalVotosValidos"] != max(r["totalVotosValidos"] for r in filas)
    assert poller.lider(filas)["totalVotosValidos"] == max(r["totalVotosValidos"] for r in filas)
    con_blancos = [
        dict(codigoAgrupacionPolitica="80", nombreAgrupacionPolitica="VOTOS EN BLANCO", totalVotosValidos=10**9)
    ] + filas
    assert poller.lider(con_blancos)["nombreAgrupacionPolitica"] != "VOTOS EN BLANCO"


def test_desafio_detiene_el_ciclo():
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    c = cliente(extra_status=("/resumen-general/totales", 202, {"x-amzn-waf-action": "challenge"}))
    r = poller.ejecutar_ciclo(c, [ATE], ["provincial"], estado, d / "snapshots")
    assert r["guardados"] == 0 and estado.datos["ultima_transmision"] is None


def test_poller_consejero_y_distrital_con_respuestas_reales():
    d = Path(tempfile.mkdtemp())
    c = cliente()
    esperado = {
        "consejero": (D_CONSEJERO, 2, "MOVIMIENTO POLITICO REGIONAL CAJAMARCA RENACE", 6350, 25624),
        "distrital": (D_DISTRITAL, 4, "PARTIDO DEMOCRÁTICO SOMOS PERÚ", 25300, 89307),
    }
    for cargo, (dist, id_eleccion, lider_esperado, votos_lider, validos) in esperado.items():
        est = Estado(d / f"estado_{cargo}.json")
        r = poller.ejecutar_ciclo(c, [dist], [cargo], est, d / "snapshots")
        assert r == {
            "guardados": 1,
            "sin_cambios": 0,
            "iguales": 0,
            "vacios": 0,
            "con_problemas": 0,
            "cuarentena": 0,
            "omitido": False,
            "bloqueado": False,
        }, (cargo, r)
        ruta = next((d / "snapshots").glob(f"{cargo}_{dist['ubigeo']}_*.json"))
        snap = json.loads(ruta.read_text(encoding="utf-8"))
        assert snap["meta"]["cargo"] == cargo and snap["meta"]["id_eleccion"] == id_eleccion
        assert snap["problemas"] == [], "las sumas del distrito cuadran con sus totales"
        top = poller.lider(snap["participantes"])
        assert (top["nombreAgrupacionPolitica"], top["totalVotosValidos"]) == (lider_esperado, votos_lider)
        assert snap["totales"]["totalVotosValidos"] == validos
        assert {str(f["codigoAgrupacionPolitica"]) for f in snap["participantes"]} >= {"80", "81"}


def test_poller_distrital_sin_datos_es_vacio():
    """Un distrito sin eleccion distrital (el cercado) responde 204: cuenta como vacio, no como error.
    El 204 se simula (no hay fixture): el de 140101 a nivel distrito aun no esta capturado."""
    d = Path(tempfile.mkdtemp())
    est = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(cliente(), [D_CERCADO, D_DISTRITAL], ["distrital"], est, d / "snapshots")
    assert (r["guardados"], r["vacios"], r["con_problemas"], r["cuarentena"]) == (1, 1, 0, 0), r
    assert [p.name.split("_")[1] for p in (d / "snapshots").glob("*.json")] == ["140133"]


def test_main_acepta_los_cargos_de_la_fase_4():
    c = _ClienteDepto()
    for ub in ("070101", "070102", "070201"):
        c.poner(ub, [_totales(1000, T1)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    base = ["--una-vez", "--data-dir", str(d)]
    assert _main(["--departamento", "cusco", "--cargos", "consejero", "distrital"] + base, c) == 0
    nombres = sorted(p.name.rsplit("_", 1)[0] for p in (d / "snapshots").glob("*.json"))
    assert nombres == [f"{cargo}_{ub}" for cargo in ("consejero", "distrital") for ub in ("070101", "070102", "070201")]


def test_poller_emitidos_fuera_por_poco_se_guarda_con_aviso_y_sin_reintentos():
    # MIRAFLORES (140115) distrital: 1 voto de diferencia estable; no es lectura partida
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1)], [_votos(600, 300, nulo=39)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, d / "snapshots")
    assert (r["guardados"], r["con_problemas"], r["cuarentena"]) == (1, 1, 0), r
    assert c.n_v["990101"] == 1 and c.n_t["990101"] == 1, "sin reintentos"
    assert not (d / "cuarentena").exists() and not estado.datos["pendientes"]
    snap = json.loads(next((d / "snapshots").glob("*.json")).read_text(encoding="utf-8"))
    assert [x.split(":")[0] for x in snap["problemas"]] == ["[AVISO] emitidos_dentro_de_tolerancia"]


# --- distritos sin votos contabilizados (20-oct-2026): se muestran tal cual, sin nombrar lider -------------------
def test_lider_sin_votos_es_none():
    ceros = [
        {"codigoAgrupacionPolitica": "10", "nombreAgrupacionPolitica": "AAA", "totalVotosValidos": 0},
        {"codigoAgrupacionPolitica": "11", "nombreAgrupacionPolitica": "BBB", "totalVotosValidos": 0},
        {"codigoAgrupacionPolitica": "80", "nombreAgrupacionPolitica": "VOTOS EN BLANCO", "totalVotosValidos": 0},
    ]
    assert poller.lider(ceros) is None, "con 0 votos no hay lider"
    assert poller.lider([]) is None
    ceros[1]["totalVotosValidos"] = 1
    assert poller.lider(ceros)["nombreAgrupacionPolitica"] == "BBB"


def test_poller_distrito_sin_votos_se_muestra_tal_cual_sin_lider():
    t = _totales(0, T1, validos=0)
    t.update(contabilizadas=0, pendientesJee=10, actasContabilizadas=0.0)  # como URPAY: 0% de actas
    c = _ClienteFalso()
    c.poner("990101", [t], [_votos(0, 0, blanco=0, nulo=0, pct=False)])
    mensajes = []

    class _Cap(logging.Handler):
        def emit(self, record):
            mensajes.append(record.getMessage())

    cap, lg = _Cap(), logging.getLogger("erm2026.poller")
    nivel_previo = lg.level
    lg.addHandler(cap)
    lg.setLevel(logging.INFO)  # sin basicConfig el nivel efectivo es WARNING y no llegarian los INFO
    try:
        d = Path(tempfile.mkdtemp())
        r = poller.ejecutar_ciclo(c, [D1], ["regional"], Estado(d / "estado.json"), d / "snapshots")
    finally:
        lg.removeHandler(cap)
        lg.setLevel(nivel_previo)
    assert (r["guardados"], r["cuarentena"]) == (1, 0), r
    linea = next(m for m in mensajes if m.startswith("regional DIST UNO:"))
    assert "sin votos contabilizados (0 votos, actas 0.0%)" in linea and "AAA" not in linea, linea


def test_poller_contenido_igual_no_guarda_otro_snapshot_aunque_cambie_el_corte():
    T3 = "2026-10-17T17:10:00.000Z"
    c = _ClienteFalso()
    c.poner(
        "990101",
        [_totales(1000, T1), _totales(1000, T2), _totales(1000, T3)],
        [_votos(600, 300), _votos(600, 300), _votos(610, 290)],
    )  # 3er corte: mismos totales, votos movidos
    d = Path(tempfile.mkdtemp())
    snaps = d / "snapshots"
    estado = Estado(d / "estado.json")
    c.tx = "2026-10-17T17:00:00.000Z"
    r1 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert (r1["guardados"], r1["iguales"]) == (1, 0), r1
    c.tx = "2026-10-17T17:05:00.000Z"  # corte nuevo, mismos datos
    r2 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert (r2["guardados"], r2["iguales"], r2["omitido"]) == (0, 1, False), r2
    assert len(list(snaps.glob("*.json"))) == 1, "no se guarda un archivo por cada corte"
    assert estado.ultimo_corte("regional:990101") == T2, "pero el ultimo corte visto se actualiza"
    c.tx = "2026-10-17T17:10:00.000Z"  # votos movidos entre agrupaciones
    r3 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert (r3["guardados"], r3["iguales"]) == (1, 0), r3
    assert len(list(snaps.glob("*.json"))) == 2
    # la huella sobrevive en el checkpoint: otra instancia de Estado ve el mismo contenido como ya guardado
    assert Estado(d / "estado.json").huella("regional:990101") == estado.huella("regional:990101")
    # --forzar guarda siempre (aqui sobrescribe el archivo del mismo corte)
    r4 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps, forzar=True)
    assert (r4["guardados"], r4["iguales"]) == (1, 0), r4
    assert len(list(snaps.glob("*.json"))) == 2


def test_poller_errores_de_onpe_no_matan_el_ciclo():
    d = Path(tempfile.mkdtemp())
    for exc in (oc.RespuestaNoJson("html de la SPA"), oc.ErrorApi("HTTP 503"), oc.DesafioDetectado("waf")):

        class Roto(_ClienteFalso):
            def ultima_actualizacion(self):
                raise exc

        estado = Estado(d / "estado.json")
        r = poller.ejecutar_ciclo(Roto(), [D1], ["regional"], estado, d / "snapshots")
        assert r["guardados"] == 0 and r["omitido"] is False, (exc, r)
        assert estado.transmision(None) is None, "un ciclo fallido no marca la transmision como vista"


def test_poller_unidad_con_respuesta_no_json_no_detiene_a_las_demas():
    class Roto(_ClienteFalso):
        def totales(self, id_eleccion, tipo_filtro, ambito=1, nivel1=None, nivel2=None, nivel3=None):
            if nivel3 == "990101":
                raise oc.RespuestaNoJson("html")
            return super().totales(id_eleccion, tipo_filtro, ambito, nivel1, nivel2, nivel3)

    c = Roto()
    c.poner("990101", [_totales(1000, T2)], [_votos(600, 300)])
    c.poner("990102", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, d / "snapshots")
    assert r["guardados"] == 1, r
    assert estado.ultimo_corte("regional:990101") is None
    assert estado.ultimo_corte("regional:990102") == T2


def test_poller_falla_el_chequeo_del_proceso_pero_sigue_descargando():
    class Roto(_ClienteFalso):
        def proceso_activo(self):
            raise oc.RespuestaNoJson("html")

    c = Roto()
    c.poner("990101", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    r = poller.ejecutar_ciclo(c, [D1], ["regional"], Estado(d / "estado.json"), d / "snapshots")
    assert r["guardados"] == 1, r


def test_poller_unidad_fallida_queda_pendiente_y_se_reintenta_sin_transmision_nueva():
    c = _Intermitente()
    c.poner("990101", [_totales(1000, T2)], [_votos(600, 300)])
    c.poner("990102", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    snaps, estado = d / "snapshots", Estado(d / "estado.json")
    r1 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, snaps)
    assert r1["guardados"] == 1, r1
    assert estado.es_pendiente("regional:990101") and not estado.es_pendiente("regional:990102")
    c.fallar = False  # misma transmision: solo se reintenta la pendiente
    r2 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, snaps)
    assert (r2["guardados"], r2["omitido"]) == (1, False), r2
    assert not estado.es_pendiente("regional:990101")
    r3 = poller.ejecutar_ciclo(c, [D1, D2], ["regional"], estado, snaps)
    assert r3["omitido"] is True, r3


def test_poller_pendiente_se_limpia_si_el_corte_ya_estaba_guardado():
    c = _Intermitente()
    c.poner("990101", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    snaps, estado = d / "snapshots", Estado(d / "estado.json")
    c.fallar = False
    assert poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)["guardados"] == 1
    c.tx, c.fallar = "2026-10-17T17:05:00.000Z", True  # transmision nueva, pero la unidad falla
    poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert estado.es_pendiente("regional:990101")
    c.fallar = False  # el reintento encuentra el mismo corte ya guardado
    r3 = poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)
    assert (r3["sin_cambios"], r3["omitido"]) == (1, False), r3
    assert not estado.es_pendiente("regional:990101"), "no debe quedar pendiente para siempre"
    assert poller.ejecutar_ciclo(c, [D1], ["regional"], estado, snaps)["omitido"] is True


def test_poller_ciclo_marca_bloqueado_solo_ante_desafio():
    d = Path(tempfile.mkdtemp())
    for exc, esperado in ((oc.DesafioDetectado("waf"), True), (oc.RespuestaNoJson("html"), False)):

        class Roto(_ClienteFalso):
            def ultima_actualizacion(self):
                raise exc

        r = poller.ejecutar_ciclo(Roto(), [D1], ["regional"], Estado(d / "estado.json"), d / "snapshots")
        assert r["bloqueado"] is esperado, (exc, r)


def test_poller_main_termina_con_codigo_2_ante_desafio_anti_bots():
    class Bloqueado(_ClienteFalso):
        def ultima_actualizacion(self):
            raise oc.DesafioDetectado("waf")

    def no_dormir(segundos):
        raise AssertionError("el poller no debia esperar al siguiente ciclo tras un desafio anti-bots")

    d = tempfile.mkdtemp()
    guardados = (poller.ClienteOnpe, poller.cargar_distritos, poller.time.sleep)
    poller.ClienteOnpe = lambda log=None: Bloqueado()
    poller.cargar_distritos = lambda cliente, provincia, cache_dir, refrescar=False: [D1]
    poller.time.sleep = no_dormir
    raiz = logging.getLogger()
    antes = list(raiz.handlers)
    try:
        assert poller.main(["--data-dir", d, "--cargos", "regional"]) == 2  # modo continuo
        assert poller.main(["--data-dir", d, "--cargos", "regional", "--una-vez"]) == 2
    finally:
        poller.ClienteOnpe, poller.cargar_distritos, poller.time.sleep = guardados
        for h in list(raiz.handlers):  # main() anade un FileHandler al logger raiz
            if h not in antes:
                raiz.removeHandler(h)
                h.close()


def test_poller_se_detiene_tras_cinco_fallos_seguidos():
    c = _FallaSalvo()
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, _distritos(6), ["regional"], estado, d / "snapshots")
    assert c.llamadas == 5, "tras 5 fallos seguidos no se pide la sexta unidad"
    assert r["guardados"] == 0
    assert estado.transmision(None) is None, "un ciclo detenido no marca la transmision como vista"


def test_poller_un_guardado_reinicia_la_cuenta_de_fallos():
    c = _FallaSalvo(bien={"990105"})
    c.poner("990105", [_totales(1000, T2)], [_votos(600, 300)])
    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    r = poller.ejecutar_ciclo(c, _distritos(9), ["regional"], estado, d / "snapshots")
    assert c.llamadas == 9, "4 fallos, un guardado y otros 4: nunca llega a 5 seguidos"
    assert r["guardados"] == 1, r
    assert estado.transmision(None) == c.tx, "el ciclo termino completo"


def test_procesar_unidad_devuelve_que_paso():
    class Sin204(_ClienteFalso):
        def totales(self, *args, **kwargs):
            return None

    d = Path(tempfile.mkdtemp())
    estado = Estado(d / "estado.json")
    destino = dict(directorio=d / "snapshots", cuarentena=d / "cuarentena", forzar=False)
    assert poller._procesar_unidad(Sin204(), "regional", D1, "regional:990101", estado, **destino) == "vacio"
    c = _ClienteFalso()
    c.poner("990101", [_totales(1000, T1), _totales(1000, T2), _totales(1000, T2)], [_votos(600, 300)])
    clave = "regional:990101"
    assert poller._procesar_unidad(c, "regional", D1, clave, estado, **destino) == "guardado"
    assert poller._procesar_unidad(c, "regional", D1, clave, estado, **destino) == "igual"  # corte nuevo, mismos datos
    assert poller._procesar_unidad(c, "regional", D1, clave, estado, **destino) == "sin_cambios"  # mismo corte ya visto


def test_poller_un_204_reinicia_la_cuenta_de_fallos():
    class Con204(_FallaSalvo):
        def totales(self, *args, **kwargs):
            if kwargs.get("nivel3") == "990105":
                self.llamadas += 1
                return None
            return super().totales(*args, **kwargs)

    c = Con204()
    d = Path(tempfile.mkdtemp())
    r = poller.ejecutar_ciclo(c, _distritos(9), ["regional"], Estado(d / "estado.json"), d / "snapshots")
    assert c.llamadas == 9, "4 fallos, un 204 y otros 4: nunca llega a 5 seguidos"
    assert r["vacios"] == 1, r
