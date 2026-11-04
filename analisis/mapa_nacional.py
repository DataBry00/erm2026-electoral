"""Analisis 4 - Partido en primer lugar por region y mapa nacional (ERM2026).

Uso (desde la carpeta del proyecto, con el venv activo):
    python analisis/mapa_nacional.py                    # tabla, CSV y mapa en analisis/salidas
    python analisis/mapa_nacional.py --sin-graficos     # solo tabla y CSV
    python analisis/mapa_nacional.py --salida otra/carpeta

Que calcula:
  1. Para cada region del mapa base (data/geo/peru_base.geojson) suma los votos validos de cada agrupacion en todos
     sus distritos, con el ultimo snapshot de cada distrito, y obtiene el primer y el segundo lugar.
       - Departamentos: eleccion regional (gobernador). "Lima (region)" reune los distritos que eligen gobernador,
         es decir, todos los de Lima menos los de la provincia de Lima.
       - Lima Metropolitana: eleccion provincial (alcalde) de la provincia de Lima (140100).
  2. Marca las regiones cuyo primer lugar no llega al 30 % de los votos validos: para gobernador regional la norma
     exige ese minimo, y sin el pasarian a una segunda eleccion regional las dos formulas mas votadas. Es solo una
     marca informativa: la lista oficial la define el JNE al proclamar los resultados.
  3. Dibuja el mapa: color por partido, rayado si el margen entre el primero y el segundo es menor a 1 punto y paneles
     con los tres primeros de Lima Metropolitana y los resultados mas ajustados.

Son resultados PARCIALES: "primer lugar" es el que va primero en votos validos de agrupaciones al ultimo corte de
ONPE registrado en los snapshots, no un resultado oficial. El mapa lleva ese corte y el porcentaje de actas
contabilizadas.
"""

from __future__ import annotations

import argparse
import json
import math
import textwrap
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import matplotlib
import matplotlib.patheffects as pe
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.patches import Patch, PathPatch
from matplotlib.path import Path as RutaMpl

from erm2026.constantes import CODIGOS_ESPECIALES, DIR_SALIDAS
from erm2026.snapshots import leer_snapshots

LIMA_REGION = "140000"
LIMA_METROPOLITANA = "140100"
UMBRAL_SEGUNDA_ELECCION = 30.0  # % de votos validos que necesita el primer lugar para ganar sin segunda eleccion
UMBRAL_CERRADO_PP = 1.0  # margen (puntos porcentuales) por debajo del cual el mapa rotula el resultado como cerrado
UMBRAL_ACTAS = 99.9  # % de actas contabilizadas por debajo del cual el mapa lo avisa
PREFIJO = "04_"
REPO = "github.com/DataBry00/erm2026-electoral"

FONDO = "#FBF8F3"
TINTA = "#1F1F1F"
GRIS = "#6B6B6B"
SIN_DATOS = "#D9D9D9"
OTROS = "#999999"

# (texto que identifica al partido en el nombre de ONPE, nombre corto, color)
PARTIDOS = (
    ("SOMOS PERÚ", "Somos Perú", "#E4262F"),
    ("ALIANZA PARA EL PROGRESO", "Alianza para el Progreso", "#2B6CC4"),
    ("AHORA NACIÓN", "Ahora Nación", "#F5922F"),
    ("RENOVACIÓN POPULAR PERÚ", "Renovación Popular", "#1EC0E0"),
    ("ACCIÓN POPULAR", "Acción Popular", "#7A1F2B"),
    ("AVANZA PAÍS", "Avanza País", "#7B57D6"),
    ("PODEMOS PERÚ", "Podemos Perú", "#14224F"),
    ("FRENTE DE LA ESPERANZA", "Frente de la Esperanza", "#F4A6C8"),
    ("FE EN EL PERÚ", "Fe en el Perú", "#2FA84F"),
    ("LIBERTAD POPULAR", "Libertad Popular", "#F2CF1D"),
    ("PAÍS PARA TODOS", "País para Todos", "#9C8A1A"),
    ("ALIANZA ELECTORAL VENCEREMOS", "Alianza Electoral Venceremos", "#C7A99B"),
    ("FUERZA AREQUIPEÑA", "Fuerza Arequipeña", "#C2185B"),
    ("ASI - JUNTOS", "Asi - Juntos por el Perú", "#4E9F9A"),
)
MINUSCULAS = frozenset({"Y", "De", "Del", "La", "El", "Los", "Las", "Por", "Para", "En", "Con"})

