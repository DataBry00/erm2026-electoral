"""Analisis 4 (vista interactiva) - Mapa del primer lugar por region, con detalle por provincia o distrito.

Uso (desde la carpeta del proyecto, con el venv activo):
    python analisis/mapa_interactivo.py                    # escribe analisis/salidas/04_mapa_interactivo.html
    python analisis/mapa_interactivo.py --salida otra/carpeta

Que genera: UN archivo HTML autocontenido (sin red ni librerias) que se abre con doble clic en el navegador.
  * Vista nacional: las mismas 26 regiones y los mismos resultados de mapa_nacional.py. Al pasar el mouse sale una
    tarjeta con el primer y el segundo lugar, la ventaja, las actas contabilizadas y el cargo que se mide.
  * Clic en una region: sus provincias, con los votos de sus distritos sumados (gobernador regional). Lima Metropolitana
    muestra sus distritos con el voto para alcalde provincial. "Lima (region)" no incluye la provincia de Lima, igual que
    el mapa estatico. El Callao es una sola provincia y no tiene detalle. Boton "Volver", tecla Esc o el boton atras
    del navegador regresan a la vista nacional; el hash de la URL (#140000) permite compartir una region.

Reglas de honestidad de los datos (las mismas que mapa_nacional.py):
  * Son resultados PARCIALES: el ultimo snapshot de cada distrito; la pagina lleva el ultimo corte y las actas
    contabilizadas de cada unidad. "Primer lugar" no es un resultado oficial.
  * Los calculos de votos se reutilizan de mapa_nacional.py (resumen_region, paleta de partidos), asi el mapa
    interactivo y el estatico dicen lo mismo. Aqui solo se agrupan los distritos por provincia.
  * Los poligonos salen de data/geo (peru_base.geojson, departamento_<codigo>.geojson y provincia_140100.geojson); si
    falta alguno, esa region queda sin detalle. Los departamento_*.geojson se bajan con construir_mapa_base.py.
  * Los poligonos se simplifican (provincias unos 200 m, distritos de Lima unos 50 m): sirven para ver, no para medir.

La interfaz (HTML, CSS y JavaScript) vive en analisis/plantilla_mapa_interactivo.html; este script solo calcula los
datos y los inserta en esa plantilla.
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

from erm2026.constantes import DIR_SALIDAS
from erm2026.ubigeos import normalizar6

PLANTILLA = Path(__file__).with_name("plantilla_mapa_interactivo.html")
SALIDA = f"{mapa_nacional.PREFIJO}mapa_interactivo.html"
TOL_PROVINCIA = 0.002  # grados (unos 200 m)
TOL_DISTRITO = 0.0005  # grados (unos 50 m): los distritos de Lima son pequenos
MARCADOR = "__DATOS__"
UMBRAL_CHICO = 1.0  # grados: una region cuyo lado mayor es menor a esto recibe un halo para poder apuntarla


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


def ficha(res: dict | None) -> dict | None:
    """Resumen de una unidad para la tarjeta: tres primeros, margen, actas y votos. None si no hay votos."""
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


def unidad(
    codigo: str, nombre: str, g, decimales: int, res: dict | None, detalle: str | None = None, cargo: str | None = None
) -> dict:
    minx, miny, maxx, maxy = g.bounds
    return {
        "i": codigo,
        "n": nombre,
        "c": cargo,
        "g": anillos(g, decimales),
        "f": ficha(res),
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


def detalle_provincias(codigo: str, nombre: str, geo: dict, grupos: dict[str, list[dict]]) -> dict | None:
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
        unidades.append(unidad(pid, nom, g, 3, mapa_nacional.resumen_region(grupos.get(pid, []))))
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
        unidades.append(unidad(did, nom, g, 4, res))
    if len(unidades) < 2:
        return None
    return {"n": nombre, "sub": "Distritos · alcalde provincial", "unidad": "distritos", "unidades": unidades}


def fecha_texto(iso: str | None) -> str:
    if not iso:
        return "sin corte"
    return f"{datetime.fromisoformat(iso.replace('Z', '+00:00')):%d/%m/%Y %H:%M} UTC"


def construir(
    base: dict, snapshots: dict[tuple[str, str], dict], geo_deptos: dict[str, dict], geo_lima: dict | None
) -> dict:
    """Datos de la pagina: vista nacional y un detalle por region con mas de una subdivision."""
    resultados = mapa_nacional.resultados_por_region(base, snapshots)
    grupos = grupos_por_provincia(snapshots)
    detalles: dict[str, dict] = {}
    for f in base["features"]:
        codigo, nombre = f["properties"]["codigo"], f["properties"]["nombre"]
        if codigo == mapa_nacional.LIMA_METROPOLITANA:
            det = detalle_distritos_lima(nombre, geo_lima, snapshots) if geo_lima else None
        elif codigo in geo_deptos:
            det = detalle_provincias(codigo, nombre, geo_deptos[codigo], grupos)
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
        )
        u["s"] = bool(res) and mapa_nacional.va_a_segunda_eleccion(codigo, res)
        unidades.append(u)
    cortes = [r["corte_max"] for r in resultados.values() if r]
    corte = max(cortes) if cortes else None
    return {
        "corte": corte,
        "corte_texto": fecha_texto(corte),
        "repo": mapa_nacional.REPO,
        "sin_datos": mapa_nacional.SIN_DATOS,
        "otros": mapa_nacional.OTROS,
        "nacional": {
            "n": "Primer lugar por región",
            "sub": f"Resultados parciales al {fecha_texto(corte)}",
            "unidades": unidades,
        },
        "detalle": detalles,
    }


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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Mapa interactivo del primer lugar por region (ERM2026).")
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
    snapshots = mapa_nacional.ultimos_snapshots(data_dir / "snapshots")
    resultados = mapa_nacional.resultados_por_region(base, snapshots)
    if not any(resultados.values()):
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

    datos = construir(base, snapshots, geo_deptos, geo_lima)
    sin_detalle = [
        f["properties"]["nombre"] for f in base["features"] if f["properties"]["codigo"] not in datos["detalle"]
    ]
    ruta = args.salida / SALIDA
    escribir_html(datos, ruta)
    print(
        f"Regiones: {len(datos['nacional']['unidades'])} | con detalle: {len(datos['detalle'])} | corte: {datos['corte_texto']}"
    )
    if sin_detalle:
        print("Sin detalle (una sola subdivision o faltan GeoJSON en data/geo):", ", ".join(sin_detalle))
    print(f"Escrito: {ruta} ({ruta.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
