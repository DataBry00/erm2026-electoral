"""Analisis 4 - Mapa del % de actas enviadas al JEE por distrito (Lima provincia).

Uso (desde la carpeta del proyecto, con el venv activo):
    python analisis/04_mapa_jee_lima.py                          # cargo distrital; escribe analisis/salidas/
    python analisis/04_mapa_jee_lima.py --cargo provincial --top 8

Que muestra: para cada distrito de la provincia, actas enviadas al JEE / total de actas, al ultimo corte de cada
distrito. Gris claro = distrito sin actas en el JEE; gris con rayas = sin datos de este cargo en ese distrito
(por ejemplo, el Cercado de Lima no tiene elecciones distritales propias). El rotulo dice: % (actas en JEE/total
de actas del distrito).

Reglas de honestidad de los datos (las mismas que 01_avance_actas.py):
  * Son resultados PARCIALES: el titulo lleva el ultimo corte verificado (data/estado.json).
  * Actas en JEE = `enviadasJee`; esta fuente no dice si todas son impugnadas.
  * Los poligonos salen del GeoJSON oficial de ONPE (data/geo/provincia_<codigo>.geojson) y el cruce es por ubigeo.
  * Solo se usa matplotlib: no hace falta geopandas ni shapely.
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
import textwrap
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # para importar erm2026 desde analisis/
from erm2026.ubigeos import norm6

# Reutiliza cargar() y ultimo_por_unidad() de 01_avance_actas.py (ya con los nombres por ubigeo). El nombre empieza
# con un digito, por eso se importa con importlib; funciona porque analisis/ es el primer directorio de busqueda.
m01 = importlib.import_module("01_avance_actas")

COLOR_CERO = "#eeeeee"
COLOR_SIN_DATO = "#bdbdbd"


def area_firmada(v: np.ndarray) -> float:
    """Area con signo (formula del cordon): > 0 si el anillo va en sentido antihorario."""
    return 0.5 * float(np.sum(v[:-1, 0] * v[1:, 1] - v[1:, 0] * v[:-1, 1]))


def anillo_a_vertices(anillo, exterior: bool) -> np.ndarray:
    """Vertices cerrados del anillo; exterior antihorario y huecos horarios, para que el relleno deje los huecos vacios."""
    v = np.asarray(anillo, dtype=float)[:, :2]
    if not np.allclose(v[0], v[-1]):
        v = np.vstack([v, v[0]])
    if (area_firmada(v) > 0) != exterior:
        v = v[::-1]
    return v


def poligonos(geometria: dict) -> list:
    """Lista de poligonos (cada uno: anillo exterior + huecos) de un Polygon o MultiPolygon de GeoJSON."""
    if geometria["type"] == "MultiPolygon":
        return geometria["coordinates"]
    if geometria["type"] == "Polygon":
        return [geometria["coordinates"]]
    raise ValueError(f"geometria no soportada: {geometria['type']}")


def camino(geometria: dict):
    """Path compuesto de matplotlib con todos los poligonos y huecos de la geometria."""
    from matplotlib.path import Path as MplPath
    trazos = []
    for pol in poligonos(geometria):
        for i, anillo in enumerate(pol):
            v = anillo_a_vertices(anillo, exterior=(i == 0))
            codigos = np.full(len(v), MplPath.LINETO)
            codigos[0], codigos[-1] = MplPath.MOVETO, MplPath.CLOSEPOLY
            trazos.append(MplPath(v, codigos))
    return MplPath.make_compound_path(*trazos)


def punto_etiqueta(geometria: dict) -> tuple:
    """Centroide del poligono exterior mas grande (donde se escribe el nombre del distrito)."""
    mayor = max((anillo_a_vertices(p[0], True) for p in poligonos(geometria)), key=area_firmada)
    a = area_firmada(mayor)
    if abs(a) < 1e-12:
        return float(mayor[:, 0].mean()), float(mayor[:, 1].mean())
    x, y, x1, y1 = mayor[:-1, 0], mayor[:-1, 1], mayor[1:, 0], mayor[1:, 1]
    cruz = x * y1 - x1 * y
    return float(((x + x1) * cruz).sum() / (6 * a)), float(((y + y1) * cruz).sum() / (6 * a))


def tabla_distritos(ult: pd.DataFrame, cargo: str, provincia: str) -> pd.DataFrame:
    """Un renglon por distrito de la provincia, con su ultimo corte, actas, actas en JEE y % en JEE."""
    d = ult[ult["cargo"] == cargo].copy()
    d["ubigeo"] = d["ubigeo"].astype(str).map(norm6)
    d = d[d["ubigeo"].str.startswith(provincia[:4])]
    d["pct_jee"] = np.where(d["actas"] > 0, d["jee"] / d["actas"].where(d["actas"] > 0) * 100, np.nan).round(2)
    cols = ["ubigeo", "distrito", "actas", "jee", "pend", "pct_jee", "corte", "visto"]
    return d[cols].sort_values(["pct_jee", "ubigeo"], ascending=[False, True]).reset_index(drop=True)


def dibujar(geo: dict, datos: pd.DataFrame, cargo: str, corte: str, top: int, ruta: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PatchCollection
    from matplotlib.colors import Normalize
    from matplotlib.patches import PathPatch, Patch

    por_ub = datos.set_index("ubigeo")
    con, cero, sin_dato, valores, etiquetas, todos = [], [], [], [], [], []
    for f in geo["features"]:
        ub = norm6(f["properties"]["ID"])
        parche = PathPatch(camino(f["geometry"]))
        todos.append(parche.get_path().vertices)
        if ub not in por_ub.index or pd.isna(por_ub.loc[ub, "pct_jee"]):
            sin_dato.append(parche)
        elif por_ub.loc[ub, "pct_jee"] == 0:
            cero.append(parche)
        else:
            con.append(parche)
            valores.append(float(por_ub.loc[ub, "pct_jee"]))
            etiquetas.append((float(por_ub.loc[ub, "pct_jee"]), por_ub.loc[ub, "distrito"], int(por_ub.loc[ub, "jee"]),
                              int(por_ub.loc[ub, "actas"]), punto_etiqueta(f["geometry"])))

    fig, ax = plt.subplots(figsize=(7.5, 9.5))
    ax.add_collection(PatchCollection(sin_dato, facecolor=COLOR_SIN_DATO, edgecolor="white", linewidth=0.6, hatch="///"))
    ax.add_collection(PatchCollection(cero, facecolor=COLOR_CERO, edgecolor="white", linewidth=0.6))
    if con:
        coleccion = PatchCollection(con, cmap="YlOrRd", norm=Normalize(vmin=0, vmax=max(valores)),
                                    edgecolor="white", linewidth=0.6)
        coleccion.set_array(np.array(valores))
        ax.add_collection(coleccion)
        fig.colorbar(coleccion, ax=ax, orientation="horizontal", fraction=0.035, pad=0.02,
                     label="% de actas enviadas al JEE (actas en JEE / total de actas del distrito)")
    for pct, nombre, jee, actas, (x, y) in sorted(etiquetas, reverse=True)[:top]:
        texto = f"{textwrap.fill(str(nombre).title(), 12)}\n{pct:.1f} % ({jee}/{actas})"
        ax.annotate(texto, (x, y), fontsize=7, ha="center", va="center",
                    bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8))
    v = np.vstack(todos)
    ax.set_xlim(v[:, 0].min() - 0.02, v[:, 0].max() + 0.02)
    ax.set_ylim(v[:, 1].min() - 0.02, v[:, 1].max() + 0.02)
    ax.set_aspect(1 / np.cos(np.radians(v[:, 1].mean())))      # corrige la deformacion de longitud/latitud
    ax.set_axis_off()
    prov = str(geo["features"][0]["properties"].get("PROVINCIA", "")).title()
    ax.set_title(f"Actas enviadas al JEE por distrito - {cargo}\nProvincia de {prov}. "
                 f"Resultados parciales, verificados hasta {corte}", fontsize=10)
    ax.legend(handles=[Patch(facecolor=COLOR_CERO, edgecolor="#999999", label="sin actas en JEE"),
                       Patch(facecolor=COLOR_SIN_DATO, edgecolor="#999999", hatch="///", label="sin datos de este cargo")],
              loc="lower left", fontsize=8, frameon=False)
    fig.text(0.5, 0.005, "Fuente: ONPE, resultados parciales. Actas en JEE = enviadas al JEE (no necesariamente impugnadas).\n"
             "Rotulo: % (actas en JEE / total de actas del distrito).", ha="center", fontsize=7)
    fig.savefig(ruta, dpi=130, bbox_inches="tight")
    plt.close(fig)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--provincia", default="140100", help="codigo ONPE de la provincia (6 digitos)")
    ap.add_argument("--geojson", default=None, help="por defecto data/geo/provincia_<codigo>.geojson")
    ap.add_argument("--cargo", choices=["provincial", "regional", "consejero", "distrital"], default="distrital")
    ap.add_argument("--top", type=int, default=6, help="cuantos distritos rotular en el mapa")
    args = ap.parse_args(argv)

    data = Path(args.data_dir)
    ruta_geo = Path(args.geojson) if args.geojson else data / "geo" / f"provincia_{norm6(args.provincia)}.geojson"
    if not ruta_geo.exists():
        print(f"Falta el GeoJSON {ruta_geo}: descargalo una vez con la guia (bloque de Python con OnpeClient().geodata).")
        return 1
    geo = json.loads(ruta_geo.read_text(encoding="utf-8"))

    df = m01.cargar(data)
    if df.empty:
        print("No hay snapshots en", data / "snapshots")
        return 1
    ult = m01.ultimo_por_unidad(df, m01.cargar_vistos(data))
    datos = tabla_distritos(ult, args.cargo, norm6(args.provincia))
    if datos.empty:
        print(f"No hay snapshots de {args.cargo} para la provincia {args.provincia}")
        return 1
    ref = datos["visto"].max()
    corte = f"{(ref if pd.notna(ref) else datos['corte'].max()):%Y-%m-%d %H:%M} UTC"

    salida = Path("analisis") / "salidas"
    salida.mkdir(parents=True, exist_ok=True)
    csv = salida / f"04_mapa_jee_lima_{args.cargo}.csv"
    png = salida / f"04_mapa_jee_lima_{args.cargo}.png"
    datos.to_csv(csv, index=False, encoding="utf-8")
    ids_geo = {norm6(f["properties"]["ID"]) for f in geo["features"]}
    print(f"Provincia {args.provincia} | cargo {args.cargo} | distritos con snapshot: {len(datos)} de {len(ids_geo)} "
          f"| verificados hasta {corte} (resultados parciales)")
    fuera = sorted(set(datos["ubigeo"]) - ids_geo)
    if fuera:
        print("AVISO: distritos con snapshot que no estan en el GeoJSON (no se dibujan):", fuera)
    print(f"\n== Distritos con mas actas en JEE - {args.cargo} (% del total de actas del distrito) ==")
    print(datos.head(10)[["ubigeo", "distrito", "actas", "jee", "pend", "pct_jee"]].to_string(index=False))
    dibujar(geo, datos, args.cargo, corte, args.top, png)
    print("\nArchivos:")
    print("  ", csv)
    print("  ", png)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