# Etiquetas que no caben dentro de su region: codigo -> posicion (lon, lat) del texto, unido por una linea.
ETIQUETAS_FUERA = {"140100": (-79.9, -12.35), "240000": (-79.9, -11.55), "230000": (-80.9, -2.75)}
# Etiquetas cuya posicion automatica queda mal (region con forma alargada): codigo -> (lon, lat).
ETIQUETAS_MANUAL = {LIMA_REGION: (-76.6, -11.1)}


# --------------------------------------------------------------------------- datos


def region_de(cargo: str, ubigeo: str) -> str | None:
    """Region del mapa a la que aporta un distrito, o None si no aporta a ninguna.

    regional: el departamento (Lima region no incluye la provincia de Lima, que no elige gobernador);
    provincial: solo los distritos de la provincia de Lima, que forman Lima Metropolitana."""
    if cargo == "regional" and ubigeo[:4] != LIMA_METROPOLITANA[:4]:
        return ubigeo[:2] + "0000"
    if cargo == "provincial" and ubigeo[:4] == LIMA_METROPOLITANA[:4]:
        return LIMA_METROPOLITANA
    return None


def ultimos_snapshots(directorio: Path) -> dict[tuple[str, str], dict]:
    """Ultimo snapshot de cada (cargo, distrito) para los cargos que usa el mapa."""
    ultimos: dict[tuple[str, str], tuple[tuple[str, str], dict]] = {}
    for cargo in ("regional", "provincial"):
        for _, snap in leer_snapshots(directorio, cargo):
            meta = snap["meta"]
            clave = (cargo, str(meta["ubigeo"]))
            marca = (meta["fecha_actualizacion"], meta.get("capturado_en", ""))
            if clave not in ultimos or marca > ultimos[clave][0]:
                ultimos[clave] = (marca, snap)
    return {clave: snap for clave, (_, snap) in ultimos.items()}


def resumen_region(snaps: list[dict]) -> dict | None:
    """Suma los votos validos de los distritos de una region. None si no hay votos."""
    votos: dict[str, int] = defaultdict(int)
    actas_ok = actas_total = 0
    cortes = []
    for snap in snaps:
        for fila in snap.get("participantes", []):
            if str(fila.get("codigoAgrupacionPolitica")) in CODIGOS_ESPECIALES:
                continue
            votos[fila["nombreAgrupacionPolitica"]] += int(fila.get("totalVotosValidos") or 0)
        totales = snap.get("totales", {})
        actas_ok += int(totales.get("contabilizadas") or 0)
        actas_total += int(totales.get("totalActas") or 0)
        cortes.append(snap["meta"]["fecha_actualizacion"])
    total = sum(votos.values())
    if total == 0:
        return None
    orden = sorted(votos.items(), key=lambda par: (-par[1], par[0]))
    return {
        "distritos": len(snaps),
        "votos_validos": total,
        "ranking": [{"agrupacion": n, "votos": v, "pct": 100 * v / total} for n, v in orden],
        "actas_contabilizadas": actas_ok,
        "actas_totales": actas_total,
        "corte_min": min(cortes),
        "corte_max": max(cortes),
    }


def resultados_por_region(base: dict, snapshots: dict[tuple[str, str], dict]) -> dict[str, dict | None]:
    """codigo de region del mapa base -> resumen (None si no hay datos de esa region)."""
    grupos: dict[str, list[dict]] = defaultdict(list)
    for (cargo, ubigeo), snap in snapshots.items():
        region = region_de(cargo, ubigeo)
        if region:
            grupos[region].append(snap)
    return {
        f["properties"]["codigo"]: resumen_region(grupos.get(f["properties"]["codigo"], [])) for f in base["features"]
    }


