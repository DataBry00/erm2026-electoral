"""Participacion ciudadana de ONPE (electores habiles, asistentes y ausentes) por pais, departamento y provincia.

Uso (desde la carpeta del proyecto, con el venv activo):
    python -m erm2026.participacion                       # pais, departamentos y provincias (unas 250 peticiones)
    python -m erm2026.participacion --solo-departamentos  # pais y departamentos (unas 30 peticiones)
    erm2026-participacion --data-dir otra/carpeta

Que guarda: UN archivo por corrida, data/participacion/participacion_<AAAAMMDDTHHMMSSZ>.json (el nombre ordena por
fecha), con el esquema y el proceso, la hora de captura, la ultima transmision de ONPE, el total del pais, el de cada
departamento y el de cada provincia, la verificacion y los avisos. Las cifras salen tal cual de ONPE; los porcentajes se
recalculan desde las cantidades (asistentes / electores habiles, la misma base que usa ONPE) y los pendientes son
electores habiles - asistentes - ausentes. ONPE solo cuenta las actas contabilizadas, por eso los pendientes bajan al
avanzar el conteo.

Verificacion (se guarda en el archivo): los electores habiles no cambian entre cortes, asi que la suma de los
departamentos debe dar el total del pais y la suma de las provincias, el de su departamento. Si no cuadran, el archivo se
escribe igual con `verificacion.ok = false` y el comando termina con codigo 1. Los asistentes si pueden moverse si ONPE
avanza el conteo mientras se descarga: esa diferencia solo genera un aviso.

Lima: ONPE cuenta la provincia de Lima dentro del departamento. Para que coincida con el mapa del proyecto, `regiones()`
calcula Lima (region) = departamento de Lima menos la provincia de Lima, y Lima Metropolitana = la provincia de Lima.

Respeto a ONPE: usa el ClienteOnpe del proyecto (pausa minima entre peticiones, reintentos solo ante 429, 5xx o red).
Si aparece el desafio anti-bots, se detiene y no escribe nada: no se intenta resolver ni eludir.

Codigos de salida: 0 (descarga completa y verificada), 1 (descarga completa pero la verificacion no cuadra), 2 (no se
pudo completar: no se escribe nada).
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from erm2026.cliente_onpe import ClienteOnpe, ErrorOnpe
from erm2026.constantes import DIR_DATOS
from erm2026.snapshots import escribir_atomico
from erm2026.ubigeos import normalizar6

ESQUEMA = 1
PROCESO = "ERM2026"
FUENTE = "ONPE /participacion-ciudadana"
SUBCARPETA = "participacion"
LIMA_REGION = "140000"
LIMA_PROVINCIA = "140100"
TOL_PCT = 0.002  # puntos porcentuales: diferencia tolerada entre nuestro porcentaje y el que publica ONPE
DEPARTAMENTOS_ESPERADOS = 25
TOL_ASISTENTES = 0.0005  # fraccion de los asistentes del pais que puede moverse mientras dura la descarga


def unidad(fila: dict | None, contexto: str = "") -> dict:
    """Cantidades y porcentajes de una respuesta de ONPE; falla con ErrorOnpe si falta algun dato o no es coherente."""
    try:
        habiles = int(fila["totalElectoresHabiles"])
        asistentes = int(fila["totalAsistentes"])
        ausentes = int(fila["totalAusentes"])
    except (TypeError, KeyError, ValueError):
        raise ErrorOnpe(f"ONPE no devolvio la participacion de {contexto or 'una unidad'}: {str(fila)[:160]}") from None
    if min(habiles, asistentes, ausentes) < 0 or asistentes + ausentes > habiles:
        raise ErrorOnpe(
            f"Participacion incoherente en {contexto or 'una unidad'}: {habiles} electores, "
            f"{asistentes} asistentes, {ausentes} ausentes"
        )
    return armar(habiles, asistentes, ausentes)


def armar(habiles: int, asistentes: int, ausentes: int) -> dict:
    """Unidad con porcentajes recalculados desde las cantidades."""
    return {
        "electores": habiles,
        "asistentes": asistentes,
        "ausentes": ausentes,
        "pendientes": habiles - asistentes - ausentes,
        "pct_asistentes": round(100 * asistentes / habiles, 3) if habiles else 0.0,
        "pct_ausentes": round(100 * ausentes / habiles, 3) if habiles else 0.0,
    }


def restar(total: dict, parte: dict) -> dict:
    """Total menos una parte (por ejemplo, Lima departamento menos la provincia de Lima), con porcentajes recalculados."""
    datos = [total[k] - parte[k] for k in ("electores", "asistentes", "ausentes")]
    if min(datos) < 0 or datos[1] + datos[2] > datos[0]:
        raise ValueError("la parte supera al total o deja cantidades incoherentes")
    return armar(*datos)


def regiones(datos: dict) -> dict[str, dict]:
    """Participacion por region del mapa: los departamentos tal cual, salvo Lima, que se separa en region y provincia."""
    salida: dict[str, dict] = {}
    for codigo, u in datos["departamentos"].items():
        if codigo != LIMA_REGION:
            salida[codigo] = dict(u)
            continue
        provincia = datos["provincias"].get(LIMA_PROVINCIA)
        if provincia:
            salida[LIMA_REGION] = restar(u, provincia)
            salida[LIMA_PROVINCIA] = {k: v for k, v in provincia.items() if k != "departamento"}
        else:
            salida[LIMA_REGION] = dict(u)
    return salida


def verificar(datos: dict) -> tuple[dict, list[str]]:
    """(verificacion, avisos) de un conjunto de datos ya descargado; no hace peticiones."""
    nacional, deptos, provincias = datos["nacional"], datos["departamentos"], datos["provincias"]
    avisos: list[str] = []
    suma = sum(u["electores"] for u in deptos.values())
    dif_asistentes = sum(u["asistentes"] for u in deptos.values()) - nacional["asistentes"]
    con_diferencia = []
    completo = datos.get("alcance") == "completo"  # con --solo-departamentos faltan provincias: no se compara
    for codigo, u in deptos.items():
        hijas = [p for p in provincias.values() if p["departamento"] == codigo]
        if completo and hijas and sum(p["electores"] for p in hijas) != u["electores"]:
            con_diferencia.append(codigo)
    if abs(dif_asistentes) > TOL_ASISTENTES * max(nacional["asistentes"], 1):
        avisos.append(
            f"Los asistentes de los departamentos difieren en {dif_asistentes} de los del pais: ONPE avanzo el conteo "
            "mientras se descargaba."
        )
    verificacion = {
        "electores_departamentos": suma,
        "electores_pais": nacional["electores"],
        "departamentos_con_diferencia_en_provincias": con_diferencia,
        "diferencia_asistentes": dif_asistentes,
        "ok": suma == nacional["electores"] and not con_diferencia,
    }
    return verificacion, avisos


def _codigos(filas, campo: str, prefijo: str | None = None) -> list[str]:
    codigos = {normalizar6(f[campo]) for f in filas or [] if f.get(campo)}
    return sorted(c for c in codigos if prefijo is None or c[:2] == prefijo[:2])


def _contrastar(u: dict, fila: dict, contexto: str, avisos: list[str]) -> None:
    for propio, onpe in (("pct_asistentes", "porcentajeAsistentes"), ("pct_ausentes", "porcentajeAusentes")):
        publicado = fila.get(onpe)
        if isinstance(publicado, int | float) and abs(u[propio] - publicado) > TOL_PCT:
            avisos.append(f"{contexto}: {propio} {u[propio]} difiere del {publicado} que publica ONPE.")


def descargar(
    cliente, solo_departamentos: bool = False, progreso=None, departamentos_esperados: int = DEPARTAMENTOS_ESPERADOS
) -> dict:
    """Pide a ONPE la participacion del pais, de cada departamento y (salvo --solo-departamentos) de cada provincia.

    Con solo_departamentos se baja ademas la provincia de Lima, que hace falta para separar Lima (region) y Lima
    Metropolitana. Cualquier falla o dato incompleto lanza ErrorOnpe y no devuelve nada a medias."""
    inicio, peticiones, avisos = time.monotonic(), 0, []
    aviso = progreso or (lambda texto: None)

    def pedir_totales(contexto: str, *args, opcional: bool = False, **kwargs) -> dict | None:
        nonlocal peticiones
        peticiones += 1
        fila = cliente.participacion_totales(*args, **kwargs)
        if opcional and not fila:
            return None
        u = unidad(fila, contexto)
        _contrastar(u, fila, contexto, avisos)
        return u

    def pedir_lista(*args, **kwargs):
        nonlocal peticiones
        peticiones += 1
        return cliente.participacion_ubigeos_total(*args, **kwargs)

    peticiones += 1
    transmision = cliente.ultima_actualizacion()
    nacional = pedir_totales("el pais")
    departamentos_codigos = _codigos(pedir_lista(), "ubigeoNivel01")
    if not departamentos_codigos:
        raise ErrorOnpe("ONPE no devolvio la lista de departamentos")
    if len(departamentos_codigos) != departamentos_esperados:
        avisos.append(
            f"ONPE devolvio {len(departamentos_codigos)} departamentos (se esperaban {departamentos_esperados})."
        )
    departamentos: dict[str, dict] = {}
    provincias: dict[str, dict] = {}
    for n, dep in enumerate(departamentos_codigos, 1):
        departamentos[dep] = pedir_totales(f"el departamento {dep}", "ubigeo_nivel_01", nivel1=dep)
        if solo_departamentos:
            codigos_prov = [LIMA_PROVINCIA] if dep == LIMA_REGION else []
        else:
            codigos_prov = _codigos(pedir_lista("ubigeo_nivel_01", nivel1=dep), "ubigeoNivel02", dep)
            if not codigos_prov:
                raise ErrorOnpe(f"ONPE no devolvio provincias para el departamento {dep}")
        for prov in codigos_prov:
            lima_opcional = solo_departamentos and prov == LIMA_PROVINCIA
            u = pedir_totales(
                f"la provincia {prov}", "ubigeo_nivel_02", nivel1=dep, nivel2=prov, opcional=lima_opcional
            )
            if u is None:
                avisos.append(
                    f"ONPE no devolvio la participacion de la provincia {prov}: Lima (region) se toma tal como "
                    "la publica ONPE, sin separar Lima Metropolitana."
                )
                continue
            provincias[prov] = {"departamento": dep, **u}
        aviso(f"Departamento {dep} ({n}/{len(departamentos_codigos)}): {departamentos[dep]['electores']:,} electores")
    datos = {
        "esquema": ESQUEMA,
        "proceso": PROCESO,
        "fuente": FUENTE,
        "alcance": "solo_departamentos" if solo_departamentos else "completo",
        "capturado_en": datetime.now(UTC).isoformat(timespec="seconds"),
        "onpe_ultima_actualizacion": transmision,
        "peticiones": peticiones,
        "nacional": nacional,
        "departamentos": departamentos,
        "provincias": provincias,
    }
    datos["verificacion"], extra = verificar(datos)
    datos["avisos"] = avisos + extra
    datos["duracion_s"] = round(time.monotonic() - inicio, 1)
    return datos


def archivos(data_dir: Path) -> list[Path]:
    """Archivos de participacion guardados, del mas antiguo al mas reciente (el nombre lleva la fecha)."""
    return sorted((Path(data_dir) / SUBCARPETA).glob("participacion_*.json"))


def ultimo_archivo(data_dir: Path) -> Path | None:
    lista = archivos(data_dir)
    return lista[-1] if lista else None


def cargar(ruta: Path) -> dict:
    """Lee un archivo de participacion; falla con ErrorOnpe si no es de este esquema."""
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if datos.get("esquema") != ESQUEMA:
        raise ErrorOnpe(f"{ruta}: esquema {datos.get('esquema')!r}, se esperaba {ESQUEMA}")
    return datos


def main(argv=None, cliente=None) -> int:
    ap = argparse.ArgumentParser(description="Participacion ciudadana de ONPE por pais, departamento y provincia.")
    ap.add_argument("--data-dir", default=str(DIR_DATOS), help="carpeta de datos (por defecto data)")
    ap.add_argument("--solo-departamentos", action="store_true", help="no baja las provincias (salvo la de Lima)")
    ap.add_argument(
        "--departamentos-esperados",
        type=int,
        default=DEPARTAMENTOS_ESPERADOS,
        help="departamentos que debe devolver ONPE (por defecto 25; la segunda eleccion regional tuvo 15)",
    )
    args = ap.parse_args(argv)

    try:
        datos = descargar(
            cliente or ClienteOnpe(),
            args.solo_departamentos,
            progreso=print,
            departamentos_esperados=args.departamentos_esperados,
        )
    except ErrorOnpe as exc:
        print(f"No se pudo descargar la participacion: {exc}")
        return 2
    carpeta = Path(args.data_dir) / SUBCARPETA
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"participacion_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    escribir_atomico(ruta, json.dumps(datos, ensure_ascii=False, separators=(",", ":")))

    n = datos["nacional"]
    print(
        f"\nPais: {n['electores']:,} electores | asistentes {n['asistentes']:,} ({n['pct_asistentes']} %) | "
        f"ausentes {n['ausentes']:,} ({n['pct_ausentes']} %) | pendientes {n['pendientes']:,}"
    )
    print(f"{datos['peticiones']} peticiones en {datos['duracion_s']} s | alcance: {datos['alcance']}")
    for texto in datos["avisos"]:
        print("AVISO:", texto)
    v = datos["verificacion"]
    if v["ok"]:
        print("Verificacion: la suma de departamentos y de provincias coincide con ONPE.")
    else:
        print(
            f"VERIFICACION FALLIDA: departamentos suman {v['electores_departamentos']:,} electores y el pais "
            f"{v['electores_pais']:,}; provincias que no cuadran: {v['departamentos_con_diferencia_en_provincias']}"
        )
    print("Escrito:", ruta)
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
