"""Validacion de los snapshots contra los totales oficiales agregados de ONPE.

Para cada GRUPO suma el ULTIMO snapshot de cada distrito y lo compara con lo que ONPE publica para ese nivel:
  - cargo provincial -> grupo = provincia   (totales/participantes en ubigeo_nivel_02)
  - cargo regional   -> grupo = departamento (totales/participantes en ubigeo_nivel_01)
  - cargo consejero  -> grupo = provincia   (ubigeo_nivel_02)  [Fase 4, opcional con --cargos]
  - cargo distrital  -> grupo = provincia   (ubigeo_nivel_02)  [Fase 4; en Lima ONPE responde 204: SIN_OFICIAL]
Para consejero y distrital los distritos esperados salen del mapa de calor de SU eleccion: no todos los
distritos tienen esos cargos (en Lima el mapa de calor distrital lista 42 de 43: falta el cercado 140101).
Se comparan los totales de actas y votos (CAMPOS) y los votos por agrupacion (incluye blancos 80 y nulos 81).
Solo lee data/snapshots/ (la cuarentena no cuenta). Costo: 2 peticiones por grupo, mas las de ubigeos que
falten en la cache data/ubigeos/.

Estados de cada grupo:
  OK           todo cuadra (una coincidencia exacta es concluyente, sin importar las fechas).
  DESFASE      no cuadra, pero algun snapshot del grupo es de un corte MAS VIEJO que el oficial (se compara con
               el snapshot mas viejo, no con el mas nuevo): recapturar con el poller; no es un error de los datos.
               La columna `rezagados` nombra los distritos con snapshot anterior al oficial.
  ERROR        no cuadra y todos los snapshots son del mismo corte que el oficial: inconsistencia real.
  AVISO        no cuadra y el oficial es ANTERIOR a algun snapshot y ninguno es mas viejo que el: no es
               comparable ahora; repetir mas tarde.
  INCOMPLETO   faltan distritos del grupo: no se compara (ni se pide el oficial). Si una provincia entera no
               participa en ese cargo, usar --excluir-provincias CARGO:PROVINCIA.
  SIN_OFICIAL  ONPE no publica ese nivel para el grupo (204).
  FALLO        la peticion fallo; el detalle trae el mensaje.

Uso:
    python -m erm2026.validar                                  # todos los grupos con snapshots
    python -m erm2026.validar --departamento cusco             # solo un departamento
    python -m erm2026.validar --departamento cajamarca --cargos consejero   # cargos de la Fase 4
    python -m erm2026.validar --excluir-provincias regional:140100 --detalle

Salida: tabla en pantalla y data/validacion/validacion_<fecha>.csv. Codigo de salida: 0 sin ERROR, 1 con ERROR,
2 si no se pudo completar (desafio anti-bots, fallos seguidos o sin snapshots). El desafio no se evade.
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from .cliente_onpe import RUTAS, ClienteOnpe, DesafioDetectado, ErrorOnpe
from .constantes import CARGOS, MAX_FALLOS_SEGUIDOS
from .geo import cargar_distritos, cargar_distritos_departamento, resolver_departamento
from .snapshots import fecha_compacta, leer_snapshots
from .ubigeos import ONPE_DEPARTAMENTOS, niveles, normalizar6

log = logging.getLogger("erm2026.validar")

CAMPOS = ("totalActas", "contabilizadas", "enviadasJee", "pendientesJee", "totalVotosEmitidos", "totalVotosValidos")
NIVEL = {
    "provincial": "ubigeo_nivel_02",
    "regional": "ubigeo_nivel_01",
    "consejero": "ubigeo_nivel_02",
    "distrital": "ubigeo_nivel_02",
}
# Cargos que no cubren todos los distritos de la provincia: los esperados salen del mapa de calor de su eleccion.
CARGOS_CON_ELECCION_PARCIAL = frozenset({"consejero", "distrital"})
COLUMNAS_CSV = (
    ["cargo", "grupo", "nombre", "distritos", "esperados", "faltan", "estado", "fecha_oficial", "fecha_ultimo_snapshot"]
    + [f"dif_{c}" for c in CAMPOS]
    + ["agrupaciones_con_dif", "max_abs_dif_votos", "detalle", "rezagados"]
)


def grupo_de(cargo: str, ubigeo: str) -> str:
    p = niveles(ubigeo)
    return p["n1"] if NIVEL[cargo] == "ubigeo_nivel_01" else p["n2"]


def cargar_ultimos(snapshots_dir: Path, cargo: str) -> dict:
    """Ultimo snapshot (por fecha de actualizacion) de cada distrito para un cargo: {ubigeo: snapshot}."""
    ultimos: dict = {}
    for _, s in leer_snapshots(snapshots_dir, cargo):
        ub, clave = normalizar6(s["meta"]["ubigeo"]), fecha_compacta(s["meta"]["fecha_actualizacion"])
        if ub not in ultimos or clave > ultimos[ub]["_clave"]:
            s["_clave"] = clave
            ultimos[ub] = s
    return ultimos


def agrupar(ultimos: dict, cargo: str) -> dict:
    grupos: dict = {}
    for ub, s in ultimos.items():
        grupos.setdefault(grupo_de(cargo, ub), {})[ub] = s
    return grupos


def distritos_con_eleccion(cliente, cargo: str, provincia: str) -> set | None:
    """Distritos de la provincia que tienen ese cargo, segun el mapa de calor de su eleccion.

    No todos los distritos tienen todos los cargos (en Lima el mapa de calor distrital lista 42 de 43: falta el
    cercado 140101). Devuelve None si ONPE no lista ninguno: entonces se esperan todos los de la provincia."""
    filas = (
        cliente.mapa_calor(
            RUTAS[cargo]["idEleccion"], "ubigeo_nivel_02", nivel1=niveles(provincia)["n1"], nivel2=provincia
        )
        or []
    )
    return {normalizar6(r["ubigeoNivel03"]) for r in filas if r.get("ubigeoNivel03")} or None


def distritos_esperados(cliente, cargo: str, grupo: str, cache_dir: Path, excluir=frozenset()) -> dict:
    """{ubigeo: nombre} de todos los distritos del grupo segun ONPE, sin las provincias excluidas."""
    if NIVEL[cargo] == "ubigeo_nivel_01":
        filas = cargar_distritos_departamento(cliente, grupo, cache_dir)
    else:
        filas = cargar_distritos(cliente, grupo, cache_dir)
        if cargo in CARGOS_CON_ELECCION_PARCIAL:
            con_eleccion = distritos_con_eleccion(cliente, cargo, grupo)
            if con_eleccion is not None:
                filas = [f for f in filas if f["ubigeo"] in con_eleccion]
    return {f["ubigeo"]: f["distrito"] for f in filas if f["n2"] not in excluir}


def pedir_oficial(cliente, cargo: str, grupo: str) -> tuple:
    """(totales, participantes) oficiales del grupo; (None, None) si ONPE responde 204 a los totales."""
    id_eleccion, nivel = RUTAS[cargo]["idEleccion"], NIVEL[cargo]
    n1 = niveles(grupo)["n1"]
    n2 = grupo if nivel == "ubigeo_nivel_02" else None
    t = cliente.totales(id_eleccion, nivel, nivel1=n1, nivel2=n2)
    if t is None:
        return None, None
    return t, cliente.participantes_ubicacion(cargo, nivel, nivel1=n1, nivel2=n2)


def comparar(snaps: dict, oficial_t: dict, oficial_filas: list | None) -> dict:
    """Diferencias (snapshots - oficial) en totales y en votos por agrupacion. dif_votos=None si no hay filas oficiales."""
    dif_tot = {
        c: sum(int(s["totales"].get(c) or 0) for s in snaps.values()) - int(oficial_t.get(c) or 0) for c in CAMPOS
    }
    if oficial_filas is None:
        return {"dif_tot": dif_tot, "dif_votos": None, "nombres": {}}
    propios: Counter = Counter()
    nombres: dict = {}
    for s in snaps.values():
        for r in s["participantes"]:
            cod = str(r["codigoAgrupacionPolitica"])
            propios[cod] += int(r["totalVotosValidos"])
            nombres[cod] = r.get("nombreAgrupacionPolitica", "")
    oficial = {}
    for r in oficial_filas:
        cod = str(r["codigoAgrupacionPolitica"])
        oficial[cod] = int(r["totalVotosValidos"])
        nombres.setdefault(cod, r.get("nombreAgrupacionPolitica", ""))
    dif_votos = {
        c: propios.get(c, 0) - oficial.get(c, 0)
        for c in set(propios) | set(oficial)
        if propios.get(c, 0) != oficial.get(c, 0)
    }
    return {"dif_tot": dif_tot, "dif_votos": dif_votos, "nombres": nombres}


def clasificar(comp: dict, fecha_oficial: str, fecha_ultimo: str, fecha_primero: str | None = None) -> str:
    """OK / DESFASE / ERROR / AVISO. `fecha_primero` es el corte del snapshot MAS VIEJO del grupo (por defecto,
    el mismo `fecha_ultimo`: grupo de un solo corte). Si algun snapshot es mas viejo que el oficial, la
    diferencia puede ser un snapshot rezagado: DESFASE (recapturar), aunque otros snapshots ya esten al dia."""
    if not any(comp["dif_tot"].values()) and not comp["dif_votos"]:
        return "OK"
    f_of, f_ult = fecha_compacta(fecha_oficial), fecha_compacta(fecha_ultimo)
    f_pri = fecha_compacta(fecha_primero) if fecha_primero else f_ult
    if f_pri < f_of:
        return "DESFASE"
    return "ERROR" if f_of == f_ult else "AVISO"


def _fila_base(cargo: str, grupo: str, snaps: dict) -> dict:
    primero = next(iter(snaps.values()))["meta"]
    nombre = (
        primero.get("provincia")
        if NIVEL[cargo] == "ubigeo_nivel_02"
        else ONPE_DEPARTAMENTOS.get(grupo, primero.get("departamento"))
    )
    return {
        "cargo": cargo,
        "grupo": grupo,
        "nombre": nombre or "",
        "distritos": len(snaps),
        "esperados": None,
        "faltan": None,
        "estado": None,
        "fecha_oficial": "",
        "fecha_ultimo_snapshot": max((s["meta"]["fecha_actualizacion"] for s in snaps.values()), key=fecha_compacta),
        **{f"dif_{c}": None for c in CAMPOS},
        "agrupaciones_con_dif": None,
        "max_abs_dif_votos": None,
        "detalle": "",
        "rezagados": "",
    }


def validar_grupo(cliente, cargo: str, grupo: str, snaps: dict, cache_dir: Path, excluir=frozenset()) -> dict:
    snaps = {u: s for u, s in snaps.items() if niveles(u)["n2"] not in excluir}
    fila = _fila_base(cargo, grupo, snaps) if snaps else None
    if fila is None:
        return {}
    esperados = distritos_esperados(cliente, cargo, grupo, cache_dir, excluir)
    faltan = sorted(set(esperados) - set(snaps))
    fila.update(esperados=len(esperados), faltan=len(faltan), distritos=len(snaps))
    if faltan:
        con_snapshot = {niveles(u)["n2"] for u in snaps}
        ausentes = sorted({niveles(u)["n2"] for u in faltan} - con_snapshot)  # provincias enteras sin snapshot
        detalle = (
            f"faltan {len(faltan)}: " + ", ".join(esperados[u] for u in faltan[:5]) + ("..." if len(faltan) > 5 else "")
        )
        if ausentes:
            detalle += (
                f" | provincias sin ningun snapshot: {', '.join(ausentes)}; si no participan en este cargo "
                f"usa --excluir-provincias {cargo}:{ausentes[0]}"
            )
        fila.update(estado="INCOMPLETO", detalle=detalle)
        return fila
    t, filas_of = pedir_oficial(cliente, cargo, grupo)
    if t is None:
        fila.update(estado="SIN_OFICIAL", detalle="ONPE no publica totales de este nivel para el grupo (204)")
        return fila
    comp = comparar(snaps, t, filas_of)
    fila["fecha_oficial"] = t["fechaActualizacion"]
    fecha_primero = min((s["meta"]["fecha_actualizacion"] for s in snaps.values()), key=fecha_compacta)
    fila["estado"] = clasificar(comp, t["fechaActualizacion"], fila["fecha_ultimo_snapshot"], fecha_primero)
    if fila["estado"] == "DESFASE":
        f_of = fecha_compacta(t["fechaActualizacion"])
        fila["rezagados"] = ", ".join(
            f"{s['meta']['distrito']} ({u})"
            for u, s in sorted(snaps.items())
            if fecha_compacta(s["meta"]["fecha_actualizacion"]) < f_of
        )
    for c in CAMPOS:
        fila[f"dif_{c}"] = comp["dif_tot"][c]
    if comp["dif_votos"] is None:
        fila["detalle"] = "ONPE no devolvio votos por agrupacion para el grupo: solo se comparan los totales"
    else:
        fila["agrupaciones_con_dif"] = len(comp["dif_votos"])
        fila["max_abs_dif_votos"] = max((abs(v) for v in comp["dif_votos"].values()), default=0)
        peores = sorted(comp["dif_votos"].items(), key=lambda kv: -abs(kv[1]))
        fila["detalle"] = "; ".join(f"{c} {comp['nombres'].get(c, '')[:22]}: {v:+d}" for c, v in peores)
    return fila


def validar_grupos(
    cliente,
    snapshots_dir: Path,
    cargos: list,
    cache_dir: Path,
    excluir: dict | None = None,
    departamentos: set | None = None,
) -> tuple:
    """Valida todos los grupos con snapshots. Devuelve (filas, interrumpido)."""
    excluir = excluir or {}
    filas, fallos = [], 0
    for cargo in cargos:
        grupos = agrupar(cargar_ultimos(snapshots_dir, cargo), cargo)
        for grupo in sorted(grupos):
            if departamentos and niveles(grupo)["n1"] not in departamentos:
                continue
            log.info("Validando %s %s (%d distritos con snapshot)", cargo, grupo, len(grupos[grupo]))
            try:
                fila = validar_grupo(cliente, cargo, grupo, grupos[grupo], cache_dir, frozenset(excluir.get(cargo, ())))
                fallos = 0
            except DesafioDetectado as exc:
                log.error("Desafio anti-bots: %s. Validacion detenida; no se reintenta.", exc)
                return filas, True
            except ErrorOnpe as exc:
                fallos += 1
                log.error("%s %s: %s", cargo, grupo, exc)
                fila = {**_fila_base(cargo, grupo, grupos[grupo]), "estado": "FALLO", "detalle": str(exc)[:200]}
                if fallos >= MAX_FALLOS_SEGUIDOS:
                    filas.append(fila)
                    log.error("%d fallos seguidos: validacion detenida para no cargar al servidor.", fallos)
                    return filas, True
            if fila:
                filas.append(fila)
    return filas, False


def _linea(f: dict) -> str:
    partes = [f"[{f['estado']}] {f['cargo']} {f['grupo']} {f['nombre']}"]
    if f["esperados"] is not None:
        partes.append(f"{f['distritos']}/{f['esperados']} distritos")
    if f["fecha_oficial"]:
        partes.append(f"oficial {f['fecha_oficial'][:19]}Z vs ultimo snapshot {f['fecha_ultimo_snapshot'][:19]}Z")
    difs = ", ".join(f"{c}{f[f'dif_{c}']:+d}" for c in CAMPOS if f.get(f"dif_{c}"))
    if difs:
        partes.append("dif totales: " + difs)
    if f.get("agrupaciones_con_dif"):
        partes.append(f"{f['agrupaciones_con_dif']} agrupacion(es) con diferencia")
    return " | ".join(partes)


def escribir_csv(ruta: Path, filas: list) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNAS_CSV, extrasaction="ignore")
        w.writeheader()
        w.writerows(filas)


def _parse_excluir(items: list, ap: argparse.ArgumentParser) -> dict:
    out: dict = {}
    for it in items:
        cargo, _, prov = it.partition(":")
        if cargo not in NIVEL or not prov.isdigit():
            ap.error(f"--excluir-provincias espera CARGO:PROVINCIA (p. ej. regional:140100), recibi {it!r}")
        out.setdefault(cargo, set()).add(normalizar6(prov))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Valida los snapshots contra los totales oficiales agregados de ONPE.")
    ap.add_argument("--data-dir", default="data", help="carpeta de datos (por defecto data)")
    ap.add_argument(
        "--cargos",
        nargs="+",
        default=["provincial", "regional"],
        choices=CARGOS,
        help="cargos a validar (por defecto provincial y regional; consejero y distrital son opcionales)",
    )
    ap.add_argument("--departamento", nargs="+", metavar="DEP", help="solo los grupos de estos departamentos")
    ap.add_argument(
        "--excluir-provincias",
        nargs="+",
        metavar="CARGO:PROVINCIA",
        default=[],
        help="provincias que no participan en ese cargo, p. ej. regional:140100",
    )
    ap.add_argument("--detalle", action="store_true", help="muestra todas las diferencias por agrupacion")
    args = ap.parse_args(argv)
    excluir = _parse_excluir(args.excluir_provincias, ap)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    try:
        deptos = {resolver_departamento(d) for d in args.departamento or []}
    except ErrorOnpe as exc:
        log.error("%s", exc)
        return 2
    data = Path(args.data_dir)
    cliente = ClienteOnpe(log=log.info)
    filas, interrumpido = validar_grupos(cliente, data / "snapshots", args.cargos, data / "ubigeos", excluir, deptos)
    if not filas:
        log.error("No hay grupos para validar en %s (revisa --cargos / --departamento).", data / "snapshots")
        return 2
    ruta = data / "validacion" / f"validacion_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.csv"
    escribir_csv(ruta, filas)
    conteo = Counter(f["estado"] for f in filas)
    print(f"\nValidacion contra totales oficiales: {len(filas)} grupo(s)")
    for estado in ("OK", "DESFASE", "ERROR", "AVISO", "INCOMPLETO", "SIN_OFICIAL", "FALLO"):
        if conteo[estado]:
            print(f"  {estado:<12}{conteo[estado]}")
    for f in filas:
        if f["estado"] != "OK":
            print(_linea(f))
            if f.get("rezagados"):
                print(f"      snapshots anteriores al oficial: {f['rezagados']}")
            if f["detalle"] and (args.detalle or f["estado"] in ("INCOMPLETO", "SIN_OFICIAL", "FALLO")):
                print(f"      {f['detalle']}")
            elif f["detalle"]:
                print(f"      mayores diferencias: {'; '.join(f['detalle'].split('; ')[:3])}")
    if conteo["DESFASE"]:
        print(
            f"\n{conteo['DESFASE']} grupo(s) desfasados: ONPE publico un corte mas nuevo o hay snapshots rezagados. Recaptura con el poller "
            "(p. ej. --departamento <dep>) y vuelve a validar."
        )
    print(f"Detalle: {ruta}")
    if interrumpido:
        print(
            "AVISO: la validacion se detuvo antes de terminar (desafio anti-bots o fallos seguidos).", file=sys.stderr
        )
        return 2
    return 1 if conteo["ERROR"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