def margen(res: dict) -> tuple[float, int]:
    """(puntos porcentuales, votos) entre el primer y el segundo lugar."""
    primero, segundo = res["ranking"][0], (res["ranking"] + [{"pct": 0.0, "votos": 0}])[1]
    return primero["pct"] - segundo["pct"], primero["votos"] - segundo["votos"]


def va_a_segunda_eleccion(codigo: str, res: dict | None) -> bool:
    """El primer lugar de un gobierno regional no llega al 30 % de los votos validos (Lima Metropolitana elige alcalde)."""
    return res is not None and codigo != LIMA_METROPOLITANA and res["ranking"][0]["pct"] < UMBRAL_SEGUNDA_ELECCION


def tabla(base: dict, resultados: dict[str, dict | None]) -> pd.DataFrame:
    filas = []
    for f in base["features"]:
        p = f["properties"]
        res = resultados[p["codigo"]]
        fila = {"codigo": p["codigo"], "region": p["nombre"], "abrev": p["abrev"], "distritos": None}
        if res:
            primero, segundo = res["ranking"][0], (res["ranking"] + [{"agrupacion": "", "votos": 0, "pct": 0.0}])[1]
            pp, votos = margen(res)
            fila.update(
                distritos=res["distritos"],
                primero=primero["agrupacion"],
                votos_primero=primero["votos"],
                pct_primero=round(primero["pct"], 3),
                segundo=segundo["agrupacion"],
                votos_segundo=segundo["votos"],
                pct_segundo=round(segundo["pct"], 3),
                margen_pp=round(pp, 3),
                margen_votos=votos,
                actas_contabilizadas_pct=round(100 * res["actas_contabilizadas"] / res["actas_totales"], 2)
                if res["actas_totales"]
                else None,
                corte_min=res["corte_min"],
                corte_max=res["corte_max"],
                segunda_eleccion=va_a_segunda_eleccion(p["codigo"], res),
            )
        filas.append(fila)
    df = pd.DataFrame(filas)
    for columna in ("distritos", "votos_primero", "votos_segundo", "margen_votos"):
        if columna in df.columns:
            df[columna] = df[columna].astype("Int64")  # enteros con huecos, sin el ".0" de float
    return df


# --------------------------------------------------------------------------- dibujo


def titulo(nombre: str) -> str:
    """Nombre de ONPE en mayusculas -> Titulo, con las palabras de enlace en minuscula y un tope de largo."""
    palabras = nombre.title().split()
    texto = " ".join(w.lower() if (k and w in MINUSCULAS) else w for k, w in enumerate(palabras))
    return texto if len(texto) <= 37 else texto[:36] + "…"


def estilo_partido(nombre: str) -> tuple[str, str]:
    """(nombre corto, color) de una agrupacion; gris si no esta en PARTIDOS."""
    mayusculas = nombre.upper()
    for clave, corto, color in PARTIDOS:
        if clave in mayusculas:
            return corto, color
    return titulo(nombre), OTROS


def fmt_n(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def fmt_p(x: float, decimales: int = 1) -> str:
    return f"{x:.{decimales}f}".replace(".", ",")


def es_oscuro(color: str) -> bool:
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return (0.299 * r + 0.587 * g + 0.114 * b) < 150


def _poligonos(geom: dict) -> list:
    return geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]


def _parche(geom: dict, **estilo) -> PathPatch:
    vertices, codigos = [], []
    for poligono in _poligonos(geom):
        for anillo in poligono:
            vertices.extend(anillo)
            codigos.extend([RutaMpl.MOVETO] + [RutaMpl.LINETO] * (len(anillo) - 2) + [RutaMpl.CLOSEPOLY])
    return PathPatch(RutaMpl(vertices, codigos), **estilo)


