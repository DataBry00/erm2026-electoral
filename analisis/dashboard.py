"""Analisis 4 (dashboard) - Pagina interactiva del conteo de las ERM2026: avance, participacion, mapa y tarjetas.

Uso (desde la carpeta del proyecto, con el venv activo):
    python analisis/dashboard.py                    # escribe analisis/salidas/04_dashboard.html
    python analisis/dashboard.py --salida otra/carpeta
    python analisis/dashboard.py --salida docs --nombre index.html   # pagina para GitHub Pages (carpeta docs)

Que genera: UN archivo HTML autocontenido (sin red, sin tipografias ni mapas externos) que se abre con doble clic en el
navegador y se puede publicar tal cual (por ejemplo, con GitHub Pages). Tiene tema claro y oscuro, y estas secciones:
  * Estado del conteo: actas contabilizadas, enviadas al JEE y pendientes por cargo (el cargo provincial coincide con
    la cabecera de ONPE: 89.935 actas) y participacion ciudadana (data/participacion, ver erm2026.participacion).
  * Hallazgos clave: partido que lidera mas circunscripciones, eleccion mas renida, victoria mas holgada, blancos y
    nulos, actas en el JEE y primeros lugares bajo el 30 %. No hay proyecciones: solo lo que falta por contar.
  * Mapa nacional (geografico o cartograma) que se pinta por primer lugar, participacion o actas en el JEE; clic en una
    region para ver sus provincias (Lima Metropolitana: sus distritos) y filtrar las tarjetas; panel con el % de votos
    frente al % de circunscripciones que lidera cada partido.
  * Explorador de tarjetas por circunscripcion: gobernador regional (umbral del 30 %), alcalde provincial y alcalde
    distrital, con buscador, orden, expediente y descarga CSV y JSON.

Reglas de honestidad de los datos (las mismas que mapa_nacional.py):
  * Son resultados PARCIALES: el ultimo snapshot de cada distrito. El conteo y la participacion llevan cada uno su
    propio corte y la pagina lo dice; no se mezclan sin avisar. No hay datos de escanos ni de regidores.
  * Los votos se reutilizan de mapa_nacional.py (resumen_region, paleta de partidos): el dashboard y el mapa estatico
    dicen lo mismo. Las provincias del mapa suman los votos regionales de sus distritos; Lima (region) no incluye la
    provincia de Lima; Lima Metropolitana usa el voto para alcalde provincial.
  * Blancos y nulos = votos emitidos - votos validos de los totales de ONPE de cada distrito.
  * Los poligonos se simplifican (provincias unos 200 m, distritos de Lima unos 50 m): sirven para ver, no para medir.

La interfaz (HTML, CSS y JavaScript) vive en analisis/plantilla_dashboard.html; este script solo calcula los datos.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import mapa_nacional
from construir_mapa_base import poligonos
from shapely import make_valid, set_precision
from shapely.geometry import shape

from erm2026 import participacion
from erm2026.cliente_onpe import ErrorOnpe
from erm2026.constantes import CARGOS, DIR_SALIDAS
from erm2026.snapshots import leer_snapshots
from erm2026.ubigeos import normalizar6

PLANTILLA = Path(__file__).with_name("plantilla_dashboard.html")
SALIDA = f"{mapa_nacional.PREFIJO}dashboard.html"
MARCADOR = "__DATOS__"
ESQUEMA = 2
TOP = 5  # organizaciones que se listan por circunscripcion; el resto va agrupado en "otras"
TOL_PROVINCIA = 0.002  # grados (unos 200 m)
TOL_DISTRITO = 0.0005  # grados (unos 50 m): los distritos de Lima son pequenos
UMBRAL_CHICO = 1.0  # grados: una region cuyo lado mayor es menor a esto recibe un halo para poder apuntarla
ETIQUETAS_CARGO = {
    "provincial": "Alcalde provincial",
    "regional": "Gobernador regional",
    "consejero": "Consejero regional",
    "distrital": "Alcalde distrital",
}
NIVELES = {"R": "regional", "P": "provincial", "D": "distrital"}  # nivel de una tarjeta -> cargo


# --------------------------------------------------------------------------- geometria


def simplificar(geometria: dict, tolerancia: float, decimales: int):
    """Poligono valido, simplificado y redondeado a `decimales` (misma receta que construir_mapa_base.py)."""
    g = poligonos(make_valid(shape(geometria)))
    simple = g.simplify(tolerancia, preserve_topology=False)
    return poligonos(make_valid(set_precision(simple, 10**-decimales)))


def anillos(g, decimales: int) -> list:
    """Geometria -> lista de poligonos; cada uno, una lista de anillos planos [lon, lat, lon, lat, ...]."""
    if g.is_empty:
        return []
    partes = [g] if g.geom_type == "Polygon" else list(g.geoms)
    return [
        [[round(c, decimales) for xy in anillo.coords for c in xy[:2]] for anillo in (p.exterior, *p.interiors)]
        for p in partes
    ]


# --------------------------------------------------------------------------- datos de una unidad


def ultimos(directorio: Path, cargos=CARGOS) -> dict[tuple[str, str], dict]:
    """Ultimo snapshot de cada (cargo, distrito) para los cargos pedidos."""
    mejores: dict[tuple[str, str], tuple[tuple[str, str], dict]] = {}
    for cargo in cargos:
        for _, snap in leer_snapshots(directorio, cargo):
            meta = snap["meta"]
            clave = (cargo, str(meta["ubigeo"]))
            marca = (meta["fecha_actualizacion"], meta.get("capturado_en", ""))
            if clave not in mejores or marca > mejores[clave][0]:
                mejores[clave] = (marca, snap)
    return {clave: snap for clave, (_, snap) in mejores.items()}


def actas(snaps: list[dict]) -> dict | None:
    """Actas de un grupo de distritos: totales (t), contabilizadas (c), enviadas al JEE (j) y pendientes (p)."""
    totales = [s.get("totales", {}) for s in snaps]
    total = sum(int(t.get("totalActas") or 0) for t in totales)
    if not total:
        return None
    return {
        "t": total,
        "c": sum(int(t.get("contabilizadas") or 0) for t in totales),
        "j": sum(int(t.get("enviadasJee") or 0) for t in totales),
        "p": sum(int(t.get("pendientesJee") or 0) for t in totales),
    }


def es_registro_nulo(snap: dict | None) -> bool:
    """True si ONPE publica a todos los electores como votos nulos (100 % de actas, 0 validos): no es una votacion real."""
    t = (snap or {}).get("totales", {})
    emitidos = int(t.get("totalVotosEmitidos") or 0)
    if not emitidos or int(t.get("totalVotosValidos") or 0) or float(t.get("actasContabilizadas") or 0) < 100:
        return False
    ps = snap.get("participantes") or []
    return (
        bool(ps)
        and ps[0].get("nombreAgrupacionPolitica") == "VOTOS NULOS"
        and int(ps[0].get("totalVotosValidos") or 0) == emitidos
    )


def votos_emitidos(snaps: list[dict]) -> tuple[int, float | None]:
    """(votos emitidos, % de blancos y nulos) de un grupo de distritos; el % es None si faltan los totales."""
    emitidos = validos = 0
    for s in snaps:
        if es_registro_nulo(s):
            continue
        t = s.get("totales", {})
        emitidos += int(t.get("totalVotosEmitidos") or 0)
        validos += int(t.get("totalVotosValidos") or 0)
    if not emitidos or not validos or validos > emitidos:
        return emitidos, None
    return emitidos, round(100 * (emitidos - validos) / emitidos, 2)


def ficha(res: dict | None) -> dict | None:
    """Resumen de votos de una unidad: las TOP primeras organizaciones, el resto agrupado, ventaja y actas."""
    if not res:
        return None
    ranking = res["ranking"]
    top = []
    for fila in ranking[:TOP]:
        corto, color = mapa_nacional.estilo_partido(fila["agrupacion"])
        top.append({"p": corto, "c": color, "pct": round(fila["pct"], 2), "v": fila["votos"]})
    resto = ranking[TOP:]
    otros = {"pct": round(sum(f["pct"] for f in resto), 2), "v": sum(f["votos"] for f in resto)} if resto else None
    margen = ranking[0]["pct"] - ranking[1]["pct"] if len(ranking) > 1 else ranking[0]["pct"]
    total = res["actas_totales"]
    return {
        "top": top,
        "otros": otros,
        "margen": round(margen, 2),
        "votos": res["votos_validos"],
        "actas": round(100 * res["actas_contabilizadas"] / total, 2) if total else None,
        "cerrado": margen < mapa_nacional.UMBRAL_CERRADO_PP,
    }


def ficha_participacion(u: dict | None) -> dict | None:
    """Participacion de una unidad con cantidades (e: electores, a: asistentes, x: ausentes) y porcentaje."""
    if not u:
        return None
    return {"e": u["electores"], "a": u["asistentes"], "x": u["ausentes"], "pct": u["pct_asistentes"]}


def participacion_distrito(snap: dict | None) -> dict | None:
    """De un distrito solo hay el porcentaje de participacion que publican sus actas, sin cantidades."""
    if es_registro_nulo(snap):
        return None
    pct = (snap or {}).get("totales", {}).get("participacionCiudadana")
    return {"e": None, "a": None, "x": None, "pct": float(pct)} if isinstance(pct, int | float) else None


def unidad(
    codigo: str,
    nombre: str,
    g,
    decimales: int,
    res: dict | None,
    detalle: str | None = None,
    cargo: str | None = None,
    part: dict | None = None,
    act: dict | None = None,
    snaps: list[dict] | None = None,
    abrev: str | None = None,
) -> dict:
    """Unidad del mapa (region, provincia o distrito): geometria, votos, participacion, actas y blancos y nulos."""
    minx, miny, maxx, maxy = g.bounds
    emitidos, bn = votos_emitidos(snaps) if snaps else (0, None)
    return {
        "i": codigo,
        "n": nombre,
        "ab": abrev,
        "c": cargo,
        "g": anillos(g, decimales),
        "f": ficha(res),
        "p": part,
        "a": act,
        "em": emitidos or None,
        "bn": bn,
        "nr": bool(snaps) and all(es_registro_nulo(x) for x in snaps),
        "d": detalle,
        "s": False,
        "chico": max(maxx - minx, maxy - miny) < UMBRAL_CHICO,
    }


def grupos_por_provincia(snapshots: dict[tuple[str, str], dict]) -> dict[str, list[dict]]:
    """Snapshots del cargo regional agrupados por provincia (DDPP00). La provincia de Lima no elige gobernador."""
    grupos: dict[str, list[dict]] = defaultdict(list)
    for (cargo, ubigeo), snap in snapshots.items():
        if cargo == "regional" and ubigeo[:4] != mapa_nacional.LIMA_METROPOLITANA[:4]:
            grupos[ubigeo[:4] + "00"].append(snap)
    return grupos


def grupos_por_region(snapshots: dict[tuple[str, str], dict]) -> dict[str, list[dict]]:
    grupos: dict[str, list[dict]] = defaultdict(list)
    for (cargo, ubigeo), snap in snapshots.items():
        region = mapa_nacional.region_de(cargo, ubigeo)
        if region:
            grupos[region].append(snap)
    return grupos


def detalle_provincias(codigo: str, nombre: str, geo: dict, grupos: dict, part_provincias: dict) -> dict | None:
    unidades = []
    for f in geo.get("features", []):
        if not f.get("geometry") or "ID" not in f.get("properties", {}):
            continue
        pid = normalizar6(f["properties"]["ID"])
        if codigo == mapa_nacional.LIMA_REGION and pid[:4] == mapa_nacional.LIMA_METROPOLITANA[:4]:
            continue  # la provincia de Lima no elige gobernador: no forma parte de Lima (region)
        g = simplificar(f["geometry"], TOL_PROVINCIA, 3)
        if g.is_empty:
            continue
        nom = mapa_nacional.titulo(str(f["properties"].get("PROVINCIA") or pid))
        snaps = grupos.get(pid, [])
        part = ficha_participacion(part_provincias.get(pid))
        res = mapa_nacional.resumen_region(snaps)
        unidades.append(unidad(pid, nom, g, 3, res, None, None, part, actas(snaps), snaps))
    if len(unidades) < 2:
        return None
    nota = " (sin la provincia de Lima)" if codigo == mapa_nacional.LIMA_REGION else ""
    return {"n": nombre, "sub": f"Provincias · gobernador regional{nota}", "unidad": "provincias", "unidades": unidades}


def detalle_distritos_lima(nombre: str, geo: dict, snapshots: dict[tuple[str, str], dict]) -> dict | None:
    unidades = []
    for f in geo.get("features", []):
        if not f.get("geometry") or "ID" not in f.get("properties", {}):
            continue
        did = normalizar6(f["properties"]["ID"])
        g = simplificar(f["geometry"], TOL_DISTRITO, 4)
        if g.is_empty:
            continue
        snap = snapshots.get(("provincial", did))
        res = mapa_nacional.resumen_region([snap]) if snap else None
        nom = mapa_nacional.titulo(str(f["properties"].get("DISTRITO") or did))
        part = participacion_distrito(snap)
        unidades.append(
            unidad(did, nom, g, 4, res, None, None, part, actas([snap]) if snap else None, [snap] if snap else None)
        )
    if len(unidades) < 2:
        return None
    return {"n": nombre, "sub": "Distritos · alcalde provincial", "unidad": "distritos", "unidades": unidades}


# --------------------------------------------------------------------------- tarjetas por circunscripcion


def region_de_ubigeo(ubigeo: str) -> str:
    """Region del mapa a la que pertenece un distrito, sea cual sea el cargo: Lima Metropolitana o su departamento."""
    if ubigeo[:4] == mapa_nacional.LIMA_METROPOLITANA[:4]:
        return mapa_nacional.LIMA_METROPOLITANA
    return ubigeo[:2] + "0000"


def n_registros_nulos(snaps: list[dict]) -> int:
    """Cuantos snapshots son registros todo nulos (se excluyen del resultado de la tarjeta)."""
    return sum(1 for x in snaps if es_registro_nulo(x))


def tarjeta(nivel: str, codigo: str, nombre: str, region: str, nombre_region: str, snaps: list[dict], part, **extra):
    """Tarjeta de una circunscripcion (R regional, P provincial, D distrital); None si aun no tiene votos."""
    res = mapa_nacional.resumen_region(snaps)
    if not res:
        return None
    emitidos, bn = votos_emitidos(snaps)
    return {
        "id": f"{nivel}{codigo}",
        "nv": nivel,
        "reg": region,
        "r": nombre_region,
        "n": nombre,
        "f": ficha(res),
        "a": actas(snaps),
        "p": part,
        "em": emitidos or None,
        "bn": bn,
        "nr": all(es_registro_nulo(x) for x in snaps),
        "ex": n_registros_nulos(snaps),
        "dist": len(snaps),
        "s": nivel == "R" and bool(mapa_nacional.va_a_segunda_eleccion(region, res)),
        "prov": None,
        "dis": None,
        **extra,
    }


def tarjetas(base: dict, snapshots: dict[tuple[str, str], dict], part: dict | None) -> list[dict]:
    """Una tarjeta por gobernador regional, alcalde provincial y alcalde distrital con votos, en orden estable."""
    orden = {f["properties"]["codigo"]: i for i, f in enumerate(base["features"])}
    nombres = {f["properties"]["codigo"]: f["properties"]["nombre"] for f in base["features"]}
    part_regiones = participacion.regiones(part) if part else {}
    part_provincias = part["provincias"] if part else {}
    regionales: dict[str, list[dict]] = defaultdict(list)
    provinciales: dict[str, list[dict]] = defaultdict(list)
    distritales: list[tuple[str, dict]] = []
    for (cargo, ubigeo), snap in snapshots.items():
        if cargo == "regional" and ubigeo[:4] != mapa_nacional.LIMA_METROPOLITANA[:4]:
            regionales[ubigeo[:2] + "0000"].append(snap)
        elif cargo == "provincial":
            provinciales[ubigeo[:4] + "00"].append(snap)
        elif cargo == "distrital":
            distritales.append((ubigeo, snap))

    salida = []
    for reg, snaps in regionales.items():
        nombre = nombres.get(reg, reg)
        salida.append(tarjeta("R", reg, nombre, reg, nombre, snaps, ficha_participacion(part_regiones.get(reg))))
    for prov, snaps in provinciales.items():
        reg = region_de_ubigeo(prov)
        nombre = mapa_nacional.titulo(str(snaps[0]["meta"].get("provincia") or prov))
        part_p = ficha_participacion(part_provincias.get(prov))
        salida.append(tarjeta("P", prov, nombre, reg, nombres.get(reg, reg), snaps, part_p, prov=prov))
    for ubigeo, snap in distritales:
        reg, prov = region_de_ubigeo(ubigeo), ubigeo[:4] + "00"
        nombre = mapa_nacional.titulo(str(snap["meta"].get("distrito") or ubigeo))
        part_d = participacion_distrito(snap)
        salida.append(tarjeta("D", ubigeo, nombre, reg, nombres.get(reg, reg), [snap], part_d, prov=prov, dis=ubigeo))
    salida = [t for t in salida if t]
    rango = {"R": 0, "P": 1, "D": 2}
    salida.sort(key=lambda t: (rango[t["nv"]], orden.get(t["reg"], 999), t["prov"] or "", t["n"]))
    return salida


# --------------------------------------------------------------------------- textos y bloques


def fecha_texto(iso: str | None) -> str:
    if not iso:
        return "sin corte"
    return f"{datetime.fromisoformat(iso.replace('Z', '+00:00')):%d/%m/%Y %H:%M} UTC"


def avance(snapshots: dict[tuple[str, str], dict]) -> dict[str, dict]:
    """Actas por cargo en todo el pais (ultimo snapshot de cada distrito)."""
    salida = {}
    for cargo in CARGOS:
        snaps = [s for (c, _), s in snapshots.items() if c == cargo]
        total = actas(snaps)
        if total:
            corte = max(s["meta"]["fecha_actualizacion"] for s in snaps)
            salida[cargo] = {**total, "distritos": len(snaps), "corte": corte, "corte_texto": fecha_texto(corte)}
    return salida


def aviso_registros_nulos(snapshots: dict[tuple[str, str], dict]) -> str | None:
    """Aviso con los distritos cuyo ultimo registro es todo nulo, con sus cargos; None si no hay ninguno."""
    por_distrito: dict[str, dict] = {}
    for (cargo, ubigeo), snap in snapshots.items():
        if not es_registro_nulo(snap):
            continue
        meta = snap.get("meta", {})
        d = por_distrito.setdefault(
            ubigeo,
            {
                "n": mapa_nacional.titulo(str(meta.get("distrito") or ubigeo)),
                "p": mapa_nacional.titulo(str(meta.get("provincia") or "")),
                "d": mapa_nacional.titulo(str(meta.get("departamento") or "")),
                "cargos": [],
            },
        )
        d["cargos"].append(ETIQUETAS_CARGO.get(cargo, cargo))
    if not por_distrito:
        return None
    partes = [
        f"{d['n']} ({d['p']}, {d['d']}): {', '.join(sorted(d['cargos']))}"
        for _, d in sorted(por_distrito.items(), key=lambda kv: (kv[1]["d"], kv[1]["p"], kv[1]["n"]))
    ]
    return (
        "ONPE publica con todos los votos como nulos y sin votos validos (no se cuentan en los totales): "
        + "; ".join(partes)
        + "."
    )


def bloque_participacion(datos: dict | None) -> dict | None:
    if not datos:
        return None
    n = datos["nacional"]
    return {
        **n,
        "captura": datos["capturado_en"],
        "captura_texto": fecha_texto(datos["capturado_en"]),
        "verificada": bool(datos["verificacion"]["ok"]),
        "alcance": datos["alcance"],
        "avisos": datos.get("avisos", []),
    }


def ficha_historial(historial: dict | None, codigo: str) -> dict | None:
    """Resumen de la primera eleccion de una region, para mostrarlo junto a la segunda; None si no hay historial."""
    reg = (historial or {}).get("regiones", {}).get(codigo)
    f = ficha(reg) if reg else None
    if not f:
        return None
    return {"f": f, "corte": fecha_texto(reg.get("corte")), "va": bool(reg.get("va_a_segunda"))}


def con_historial(lista: list[dict], historial: dict | None) -> list[dict]:
    """Agrega a las tarjetas regionales el resumen de la primera eleccion."""
    for t in lista:
        h = ficha_historial(historial, t["reg"]) if t["nv"] == "R" else None
        if h:
            t["h"] = h
    return lista


def construir(
    base: dict,
    snapshots: dict[tuple[str, str], dict],
    geo_deptos: dict[str, dict],
    geo_lima: dict | None,
    part: dict | None = None,
    ahora: datetime | None = None,
    historial: dict | None = None,
) -> dict:
    """Datos de la pagina: mapa nacional, detalle por region, tarjetas, avance y participacion. No toca el disco."""
    resultados = mapa_nacional.resultados_por_region(base, snapshots)
    grupos_prov = grupos_por_provincia(snapshots)
    grupos_reg = grupos_por_region(snapshots)
    part_regiones = participacion.regiones(part) if part else {}
    part_provincias = part["provincias"] if part else {}

    detalles: dict[str, dict] = {}
    for f in base["features"]:
        codigo, nombre = f["properties"]["codigo"], f["properties"]["nombre"]
        if codigo == mapa_nacional.LIMA_METROPOLITANA:
            det = detalle_distritos_lima(nombre, geo_lima, snapshots) if geo_lima else None
        elif codigo in geo_deptos:
            det = detalle_provincias(codigo, nombre, geo_deptos[codigo], grupos_prov, part_provincias)
        else:
            det = None
        if det:
            detalles[codigo] = det

    unidades = []
    for f in base["features"]:
        codigo, res = f["properties"]["codigo"], resultados.get(f["properties"]["codigo"])
        snaps = grupos_reg.get(codigo, [])
        cargo = "Alcalde provincial" if codigo == mapa_nacional.LIMA_METROPOLITANA else "Gobernador regional"
        u = unidad(
            codigo,
            f["properties"]["nombre"],
            shape(f["geometry"]),
            3,
            res,
            codigo if codigo in detalles else None,
            cargo,
            ficha_participacion(part_regiones.get(codigo)),
            actas(snaps),
            snaps,
            f["properties"].get("abrev"),
        )
        u["s"] = bool(res) and mapa_nacional.va_a_segunda_eleccion(codigo, res)
        h = ficha_historial(historial, codigo)
        if h:
            u["h"] = h
        unidades.append(u)

    cortes = [r["corte_max"] for r in resultados.values() if r]
    corte = max(cortes) if cortes else None
    avances = avance(snapshots)
    avisos = []
    for cargo, a in avances.items():
        if a["c"] + a["j"] + a["p"] != a["t"]:
            avisos.append(f"{ETIQUETAS_CARGO[cargo]}: contabilizadas, JEE y pendientes no suman el total de actas.")
    nulos = aviso_registros_nulos(snapshots)
    if nulos:
        avisos.append(nulos)
    bloque = bloque_participacion(part)
    if bloque and not bloque["verificada"]:
        avisos.append("La participacion descargada no coincide con los totales de ONPE (ver verificacion).")
    if bloque and bloque["alcance"] != "completo":
        avisos.append("La participacion solo incluye departamentos: las provincias salen sin participacion.")
    return {
        "esquema": ESQUEMA,
        "meta": {
            "proceso": "ERM2026",
            "repo": mapa_nacional.REPO,
            "generado": (ahora or datetime.now().astimezone()).isoformat(timespec="seconds"),
            "corte_conteo": corte,
            "corte_conteo_texto": fecha_texto(corte),
            "sin_datos": mapa_nacional.SIN_DATOS,
            "otros": mapa_nacional.OTROS,
            "avisos": avisos,
            "modo": "segunda" if historial else None,
            "historial": {"eleccion": historial.get("eleccion"), "generado": historial.get("generado")}
            if historial
            else None,
        },
        "cargos": [{"k": c, "n": ETIQUETAS_CARGO[c]} for c in CARGOS if not historial or c in avances],
        "avance": avances,
        "participacion": bloque,
        "nacional": {"n": "Perú", "sub": "Primer lugar por región", "unidades": unidades},
        "detalle": detalles,
        "tarjetas": con_historial(tarjetas(base, snapshots, part), historial),
    }


# --------------------------------------------------------------------------- salida


# Textos fijos de la cabecera: se pueden cambiar por pagina (p. ej. la segunda eleccion regional).
EYEBROW_BASE = "Especial electoral · Elecciones Regionales y Municipales 2026"
TITULO_BASE = "Mapa nacional y resultados del conteo regional y municipal"
NOTA_BASE = "Son resultados parciales de ONPE, no oficiales."
LEAD_META = '<div class="lead-meta">'
ESTILO_ENLACE = "color:inherit;font-weight:600;text-decoration:underline"


def aplicar_textos(plantilla: str, meta: dict) -> str:
    """Cambia eyebrow, titulo y nota de la cabecera si meta los trae; sin ellos deja la plantilla igual."""
    from html import escape

    for base, nuevo in ((EYEBROW_BASE, meta.get("eyebrow")), (TITULO_BASE, meta.get("titulo"))):
        if nuevo:
            if plantilla.count(base) != 1:
                raise ValueError(f"la plantilla debe contener {base!r} exactamente una vez")
            plantilla = plantilla.replace(base, escape(nuevo))
    if meta.get("nota"):
        if plantilla.count(NOTA_BASE) != 1:
            raise ValueError(f"la plantilla debe contener {NOTA_BASE!r} exactamente una vez")
        plantilla = plantilla.replace(NOTA_BASE, NOTA_BASE + " " + escape(meta["nota"]))
    if meta.get("enlace_texto") and meta.get("enlace_url"):
        url = str(meta["enlace_url"]).strip()
        if url.lower().startswith(("javascript:", "data:", "vbscript:")):
            raise ValueError("enlace_url no puede usar un esquema ejecutable")
        if plantilla.count(LEAD_META) != 1:
            raise ValueError(f"la plantilla debe contener {LEAD_META!r} exactamente una vez")
        enlace = (
            f'<p class="lead-copy"><a href="{escape(url)}" style="{ESTILO_ENLACE}">'
            f"{escape(meta['enlace_texto'])} &rarr;</a></p>\n      "
        )
        plantilla = plantilla.replace(LEAD_META, enlace + LEAD_META)
    return plantilla


def escribir_html(datos: dict, ruta: Path) -> None:
    plantilla = PLANTILLA.read_text(encoding="utf-8")
    if plantilla.count(MARCADOR) != 1:
        raise ValueError(f"la plantilla debe contener {MARCADOR} exactamente una vez")
    carga = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    plantilla = aplicar_textos(plantilla, datos.get("meta", {}))
    ruta.write_text(plantilla.replace(MARCADOR, carga), encoding="utf-8")


def leer_json(ruta: Path) -> dict | None:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def elegir_participacion(data_dir: Path) -> tuple[dict | None, str | None]:
    """(datos, aviso): el archivo mas reciente con provincias; si no hay, el mas reciente de cualquier alcance."""
    elegido = None
    for ruta in reversed(participacion.archivos(data_dir)):
        try:
            datos = participacion.cargar(ruta)
        except (ErrorOnpe, OSError, ValueError):
            continue
        if datos.get("alcance") == "completo":
            return datos, None
        elegido = elegido or datos
    if elegido:
        return (
            elegido,
            "La participacion mas reciente es solo de departamentos; ejecuta erm2026.participacion completo.",
        )
    return None, "No hay participacion en data/participacion: ejecuta python -m erm2026.participacion."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Dashboard interactivo del conteo de las ERM2026.")
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--geojson", default=None, help="por defecto <data-dir>/geo/peru_base.geojson")
    ap.add_argument("--salida", type=Path, default=DIR_SALIDAS, help="carpeta donde escribe el HTML")
    ap.add_argument("--nombre", default=SALIDA, help=f"nombre del archivo HTML (por defecto {SALIDA})")
    ap.add_argument("--eyebrow", default=None, help="texto sobre el titulo (por defecto el de la primera eleccion)")
    ap.add_argument("--titulo", default=None, help="titulo de la pagina (por defecto el de la primera eleccion)")
    ap.add_argument("--nota", default=None, help="frase que se anade al texto de la cabecera")
    ap.add_argument("--enlace-texto", default=None, help="texto de un enlace en la cabecera")
    ap.add_argument("--enlace-url", default=None, help="direccion del enlace (ruta relativa o https)")
    ap.add_argument(
        "--historial",
        default=None,
        help="JSON con el resumen de la primera eleccion por region (analisis/resumen_primera_eleccion.py)",
    )
    args = ap.parse_args(argv)
    if bool(args.enlace_texto) != bool(args.enlace_url):
        ap.error("--enlace-texto y --enlace-url van juntos")

    data_dir = Path(args.data_dir)
    geo_dir = data_dir / "geo"
    ruta_base = Path(args.geojson) if args.geojson else geo_dir / "peru_base.geojson"
    base = leer_json(ruta_base)
    if base is None:
        print(f"No existe el mapa base {ruta_base}. Para generarlo: python analisis/construir_mapa_base.py")
        return 2
    snapshots = ultimos(data_dir / "snapshots")
    if not any(mapa_nacional.resultados_por_region(base, snapshots).values()):
        print(f"No hay snapshots regionales ni provinciales con votos en {data_dir / 'snapshots'}.")
        return 1

    geo_deptos = {}
    for f in base["features"]:
        codigo = f["properties"]["codigo"]
        if f["properties"].get("tipo") == "departamento":
            geo = leer_json(geo_dir / f"departamento_{codigo}.geojson")
            if geo:
                geo_deptos[codigo] = geo
    geo_lima = leer_json(geo_dir / f"provincia_{mapa_nacional.LIMA_METROPOLITANA}.geojson")
    part, aviso_part = elegir_participacion(data_dir)

    historial = None
    if args.historial:
        historial = leer_json(Path(args.historial))
        if not historial or "regiones" not in historial:
            print(f"No se pudo leer el historial {args.historial}.")
            return 2
    datos = construir(base, snapshots, geo_deptos, geo_lima, part, historial=historial)
    for clave in ("eyebrow", "titulo", "nota", "enlace_texto", "enlace_url"):
        if getattr(args, clave):
            datos["meta"][clave] = getattr(args, clave)
    ruta = args.salida / args.nombre
    escribir_html(datos, ruta)
    meta = datos["meta"]
    print(
        f"Regiones: {len(datos['nacional']['unidades'])} | con detalle: {len(datos['detalle'])} | "
        f"conteo al {meta['corte_conteo_texto']}"
    )
    por_nivel = {n: sum(1 for t in datos["tarjetas"] if t["nv"] == n) for n in NIVELES}
    print(f"Tarjetas: {por_nivel['R']} regionales, {por_nivel['P']} provinciales, {por_nivel['D']} distritales")
    for cargo, a in datos["avance"].items():
        print(
            f"  {ETIQUETAS_CARGO[cargo]:<20} {a['t']:>7,} actas | JEE {a['j']:>4} | pendientes {a['p']:>4} | {a['corte_texto']}"
        )
    if historial:
        con_h = [u for u in datos["nacional"]["unidades"] if u.get("h")]
        fueron = sum(1 for u in con_h if u["h"]["va"])
        print(f"Historial de la primera eleccion: {len(con_h)} regiones ({fueron} fueron a segunda eleccion)")
    p = datos["participacion"]
    print(f"Participacion: {p['pct_asistentes']} % ({p['captura_texto']})" if p else "Participacion: sin datos")
    for texto in ([aviso_part] if aviso_part else []) + meta["avisos"]:
        print("AVISO:", texto)
    sin_detalle = [
        f["properties"]["nombre"] for f in base["features"] if f["properties"]["codigo"] not in datos["detalle"]
    ]
    if sin_detalle:
        print("Sin detalle (una sola subdivision o faltan GeoJSON en data/geo):", ", ".join(sin_detalle))
    print(f"Escrito: {ruta} ({ruta.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
