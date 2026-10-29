"""Poller ERM2026: descarga resultados por distrito solo cuando ONPE publica una transmision nueva.

Uso (desde la carpeta del proyecto):
    python -m erm2026.poller --una-vez                     # un ciclo y termina
    python -m erm2026.poller                               # cada 300 s hasta Ctrl+C
    python -m erm2026.poller --distritos Ate Lince --cargos provincial
    python -m erm2026.poller --provincia 140100 --forzar   # ignora el checkpoint
    python -m erm2026.poller --departamento cusco          # todas sus provincias en un solo ciclo
    python -m erm2026.poller --departamento cajamarca --cargos consejero distrital   # cargos de la Fase 4 (opcionales)

Que hace en cada ciclo:
  1. Consulta la fecha de ultima transmision (1 peticion). Si no cambio, termina el ciclo. La transmision
     vista se recuerda por ALCANCE (el conjunto exacto de cargos x distritos de la corrida): correr una
     provincia, un cargo o unos distritos no hace que se omitan las demas corridas.
  2. Revisa si cambio el proceso activo o el menu de elecciones (p. ej. una segunda eleccion regional).
  3. Por cada cargo x distrito pide los totales; si su fechaActualizacion es nueva, pide los votos,
     valida las sumas y guarda un snapshot con metadatos. Si no hay corte nuevo, no vuelve a pedir ni a guardar.
  3b. Si las sumas no cuadran (ERROR suma_emitidos / suma_validos) es probable una lectura partida: ONPE publico
     un corte nuevo entre la peticion de totales y la de votos. Se vuelven a pedir totales y votos hasta
     MAX_REINTENTOS_PARTIDA veces (y se adopta el corte nuevo). Los AVISO nunca provocan reintentos.
     Si sigue partida, va a data/cuarentena/ (no a snapshots/, que es lo que lee analytics), no se da por vista y
     queda como pendiente: aunque la transmision no cambie, el siguiente ciclo la vuelve a pedir.
  3c. Deduplicacion por contenido: ONPE avanza la fecha del corte cada ~5 minutos aunque los datos de un distrito no
     cambien. Si la lectura tiene el mismo contenido (totales y votos por agrupacion) que la ultima guardada de esa
     unidad, NO se guarda otro snapshot: solo se actualiza el ultimo corte visto y se cuenta como `iguales`.
     `--forzar` guarda siempre.
  4. Guarda el checkpoint despues de cada unidad para poder reanudar.
Si una unidad falla por un error de red o de API (no por el desafio), queda pendiente y se vuelve a pedir en el
siguiente ciclo aunque no haya transmision nueva.
Un desafio anti-bots (DesafioDetectado) detiene el ciclo y el proceso termina con codigo 2: no se reintenta ni se evade.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import time
from pathlib import Path

from . import validadores as v
from .cliente_onpe import RUTAS, ClienteOnpe, DesafioDetectado, ErrorOnpe
from .constantes import CARGOS, MAX_FALLOS_SEGUIDOS
from .geo import cargar_distritos, cargar_distritos_departamento, filtrar_por_nombre
from .snapshots import Estado, guardar_snapshot, huella_contenido

log = logging.getLogger("erm2026.poller")
MAX_REINTENTOS_PARTIDA = 2
CODIGOS_LECTURA_PARTIDA = {"suma_emitidos", "suma_validos"}


def lider(filas: list) -> dict | None:
    """Agrupacion con mas votos, ignorando blancos y nulos. No se asume ningun orden en la respuesta.

    Devuelve None si no hay agrupaciones o si ninguna tiene votos: sin conteo no hay lider (distritos con 0 votos,
    como URPAY y LUCMA); asi no se nombra como lider a la primera agrupacion de la lista."""
    normales, _ = v.separar_especiales(filas)
    top = max(normales, key=lambda r: r["totalVotosValidos"]) if normales else None
    return top if top is not None and top["totalVotosValidos"] > 0 else None


def revisar_proceso(cliente: ClienteOnpe, estado: Estado) -> None:
    """Avisa si cambio el proceso activo o aparecieron elecciones nuevas en el menu."""
    proceso = cliente.proceso_activo()
    if not proceso:
        log.warning("No se pudo leer el proceso activo")
        return
    if estado.proceso_visto() not in (None, proceso["id"]):
        log.warning(
            "El proceso activo cambio: %s -> %s (%s). Revisa rutas e idEleccion.",
            estado.proceso_visto(),
            proceso["id"],
            proceso["acronimo"],
        )
    estado.marcar_proceso(proceso["id"])
    menu = cliente.menu_elecciones(proceso["id"]) or []
    actual = sorted({(m["idEleccion"], m["nombre"]) for m in menu if m.get("idEleccion")})
    previo = estado.menu_visto()
    if previo and actual != previo:
        nuevas = sorted(set(actual) - set(previo))
        log.warning("El menu de elecciones cambio. Nuevas: %s. Captura su HAR y anade la ruta a RUTAS.", nuevas)
    estado.marcar_menu(actual)


def alcance_de(cargos: list, distritos: list) -> str:
    """Identifica el conjunto exacto de unidades (cargo x distrito) de una corrida, sin importar el orden.

    Sirve para recordar la transmision vista POR ALCANCE: dos corridas con las mismas unidades comparten marca;
    corridas con unidades distintas (otra provincia, otro cargo, un subconjunto de distritos) no."""
    unidades = sorted(f"{c}:{d['ubigeo']}" for c in cargos for d in distritos)
    return f"{len(unidades)}u-" + hashlib.sha1(",".join(unidades).encode("utf-8")).hexdigest()[:12]


def lectura_partida(problemas: list) -> bool:
    """True si las sumas no cuadran de la forma que delata una lectura partida. Los AVISO nunca cuentan."""
    return any(p.nivel == "ERROR" and p.codigo in CODIGOS_LECTURA_PARTIDA for p in problemas)


def leer_unidad(
    cliente: ClienteOnpe, cargo: str, id_eleccion: int, d: dict, t: dict, reintentos: int = MAX_REINTENTOS_PARTIDA
) -> tuple:
    """Pide los votos de una unidad y los valida contra `t`. Devuelve (t, filas, problemas).

    Si las sumas no cuadran, vuelve a pedir totales y votos (hasta `reintentos` veces) y adopta el corte nuevo
    si cambio. Si tras los reintentos sigue sin cuadrar, devuelve los problemas para que el ciclo decida."""
    intento = 0
    while True:
        filas = cliente.participantes_ubicacion(
            cargo, "ubigeo_nivel_03", nivel1=d["n1"], nivel2=d["n2"], nivel3=d["ubigeo"]
        )
        if not filas:
            return t, filas, []
        problemas = v.verificar_totales(t) + v.verificar_participantes_ubicacion(filas, t)
        if not lectura_partida(problemas) or intento >= reintentos:
            return t, filas, problemas
        intento += 1
        log.info(
            "%s %s: las sumas no cuadran (posible lectura partida); reintento %d/%d",
            cargo,
            d["distrito"],
            intento,
            reintentos,
        )
        nuevo = cliente.totales(id_eleccion, "ubigeo_nivel_03", nivel1=d["n1"], nivel2=d["n2"], nivel3=d["ubigeo"])
        if nuevo is None:
            return t, filas, problemas
        t = nuevo


def _clave(cargo: str, d: dict) -> str:
    """Clave de una unidad de trabajo (cargo x distrito) en el checkpoint."""
    return f"{cargo}:{d['ubigeo']}"


# Que contador del resumen suma cada resultado de `_procesar_unidad`.
CONTADOR_DE = {
    "vacio": "vacios",
    "sin_cambios": "sin_cambios",
    "cuarentena": "cuarentena",
    "igual": "iguales",
    "guardado": "guardados",
    "guardado_con_problemas": "guardados",
}
# Resultados que reinician la cuenta de fallos seguidos.
REINICIAN_FALLOS = frozenset({"cuarentena", "igual", "guardado", "guardado_con_problemas"})


def _procesar_unidad(
    cliente: ClienteOnpe,
    cargo: str,
    d: dict,
    clave: str,
    estado: Estado,
    directorio: Path,
    cuarentena: Path,
    forzar: bool,
) -> str:
    """Pide, valida y guarda una unidad (cargo x distrito). Devuelve que paso, para que el ciclo lo cuente:
    'vacio', 'sin_cambios', 'cuarentena', 'igual', 'guardado' o 'guardado_con_problemas'.

    Los errores de ONPE (ErrorOnpe) no se capturan aqui: los maneja `ejecutar_ciclo`."""
    id_eleccion = RUTAS[cargo]["idEleccion"]
    t = cliente.totales(id_eleccion, "ubigeo_nivel_03", nivel1=d["n1"], nivel2=d["n2"], nivel3=d["ubigeo"])
    if t is None:
        log.info("%s %s: sin datos (204)", cargo, d["distrito"])
        estado.quitar_pendiente(clave)
        return "vacio"
    if estado.ultimo_corte(clave) == t["fechaActualizacion"] and not forzar:
        estado.quitar_pendiente(clave)
        return "sin_cambios"
    t, filas, problemas = leer_unidad(cliente, cargo, id_eleccion, d, t)
    if not filas:
        log.info("%s %s: totales sin votos publicados", cargo, d["distrito"])
        estado.quitar_pendiente(clave)
        return "vacio"
    meta = {
        "cargo": cargo,
        "id_eleccion": id_eleccion,
        "ubigeo": d["ubigeo"],
        "distrito": d["distrito"],
        "provincia": d["provincia"],
        "departamento": d["departamento"],
        "tipo_filtro": "ubigeo_nivel_03",
        "fecha_actualizacion": t["fechaActualizacion"],
    }
    if lectura_partida(problemas):
        ruta = guardar_snapshot(cuarentena, meta, t, filas, problemas)
        estado.marcar_pendiente(clave)
        estado.guardar()
        log.warning(
            "%s %s: lectura partida tras %d reintentos; en cuarentena (%s), se vuelve a pedir en el siguiente ciclo",
            cargo,
            d["distrito"],
            MAX_REINTENTOS_PARTIDA,
            ruta.name,
        )
        for p in problemas:
            log.warning("   %s %s -> %s", cargo, d["distrito"], p)
        return "cuarentena"
    huella = huella_contenido(t, filas)
    if not forzar and estado.huella(clave) == huella:
        # mismo contenido que lo ya guardado: el corte avanzo pero los datos no cambiaron
        estado.marcar(clave, t["fechaActualizacion"])
        estado.quitar_pendiente(clave)
        estado.guardar()
        return "igual"
    ruta = guardar_snapshot(directorio, meta, t, filas, problemas)
    estado.marcar(clave, t["fechaActualizacion"])
    estado.marcar_huella(clave, huella)
    estado.quitar_pendiente(clave)
    estado.guardar()
    top = lider(filas)
    if top is None:
        log.info(
            "%s %s: sin votos contabilizados (0 votos, actas %.1f%%) | %s",
            cargo,
            d["distrito"],
            t["actasContabilizadas"],
            ruta.name,
        )
    else:
        log.info(
            "%s %s: %s %.2f%% | actas %.1f%% | %s",
            cargo,
            d["distrito"],
            top["nombreAgrupacionPolitica"],
            top.get("porcentajeVotosValidos", 0),
            t["actasContabilizadas"],
            ruta.name,
        )
    if not problemas:
        return "guardado"
    for p in problemas:
        log.warning("   %s %s -> %s", cargo, d["distrito"], p)
    return "guardado_con_problemas"


def ejecutar_ciclo(
    cliente: ClienteOnpe,
    distritos: list,
    cargos: list,
    estado: Estado,
    directorio: Path,
    forzar: bool = False,
    cuarentena: Path | None = None,
    alcance: str | None = None,
) -> dict:
    """Un ciclo. `cuarentena` (por defecto la carpeta hermana `cuarentena` de `directorio`) recibe las lecturas
    que siguen partidas tras los reintentos; no cuentan como corte visto y quedan pendientes en `estado`.

    `alcance` (ver `alcance_de`) separa la marca de transmision vista por conjunto de unidades; sin alcance se
    usa la marca global de siempre."""
    cuarentena = Path(cuarentena) if cuarentena else Path(directorio).parent / "cuarentena"
    resumen = {
        "guardados": 0,
        "sin_cambios": 0,
        "iguales": 0,
        "vacios": 0,
        "con_problemas": 0,
        "cuarentena": 0,
        "omitido": False,
        "bloqueado": False,
    }
    try:
        fecha = (cliente.ultima_actualizacion() or {}).get("fechaProceso")
    except DesafioDetectado as exc:
        log.error("Desafio anti-bots: %s. Ciclo detenido; no se reintenta.", exc)
        resumen["bloqueado"] = True
        return resumen
    except ErrorOnpe as exc:
        log.error("No se pudo consultar la ultima transmision (%s). Ciclo omitido.", exc)
        return resumen
    ya_vista = bool(fecha and fecha == estado.transmision(alcance) and not forzar)
    unidades = {_clave(c, d) for c in cargos for d in distritos}
    propias = estado.pendientes_de(unidades)
    if ya_vista and not propias:
        log.info("Sin transmision nueva (%s). Ciclo omitido.", fecha)
        resumen["omitido"] = True
        return resumen
    if ya_vista:
        log.info("Sin transmision nueva (%s): se reintentan %d unidad(es) pendientes.", fecha, len(propias))
    else:
        try:
            revisar_proceso(cliente, estado)
        except DesafioDetectado as exc:
            log.error("Desafio anti-bots: %s. Ciclo detenido; no se reintenta.", exc)
            resumen["bloqueado"] = True
            return resumen
        except ErrorOnpe as exc:
            log.warning("No se pudo revisar el proceso activo (%s); se sigue con la descarga.", exc)
    fallos = 0
    for cargo in cargos:
        for d in distritos:
            clave = _clave(cargo, d)
            if ya_vista and not estado.es_pendiente(clave):
                continue  # transmision ya vista: solo se reintentan las pendientes
            try:
                resultado = _procesar_unidad(cliente, cargo, d, clave, estado, directorio, cuarentena, forzar)
            except DesafioDetectado as exc:
                log.error("Desafio anti-bots: %s. Ciclo detenido; no se reintenta.", exc)
                resumen["bloqueado"] = True
                return resumen
            except ErrorOnpe as exc:
                fallos += 1
                estado.marcar_pendiente(clave)
                estado.guardar()
                log.error("%s %s: %s (queda pendiente)", cargo, d["distrito"], exc)
                if fallos >= MAX_FALLOS_SEGUIDOS:
                    log.error("%d fallos seguidos: ciclo detenido para no cargar al servidor.", fallos)
                    return resumen
            else:
                resumen[CONTADOR_DE[resultado]] += 1
                if resultado == "guardado_con_problemas":
                    resumen["con_problemas"] += 1
                if resultado in REINICIAN_FALLOS:
                    fallos = 0
    # La transmision solo se marca como vista si el ciclo termino completo
    estado.marcar_transmision(alcance, fecha)
    estado.guardar()
    return resumen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provincia", default=None, help="ubigeo ONPE de la provincia (por defecto Lima: 140100)")
    ap.add_argument(
        "--departamento",
        nargs="+",
        metavar="DEP",
        help="uno o varios departamentos (nombre o codigo ONPE, p. ej. cusco o 070000): recorre todas "
        "sus provincias en un solo ciclo; no se combina con --provincia ni --distritos",
    )
    ap.add_argument("--distritos", nargs="*", help="nombres de distritos; por defecto todos los de la provincia")
    ap.add_argument("--cargos", nargs="+", default=["provincial", "regional"], choices=CARGOS)
    ap.add_argument("--intervalo", type=int, default=300, help="segundos entre ciclos (por defecto 300)")
    ap.add_argument("--una-vez", action="store_true", help="ejecuta un ciclo y termina")
    ap.add_argument("--forzar", action="store_true", help="ignora el checkpoint y vuelve a descargar")
    ap.add_argument("--data-dir", default="data", help="carpeta de salida (por defecto data)")
    ap.add_argument(
        "--refrescar-ubigeos",
        action="store_true",
        help="ignora la cache data/ubigeos y vuelve a leer nombres y codigos de distrito desde ONPE",
    )
    args = ap.parse_args(argv)
    if args.departamento and (args.provincia or args.distritos):
        ap.error("--departamento no se combina con --provincia ni --distritos")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    data = Path(args.data_dir)
    (data / "logs").mkdir(parents=True, exist_ok=True)
    logging.getLogger().addHandler(logging.FileHandler(data / "logs" / "poller.log", encoding="utf-8"))

    cliente = ClienteOnpe(log=log.info)
    try:
        if args.departamento:
            distritos = []
            for dep in args.departamento:
                distritos += cargar_distritos_departamento(
                    cliente, dep, data / "ubigeos", refrescar=args.refrescar_ubigeos
                )
            ambito = f"Departamento(s) {', '.join(args.departamento)}"
        else:
            provincia = args.provincia or "140100"
            distritos = filtrar_por_nombre(
                cargar_distritos(cliente, provincia, data / "ubigeos", refrescar=args.refrescar_ubigeos), args.distritos
            )
            ambito = f"Provincia {provincia}"
    except ErrorOnpe as exc:
        log.error("%s", exc)
        return 2
    log.info("%s: %d distritos, cargos %s", ambito, len(distritos), args.cargos)
    alcance = alcance_de(args.cargos, distritos)
    estado = Estado(data / "estado.json")
    try:
        while True:
            r = ejecutar_ciclo(
                cliente,
                distritos,
                args.cargos,
                estado,
                data / "snapshots",
                args.forzar,
                cuarentena=data / "cuarentena",
                alcance=alcance,
            )
            log.info("Ciclo: %s", r)
            if r["bloqueado"]:
                log.error("ONPE exige resolver un desafio anti-bots: el poller se detiene y no lo evade.")
                return 2
            if args.una_vez:
                return 0
            args.forzar = False  # --forzar solo aplica al primer ciclo
            log.info("Esperando %d s (Ctrl+C para detener)", args.intervalo)
            time.sleep(args.intervalo)
    except KeyboardInterrupt:
        log.info("Poller detenido manualmente.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