def _puntos(geom: dict):
    for poligono in _poligonos(geom):
        for anillo in poligono:
            yield from anillo


def _fecha_corte(iso: str) -> str:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d-%m-%Y %H:%M UTC")


def dibujar_mapa(base: dict, resultados: dict[str, dict | None], ruta: Path) -> None:
    """Mapa nacional del primer lugar por region con paneles laterales. Escribe un PNG en `ruta`."""
    con_datos = {c: r for c, r in resultados.items() if r}
    info = {}
    for f in base["features"]:
        p = f["properties"]
        res = resultados[p["codigo"]]
        if res:
            corto, color = estilo_partido(res["ranking"][0]["agrupacion"])
            pp, votos = margen(res)
            segundo = res["ranking"][1]["agrupacion"] if len(res["ranking"]) > 1 else ""
            info[p["codigo"]] = {
                "partido": corto,
                "color": color,
                "margen_pp": pp,
                "margen_votos": votos,
                "segundo": estilo_partido(segundo)[0] if segundo else "-",
                "actas": 100 * res["actas_contabilizadas"] / res["actas_totales"] if res["actas_totales"] else 0.0,
                "segunda": va_a_segunda_eleccion(p["codigo"], res),
            }
    actas_ok = sum(r["actas_contabilizadas"] for r in con_datos.values())
    actas_total = sum(r["actas_totales"] for r in con_datos.values())
    ultimo_corte = max((r["corte_max"] for r in con_datos.values()), default=None)

    with matplotlib.rc_context({"hatch.linewidth": 1.1}):
        fig = Figure(figsize=(13, 11.5), dpi=200, facecolor=FONDO)
        ax = fig.add_axes((0.03, 0.215, 0.50, 0.66))
        ax.axis("off")
        xs, ys = zip(*(pt for f in base["features"] for pt in _puntos(f["geometry"])), strict=True)
        ax.set_xlim(min(xs) - 0.3, max(xs) + 0.3)
        ax.set_ylim(min(ys) - 0.3, max(ys) + 0.3)
        ax.set_aspect(1 / math.cos(math.radians(9)))

        # Lima Metropolitana al final para que quede encima de Lima (region)
        for f in sorted(base["features"], key=lambda f: f["properties"]["codigo"] == LIMA_METROPOLITANA):
            codigo = f["properties"]["codigo"]
            color = info[codigo]["color"] if codigo in info else SIN_DATOS
            ax.add_patch(_parche(f["geometry"], facecolor=color, edgecolor="white", linewidth=0.9))
            if codigo in info and info[codigo]["margen_pp"] < UMBRAL_CERRADO_PP:
                ax.add_patch(
                    _parche(f["geometry"], facecolor="none", edgecolor=(1, 1, 1, 0.65), hatch="/////", linewidth=0)
                )
        for f in base["features"]:
            p = f["properties"]
            codigo = p["codigo"]
            color = info[codigo]["color"] if codigo in info else SIN_DATOS
            punto = ETIQUETAS_MANUAL.get(codigo, (p["etiqueta_lon"], p["etiqueta_lat"]))
            texto = p["abrev"] + ("*" if codigo in info and info[codigo]["segunda"] else "")
            if codigo in ETIQUETAS_FUERA:
                ax.annotate(
                    texto,
                    xy=punto,
                    xytext=ETIQUETAS_FUERA[codigo],
                    ha="right",
                    va="center",
                    fontsize=8,
                    fontweight="bold",
                    color=TINTA,
                    arrowprops={"arrowstyle": "-", "lw": 0.7, "color": GRIS},
                )
            else:
                ax.text(
                    *punto,
                    texto,
                    ha="center",
                    va="center",
                    fontsize=7.5,
                    fontweight="bold",
                    color="white" if es_oscuro(color) else TINTA,
                    path_effects=[pe.withStroke(linewidth=1.8, foreground=color)],
                )

        # leyenda
        cuenta: dict[tuple[str, str], int] = defaultdict(int)
        for i in info.values():
            cuenta[(i["partido"], i["color"])] += 1
        asas = [
            Patch(facecolor=color, edgecolor="none", label=f"{nombre} ({k})")
            for (nombre, color), k in sorted(cuenta.items(), key=lambda par: (-par[1], par[0][0]))
        ]
        if len(info) < len(base["features"]):
            asas.append(Patch(facecolor=SIN_DATOS, edgecolor="none", label="Sin datos"))
        asas.append(
            Patch(
                facecolor="#BBBBBB",
                edgecolor="white",
                hatch="/////",
                label=f"Margen menor a {fmt_p(UMBRAL_CERRADO_PP, 0)} punto",
            )
        )
        fig.legend(
            handles=asas,
            loc="lower left",
            bbox_to_anchor=(0.03, 0.095),
            ncol=3,
            frameon=False,
            fontsize=8.6,
            handlelength=1.3,
            columnspacing=1.6,
            labelspacing=0.7,
        )

        # titulo
        fig.text(0.03, 0.948, "Perú: partido en primer lugar por región", fontsize=22, fontweight="bold", color=TINTA)
        fig.text(
            0.03,
            0.912,
            "Elecciones regionales y municipales 2026 · gobernador regional por departamento; "
            "en Lima Metropolitana, alcalde provincial",
            fontsize=10.5,
            color=GRIS,
        )
        if con_datos and actas_total:
            fig.text(
                0.03,
                0.887,
                f"Actas contabilizadas en las {len(con_datos)} regiones con datos: {fmt_p(100 * actas_ok / actas_total, 2)} %"
                f" · último corte de ONPE registrado: {_fecha_corte(ultimo_corte)}",
                fontsize=10.5,
                color=GRIS,
            )

        # panel: Lima Metropolitana
        lima = resultados.get(LIMA_METROPOLITANA)
        if lima:
            fig.text(0.60, 0.80, "LIMA METROPOLITANA · ALCALDE", fontsize=9.5, fontweight="bold", color=GRIS)
            top = lima["ranking"][:3]
            ax2 = fig.add_axes((0.60, 0.545, 0.36, 0.225))
            maximo = max(x["pct"] for x in top)
            for k, x in enumerate(top):
                corto, color = estilo_partido(x["agrupacion"])
                y = 2 - k
                ax2.barh(y, x["pct"], height=0.5, color=color)
                ax2.text(0, y + 0.42, f"{k + 1}.º  {corto}", fontsize=10.5, fontweight="bold", color=TINTA, va="bottom")
                ax2.text(
                    x["pct"] + maximo * 0.02,
                    y,
                    f"{fmt_p(x['pct'], 2)} %\n{fmt_n(x['votos'])} votos",
                    fontsize=9.5,
                    color=TINTA,
                    va="center",
                )
            ax2.set_xlim(0, maximo * 1.55)
            ax2.set_ylim(-0.5, 2.95)
            ax2.axis("off")

        # panel: resultados mas ajustados
        nombres = {f["properties"]["codigo"]: f["properties"]["nombre"] for f in base["features"]}
        cerrados = sorted(info.items(), key=lambda par: par[1]["margen_pp"])[:5]
        if cerrados:
            fig.text(0.60, 0.497, "RESULTADOS MÁS AJUSTADOS", fontsize=9.5, fontweight="bold", color=GRIS)
        y = 0.465
        for codigo, i in cerrados:
            fig.text(0.60, y, nombres[codigo], fontsize=10.5, fontweight="bold", color=TINTA)
            fig.text(0.60, y - 0.019, f"{i['partido']} gana a {i['segundo']}", fontsize=9, color=GRIS)
            fig.text(
                0.96,
                y,
                f"{fmt_p(i['margen_pp'])} pp · {fmt_n(i['margen_votos'])} votos",
                fontsize=9.5,
                color=TINTA,
                ha="right",
            )
            y -= 0.052

        # panel: segunda eleccion regional
        gobiernos = {c: i for c, i in info.items() if c != LIMA_METROPOLITANA}
        if gobiernos:
            n_segunda = sum(1 for i in gobiernos.values() if i["segunda"])
            fig.text(0.60, 0.205, "* SEGUNDA ELECCIÓN REGIONAL", fontsize=9.5, fontweight="bold", color=GRIS)
            explicacion = (
                f"Regiones con asterisco en el mapa ({n_segunda} de {len(gobiernos)} gobiernos regionales): "
                f"el primer lugar no llega al {fmt_p(UMBRAL_SEGUNDA_ELECCION, 0)} % de los votos válidos y pasarían "
                "a una segunda elección las dos fórmulas más votadas. La lista oficial la define el JNE."
            )
            fig.text(0.60, 0.185, textwrap.fill(explicacion, 62), fontsize=9, color=TINTA, va="top", linespacing=1.55)

        # notas
        incompletas = [f"{nombres[c]} {fmt_p(i['actas'])} %" for c, i in info.items() if i["actas"] < UMBRAL_ACTAS]
        notas = (
            "Fuente: ONPE (resultadoelectoral.onpe.gob.pe). Votos válidos sumados por distrito y validados contra los "
            "totales oficiales de ONPE. Lima (región) no incluye la provincia de Lima."
        )
        if incompletas:
            notas += f"\nActas contabilizadas por debajo de {fmt_p(UMBRAL_ACTAS)} %: " + ", ".join(incompletas) + "."
        notas += "\nEl tamaño de cada región en el mapa no refleja su población ni su número de votos."
        notas += f"\nElaboración propia · {REPO}"
        fig.text(0.03, 0.012, notas, fontsize=8.2, color=GRIS, va="bottom", linespacing=1.5)

        ruta.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(ruta, dpi=200, facecolor=fig.get_facecolor())


