"""Tabla de distritos (ubigeo ONPE <-> nombre) tomada del GeoJSON oficial de ONPE.

Nunca se escriben a mano los pares codigo-nombre: el orden de ONPE no es alfabetico ni coincide con INEI
(por ejemplo, 140124 = SAN ISIDRO, 140108 = CHORRILLOS, 140113 = LURIN).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, Optional
import logging

from .onpe_client import OnpeClient, OnpeError
from .ubigeos import ONPE_DEPARTAMENTOS, name_key, norm6

log = logging.getLogger(__name__)


def cargar_distritos(client: OnpeClient, provincia: str = "140100",
                     cache_dir: Path = Path("data/ubigeos"), refrescar: bool = False) -> list[dict]:
    """Distritos de una provincia: union de los codigos de mapa-calor y los IDs del GeoJSON.

    Los nombres salen del GeoJSON. Sin nombre -> 'SIN NOMBRE <ubigeo>'; ID repetido -> 'A | B (AMBIGUO)'.
    Nunca se adivina un nombre.

    La tabla se guarda en cache_dir y la cache no caduca sola: con `refrescar=True` se ignora la cache,
    se vuelve a leer el GeoJSON de ONPE y se sobrescribe (util si ONPE corrige un nombre o un ID)."""
    provincia = norm6(provincia)
    cache = Path(cache_dir) / f"distritos_{provincia}.json"
    if cache.exists() and not refrescar:
        return json.loads(cache.read_text(encoding="utf-8"))
    geo = client.geodata("provincias", provincia)
    if not geo or "features" not in geo:
        raise OnpeError(f"No se pudo obtener el GeoJSON de la provincia {provincia}")
    n1, n2 = provincia[:2] + "0000", provincia
    por_id = {}
    for f in geo["features"]:
        p = f["properties"]
        por_id.setdefault(norm6(p["ID"]), []).append(p)
    try:
        mc = client.mapa_calor(3, "ubigeo_nivel_02", n01=n1, n02=n2) or []
    except OnpeError as e:
        log.warning("Provincia %s: no se pudo leer mapa-calor (%s); la lista usa solo el GeoJSON", provincia, e)
        mc = []
    codigos = sorted({norm6(r["ubigeoNivel03"]) for r in mc if r.get("ubigeoNivel03")} | set(por_id))
    base = geo["features"][0]["properties"]
    filas = []
    for ub in codigos:
        props = por_id.get(ub, [])
        nombres = list(dict.fromkeys(p["DISTRITO"] for p in props))
        if not props:
            nombre = f"SIN NOMBRE {ub}"
            log.warning("Provincia %s: el distrito %s no tiene nombre en el GeoJSON de ONPE", provincia, ub)
        elif len(nombres) > 1:
            nombre = " | ".join(nombres) + " (AMBIGUO)"
            log.warning("Provincia %s: el ID %s aparece con varios nombres en el GeoJSON: %s", provincia, ub, nombres)
        else:
            nombre = nombres[0]
        ref = props[0] if props else base
        filas.append({"ubigeo": ub, "distrito": nombre, "provincia": ref["PROVINCIA"],
                      "departamento": ref["DEPARTAMEN"], "n1": n1, "n2": n2})
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
    return filas


def resolver_departamento(texto) -> str:
    """'Cusco', 'La Libertad' / 'la_libertad', '07' o '070000' -> codigo ONPE de 6 digitos ('070000').

    Los codigos son los de ONPE (Cusco 070000, Lima 140000), no los de INEI. Un codigo que no sea de
    departamento (p. ej. una provincia, 070100) o un nombre desconocido falla: no se adivina."""
    t = str(texto).strip()
    if re.fullmatch(r"\d+(\.0)?", t):
        digitos = t.split(".")[0]
        try:
            cod = digitos.zfill(2) + "0000" if len(digitos) <= 2 else norm6(digitos)
        except ValueError:  # mas de 6 digitos: no es un codigo de ubigeo
            cod = None
        if cod in ONPE_DEPARTAMENTOS:
            return cod
    else:
        por_nombre = {name_key(n): c for c, n in ONPE_DEPARTAMENTOS.items()}
        cod = por_nombre.get(name_key(t.replace("_", " ")))
        if cod:
            return cod
    raise OnpeError(f"{texto!r} no es un departamento de ONPE. Validos: "
                    + ", ".join(f"{n} ({c})" for c, n in sorted(ONPE_DEPARTAMENTOS.items(), key=lambda x: x[1])))


def cargar_distritos_departamento(client: OnpeClient, departamento: str,
                                  cache_dir: Path = Path("data/ubigeos"), refrescar: bool = False) -> list[dict]:
    """Distritos de TODAS las provincias de un departamento (las provincias salen de ubigeos-total).

    Cada provincia usa `cargar_distritos` (con su cache en `cache_dir`), asi que los nombres dudosos del
    GeoJSON se marcan igual que alli. Costo: 1 peticion + 2 por provincia que no este en cache."""
    dep = resolver_departamento(departamento)
    filas = client.participacion_ubigeos_total("ubigeo_nivel_01", n01=dep) or []
    todas = {norm6(r["ubigeoNivel02"]) for r in filas if r.get("ubigeoNivel02")}
    provincias = sorted(p for p in todas if p[:2] == dep[:2])
    if todas - set(provincias):
        log.warning("Departamento %s: ONPE devolvio provincias de otro departamento, se ignoran: %s",
                    dep, sorted(todas - set(provincias)))
    if not provincias:
        raise OnpeError(f"ONPE no devolvio provincias para el departamento {dep} ({ONPE_DEPARTAMENTOS[dep]})")
    log.info("Departamento %s (%s): %d provincias", dep, ONPE_DEPARTAMENTOS[dep], len(provincias))
    distritos: list[dict] = []
    for prov in provincias:
        distritos.extend(cargar_distritos(client, prov, cache_dir, refrescar))
    return distritos


def filtrar_por_nombre(filas: Iterable[dict], nombres: Optional[Iterable[str]]) -> list[dict]:
    """Filtra por nombre de distrito (sin tildes ni mayusculas). Falla si algun nombre no existe."""
    filas = list(filas)
    if not nombres:
        return filas
    indice = {name_key(r["distrito"]): r for r in filas}
    elegidos, faltan = [], []
    for n in nombres:
        r = indice.get(name_key(n.replace("_", " ")))
        (elegidos if r else faltan).append(r or n)
    if faltan:
        raise OnpeError(f"Distritos no encontrados en la provincia: {faltan}. "
                        f"Disponibles: {sorted(indice)}")
    return elegidos
