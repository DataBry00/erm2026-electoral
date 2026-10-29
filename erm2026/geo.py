"""Tabla de distritos (ubigeo ONPE <-> nombre) tomada del GeoJSON oficial de ONPE (y, solo para huecos, del catalogo estatico).

Nunca se escriben a mano los pares codigo-nombre: el orden de ONPE no es alfabetico ni coincide con INEI
(por ejemplo, 140124 = SAN ISIDRO, 140108 = CHORRILLOS, 140113 = LURIN).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from pathlib import Path

from .cliente_onpe import ClienteOnpe, ErrorOnpe
from .constantes import DIR_UBIGEOS
from .snapshots import escribir_atomico
from .ubigeos import ONPE_DEPARTAMENTOS, clave_nombre, nivel, normalizar6, sin_ambiguos

log = logging.getLogger(__name__)


CATALOGO_UBIGEOS = "v1.json"  # catalogo estatico de ONPE; vive junto a las caches de distritos


def _indice_catalogo(cache_dir: Path) -> dict[str, str]:
    """{ubigeo de 6 digitos: NOMBRE} desde el catalogo de ONPE guardado en cache_dir.

    Devuelve {} (y avisa) si el archivo falta o no tiene la forma esperada: el parche nunca debe romper la
    carga ni dejar un nombre sin marcar. Un elemento invalido se salta; un ubigeo con nombres distintos se descarta."""
    ruta = Path(cache_dir) / CATALOGO_UBIGEOS
    if not ruta.exists():
        log.warning("Catalogo de ubigeos no encontrado en %s: los nombres defectuosos seguiran marcados", ruta)
        return {}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("No se pudo leer el catalogo %s (%s)", ruta, e)
        return {}
    if not isinstance(datos, list):
        log.warning("El catalogo %s no es una lista (es %s): estructura no reconocida", ruta, type(datos).__name__)
        return {}
    pares: list[tuple[str, str]] = []
    for item in datos:
        try:
            ub = normalizar6(item["c_ubigeo"])
        except (KeyError, TypeError, ValueError):
            continue
        nombre = item.get("c_nombre")
        if not isinstance(nombre, str) or not nombre.strip():
            continue
        pares.append((ub, nombre.strip().upper()))
    indice, dudosos = sin_ambiguos(pares)
    if dudosos:
        log.warning(
            "Catalogo %s: %d ubigeos con nombres distintos se descartan: %s", ruta, len(dudosos), sorted(dudosos)[:10]
        )
    return indice


def _provincia_valida(codigo) -> str:
    """Codigo de 6 digitos de una provincia (DDPP00); falla con ErrorOnpe si el codigo es de otro nivel."""
    provincia = normalizar6(codigo)
    if nivel(provincia) != 2:
        raise ErrorOnpe(f"{provincia} no es una provincia (se esperaba un codigo DDPP00, p. ej. 140100)")
    return provincia


def _geojson_provincia(cliente: ClienteOnpe, provincia: str) -> dict:
    """GeoJSON oficial de ONPE de una provincia; falla con ErrorOnpe si ONPE no lo devuelve."""
    geo = cliente.geodatos("provincias", provincia)
    if not geo or "features" not in geo:
        raise ErrorOnpe(f"No se pudo obtener el GeoJSON de la provincia {provincia}")
    return geo


def descargar_geojson(cliente: ClienteOnpe, provincia: str, ruta: Path) -> dict:
    """Baja el GeoJSON de una provincia (una peticion), lo guarda en `ruta` de forma atomica y lo devuelve."""
    geo = _geojson_provincia(cliente, _provincia_valida(provincia))
    escribir_atomico(Path(ruta), json.dumps(geo, ensure_ascii=False))
    return geo


def _resolver_nombre(provincia: str, ub: str, props: list[dict], catalogo: dict[str, str]) -> tuple[str, str]:
    """Nombre de un distrito y de donde sale: 'geojson' o 'catalogo'. Nunca se adivina.

    Un unico nombre en el GeoJSON se usa tal cual. Sin nombre, o con el ID repetido, decide el catalogo; si no
    alcanza, queda 'SIN NOMBRE <ubigeo>' o 'A | B (AMBIGUO)' (siempre con fuente 'geojson')."""
    nombres = list(dict.fromkeys(p["DISTRITO"] for p in props))
    if len(nombres) == 1:
        return nombres[0], "geojson"
    oficial = catalogo.get(ub)
    if not nombres:
        if oficial:
            log.info("Provincia %s: %s sin nombre en el GeoJSON; se usa el catalogo: %s", provincia, ub, oficial)
            return oficial, "catalogo"
        log.warning("Provincia %s: el distrito %s no tiene nombre en el GeoJSON de ONPE", provincia, ub)
        return f"SIN NOMBRE {ub}", "geojson"
    coincide = next((n for n in nombres if oficial and clave_nombre(n) == clave_nombre(oficial)), None)
    if coincide:
        log.info("Provincia %s: ID %s repetido; el catalogo elige %s entre %s", provincia, ub, coincide, nombres)
        return coincide, "catalogo"
    log.warning(
        "Provincia %s: el ID %s aparece con varios nombres en el GeoJSON: %s (catalogo: %s)",
        provincia,
        ub,
        nombres,
        oficial,
    )
    return " | ".join(nombres) + " (AMBIGUO)", "geojson"


def cargar_distritos(
    cliente: ClienteOnpe, provincia: str = "140100", cache_dir: Path = DIR_UBIGEOS, refrescar: bool = False
) -> list[dict]:
    """Distritos de una provincia: union de los codigos de mapa-calor y los IDs del GeoJSON.

    Los nombres salen del GeoJSON. Sin nombre -> se busca en el catalogo estatico de ONPE (`v1.json` en
    cache_dir); ID repetido -> se acepta el nombre del catalogo solo si es uno de los del GeoJSON. Si el
    catalogo falta o no resuelve el caso, queda 'SIN NOMBRE <ubigeo>' o 'A | B (AMBIGUO)'. Nunca se adivina
    un nombre y cada fila declara su origen en `fuente_nombre` ('geojson' o 'catalogo').

    La tabla se guarda en cache_dir y la cache no caduca sola: con `refrescar=True` se ignora la cache,
    se vuelve a leer el GeoJSON de ONPE y se sobrescribe (util si ONPE corrige un nombre o un ID)."""
    provincia = _provincia_valida(provincia)
    cache = Path(cache_dir) / f"distritos_{provincia}.json"
    if cache.exists() and not refrescar:
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("Cache %s ilegible (%s); se vuelve a leer desde ONPE", cache, e)
    geo = _geojson_provincia(cliente, provincia)
    n1, n2 = provincia[:2] + "0000", provincia
    por_id = {}
    for f in geo["features"]:
        p = f["properties"]
        por_id.setdefault(normalizar6(p["ID"]), []).append(p)
    try:
        mc = cliente.mapa_calor(3, "ubigeo_nivel_02", nivel1=n1, nivel2=n2) or []
    except ErrorOnpe as e:
        log.warning("Provincia %s: no se pudo leer mapa-calor (%s); la lista usa solo el GeoJSON", provincia, e)
        mc = []
    codigos = sorted({normalizar6(r["ubigeoNivel03"]) for r in mc if r.get("ubigeoNivel03")} | set(por_id))
    base = geo["features"][0]["properties"]
    hay_defectuosos = any(len({p["DISTRITO"] for p in por_id.get(ub, [])}) != 1 for ub in codigos)
    catalogo = _indice_catalogo(cache_dir) if hay_defectuosos else {}  # solo se lee si hace falta
    filas = []
    for ub in codigos:
        props = por_id.get(ub, [])
        nombre, fuente = _resolver_nombre(provincia, ub, props, catalogo)
        ref = props[0] if props else base
        filas.append(
            {
                "ubigeo": ub,
                "distrito": nombre,
                "provincia": ref["PROVINCIA"],
                "departamento": ref["DEPARTAMEN"],
                "n1": n1,
                "n2": n2,
                "fuente_nombre": fuente,
            }
        )
    escribir_atomico(cache, json.dumps(filas, ensure_ascii=False, indent=1))
    return filas


def resolver_departamento(texto) -> str:
    """'Cusco', 'La Libertad' / 'la_libertad', '07' o '070000' -> codigo ONPE de 6 digitos ('070000').

    Los codigos son los de ONPE (Cusco 070000, Lima 140000), no los de INEI. Un codigo que no sea de
    departamento (p. ej. una provincia, 070100) o un nombre desconocido falla: no se adivina."""
    t = str(texto).strip()
    if re.fullmatch(r"\d+(\.0)?", t):
        digitos = t.split(".")[0]
        try:
            cod = digitos.zfill(2) + "0000" if len(digitos) <= 2 else normalizar6(digitos)
        except ValueError:  # mas de 6 digitos: no es un codigo de ubigeo
            cod = None
        if cod in ONPE_DEPARTAMENTOS:
            return cod
    else:
        por_nombre = {clave_nombre(n): c for c, n in ONPE_DEPARTAMENTOS.items()}
        cod = por_nombre.get(clave_nombre(t.replace("_", " ")))
        if cod:
            return cod
    raise ErrorOnpe(
        f"{texto!r} no es un departamento de ONPE. Validos: "
        + ", ".join(f"{n} ({c})" for c, n in sorted(ONPE_DEPARTAMENTOS.items(), key=lambda x: x[1]))
    )


def cargar_distritos_departamento(
    cliente: ClienteOnpe, departamento: str, cache_dir: Path = DIR_UBIGEOS, refrescar: bool = False
) -> list[dict]:
    """Distritos de TODAS las provincias de un departamento (las provincias salen de ubigeos-total).

    Cada provincia usa `cargar_distritos` (con su cache en `cache_dir`), asi que los nombres dudosos del
    GeoJSON se marcan igual que alli. Costo: 1 peticion + 2 por provincia que no este en cache."""
    dep = resolver_departamento(departamento)
    filas = cliente.participacion_ubigeos_total("ubigeo_nivel_01", nivel1=dep) or []
    todas = {normalizar6(r["ubigeoNivel02"]) for r in filas if r.get("ubigeoNivel02")}
    provincias = sorted(p for p in todas if p[:2] == dep[:2])
    if todas - set(provincias):
        log.warning(
            "Departamento %s: ONPE devolvio provincias de otro departamento, se ignoran: %s",
            dep,
            sorted(todas - set(provincias)),
        )
    if not provincias:
        raise ErrorOnpe(f"ONPE no devolvio provincias para el departamento {dep} ({ONPE_DEPARTAMENTOS[dep]})")
    log.info("Departamento %s (%s): %d provincias", dep, ONPE_DEPARTAMENTOS[dep], len(provincias))
    distritos: list[dict] = []
    for prov in provincias:
        distritos.extend(cargar_distritos(cliente, prov, cache_dir, refrescar))
    return distritos


def filtrar_por_nombre(filas: Iterable[dict], nombres: Iterable[str] | None) -> list[dict]:
    """Filtra por nombre de distrito (sin tildes ni mayusculas). Falla si algun nombre no existe."""
    filas = list(filas)
    if not nombres:
        return filas
    indice = {clave_nombre(r["distrito"]): r for r in filas}
    elegidos, faltan = [], []
    for n in nombres:
        r = indice.get(clave_nombre(n.replace("_", " ")))
        (elegidos if r else faltan).append(r or n)
    if faltan:
        raise ErrorOnpe(f"Distritos no encontrados en la provincia: {faltan}. Disponibles: {sorted(indice)}")
    return elegidos