# --------------------------------------------------------------------------- linea de comandos


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Partido en primer lugar por region y mapa nacional (ERM2026).")
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--geojson", default=None, help="por defecto <data-dir>/geo/peru_base.geojson")
    ap.add_argument("--salida", type=Path, default=DIR_SALIDAS, help="carpeta donde escribe el CSV y el mapa")
    ap.add_argument("--sin-graficos", action="store_true", help="no genera el mapa: escribe solo la tabla y el CSV")
    args = ap.parse_args(argv)

    data_dir = Path(args.data_dir)
    ruta_base = Path(args.geojson) if args.geojson else data_dir / "geo" / "peru_base.geojson"
    if not ruta_base.exists():
        print(
            f"No existe el mapa base {ruta_base}. Se versiona en el repositorio como data/geo/peru_base.geojson; "
            "para generarlo: python analisis/construir_mapa_base.py"
        )
        return 2
    base = json.loads(ruta_base.read_text(encoding="utf-8"))

    resultados = resultados_por_region(base, ultimos_snapshots(data_dir / "snapshots"))
    if not any(resultados.values()):
        print(f"No hay snapshots regionales ni provinciales con votos en {data_dir / 'snapshots'}.")
        return 1

    df = tabla(base, resultados)
    args.salida.mkdir(parents=True, exist_ok=True)
    ruta_csv = args.salida / f"{PREFIJO}ganadores_por_region.csv"
    df.to_csv(ruta_csv, index=False)

    con_datos = df[df["distritos"].notna()]
    print(f"Regiones con datos: {len(con_datos)} de {len(df)}")
    cols = ["abrev", "distritos", "primero", "pct_primero", "pct_segundo", "margen_pp", "actas_contabilizadas_pct"]
    print(con_datos[cols].to_string(index=False))
    print(f"Escrito: {ruta_csv}")

    if not args.sin_graficos:
        ruta_png = args.salida / f"{PREFIJO}mapa_nacional.png"
        dibujar_mapa(base, resultados, ruta_png)
        print(f"Escrito: {ruta_png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
