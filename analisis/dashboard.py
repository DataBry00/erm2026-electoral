"""Analisis 4 (dashboard) - Pagina interactiva del conteo de las ERM2026: avance, participacion, mapa y detalle.

Uso (desde la carpeta del proyecto, con el venv activo):
    python analisis/dashboard.py                    # escribe analisis/salidas/04_dashboard.html
    python analisis/dashboard.py --salida otra/carpeta

Que genera: UN archivo HTML autocontenido (sin red ni librerias) que se abre con doble clic en el navegador y se puede
publicar tal cual (por ejemplo, con GitHub Pages). Tiene tema oscuro y claro, y estas secciones:
  * Avance del conteo por cargo: actas contabilizadas, enviadas al JEE y pendientes (el cargo provincial coincide con la
    cabecera de ONPE: 89.935 actas).
  * Participacion ciudadana: electores habiles, asistentes y ausentes (data/participacion, ver erm2026.participacion).
  * Resumen: partidos que lideran mas regiones, resultados ajustados, primer lugar bajo el 30 % y donde quedan actas en
    el JEE. No hay proyecciones: solo lo que falta por contar.
  * Explorador: mapa que se pinta por primer lugar, participacion o actas en el JEE; tarjeta al pasar el mouse; clic en
    una region para ver sus provincias (Lima Metropolitana: sus distritos); lista ordenable con buscador y descarga CSV.
  * Acerca de los datos: fuentes, cortes, metodologia y limitaciones.

Reglas de honestidad de los datos (las mismas que mapa_nacional.py):
  * Son resultados PARCIALES: el ultimo snapshot de cada distrito. El conteo y la participacion llevan cada uno su
    propio corte y la pagina lo dice; no se mezclan sin avisar.
  * Los votos se reutilizan de mapa_nacional.py (resumen_region, paleta de partidos): el dashboard y el mapa estatico
    dicen lo mismo. Las provincias suman los votos regionales de sus distritos; Lima (region) no incluye la provincia de
    Lima; Lima Metropolitana usa el voto para alcalde provincial.
  * La participacion sale de data/participacion (ONPE, con su verificacion). Si falta, la pagina lo avisa.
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
ESQUEMA = 1
TOL_PROVINCIA = 0.002  # grados (unos 200 m)
TOL_DISTRITO = 0.0005  # grados (unos 50 m): los distritos de Lima son pequenos
UMBRAL_CHICO = 1.0  # grados: una region cuyo lado mayor es menor a esto recibe un halo para poder apuntarla
ETIQUETAS_CARGO = {
    "provincial": "Alcalde provincial",
    "regional": "Gobernador regional",
    "consejero": "Consejero regional",
    "distrital": "Alcalde distrital",
}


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


def ficha(res: dict | None) -> dict | None:
    """Resumen de votos de una unidad: tres primeros, ventaja y actas contabilizadas. None si no hay votos."""
    if not res:
        return None
    ranking = res["ranking"]
    top = []
    for fila in ranking[:3]:
        corto, color = mapa_nacional.estilo_partido(fila["agrupacion"])
        top.append({"p": corto, "c": color, "pct": round(fila["pct"], 2)})
    margen = ranking[0]["pct"] - ranking[1]["pct"] if len(ranking) > 1 else ranking[0]["pct"]
    total = res["actas_totales"]
    return {
        "top": top,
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
) -> dict:
    minx, miny, maxx, maxy = g.bounds
    return {
        "i": codigo,
        "n": nombre,
        "c": cargo,
        "g": anillos(g, decimales),
        "f": ficha(res),
        "p": part,
        "a": act,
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
        unidades.append(unidad(pid, nom, g, 3, mapa_nacional.resumen_region(snaps), None, None, part, actas(snaps)))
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
        pct = (snap or {}).get("totales", {}).get("participacionCiudadana")
        part = {"e": None, "a": None, "x": None, "pct": float(pct)} if isinstance(pct, int | float) else None
        nom = mapa_nacional.titulo(str(f["properties"].get("DISTRITO") or did))
        unidades.append(unidad(did, nom, g, 4, res, None, None, part, actas([snap]) if snap else None))
    if len(unidades) < 2:
        return None
    return {"n": nombre, "sub": "Distritos · alcalde provincial", "unidad": "distritos", "unidades": unidades}


# --------------------------------------------------------------------------- resumen y textos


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


def resumen(unidades: list[dict]) -> dict:
    """Tarjetas del resumen general: partidos que lideran mas regiones, ajustados, bajo el 30 % y actas en el JEE."""
    lideres: dict[tuple[str, str], list[str]] = {}
    ajustadas = segunda = sin_datos = 0
    for u in unidades:
        f = u["f"]
        if not f:
            sin_datos += 1
            continue
        top = f["top"][0]
        nombre = "Otros partidos y movimientos" if top["c"] == mapa_nacional.OTROS else top["p"]
        lideres.setdefault((nombre, top["c"]), []).append(u["n"])
        ajustadas += f["cerrado"]
        segunda += bool(u["s"])
    partidos = [{"p": p, "c": c, "n": len(r), "r": sorted(r)} for (p, c), r in lideres.items()]
    partidos.sort(key=lambda x: (x["c"] == mapa_nacional.OTROS, -x["n"], x["p"]))
    jee = [{"n": u["n"], "j": u["a"]["j"], "t": u["a"]["t"]} for u in unidades if u["a"] and u["a"]["j"] > 0]
    jee.sort(key=lambda x: (-x["j"], x["n"]))
    return {
        "partidos": partidos,
        "ajustadas": ajustadas,
        "segunda_eleccion": segunda,
        "sin_datos": sin_datos,
        "regiones": len(unidades),
        "jee": jee[:5],
    }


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


def construir(
    base: dict,
    snapshots: dict[tuple[str, str], dict],
    geo_deptos: dict[str, dict],
    geo_lima: dict | None,
    part: dict | None = None,
    ahora: datetime | None = None,
) -> dict:
    """Datos de la pagina: vista nacional, detalle por region, avance, participacion y resumen. No toca el disco."""
    resultados = mapa_nacional.resultados_por_region(base, snapshots)
    grupos_prov = grupos_por_provincia(snapshots)
    act_region = {r: actas(s) for r, s in grupos_por_region(snapshots).items()}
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
            act_region.get(codigo),
        )
        u["s"] = bool(res) and mapa_nacional.va_a_segunda_eleccion(codigo, res)
        unidades.append(u)

    cortes = [r["corte_max"] for r in resultados.values() if r]
    corte = max(cortes) if cortes else None
    avances = avance(snapshots)
    avisos = []
    for cargo, a in avances.items():
        if a["c"] + a["j"] + a["p"] != a["t"]:
            avisos.append(f"{ETIQUETAS_CARGO[cargo]}: contabilizadas, JEE y pendientes no suman el total de actas.")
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
        },
        "cargos": [{"k": c, "n": ETIQUETAS_CARGO[c]} for c in CARGOS],
        "avance": avances,
        "participacion": bloque,
        "resumen": resumen(unidades),
        "nacional": {"n": "Perú", "sub": "Primer lugar por región", "unidades": unidades},
        "detalle": detalles,
    }


# --------------------------------------------------------------------------- salida


def escribir_html(datos: dict, ruta: Path) -> None:
    plantilla = PLANTILLA.read_text(encoding="utf-8")
    if plantilla.count(MARCADOR) != 1:
        raise ValueError(f"la plantilla debe contener {MARCADOR} exactamente una vez")
    carga = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    ruta.parent.mkdir(parents=True, exist_ok=True)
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
    args = ap.parse_args(argv)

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

    datos = construir(base, snapshots, geo_deptos, geo_lima, part)
    ruta = args.salida / SALIDA
    escribir_html(datos, ruta)
    meta = datos["meta"]
    print(
        f"Regiones: {len(datos['nacional']['unidades'])} | con detalle: {len(datos['detalle'])} | "
        f"conteo al {meta['corte_conteo_texto']}"
    )
    for cargo, a in datos["avance"].items():
        print(
            f"  {ETIQUETAS_CARGO[cargo]:<20} {a['t']:>7,} actas | JEE {a['j']:>4} | pendientes {a['p']:>4} | {a['corte_texto']}"
        )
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
