"""Analisis 2 - Margen entre el primer y el segundo lugar y estabilidad del orden (ERM2026).

Uso (desde la carpeta del proyecto, con el venv activo):
    python analisis/margenes.py                       # provincial, regional y distrital
    python analisis/margenes.py --cargos provincial   # solo uno
    python analisis/margenes.py --factor 1.5          # prueba de robustez: 50% mas votos por acta en JEE
    python analisis/margenes.py --sin-graficos        # solo tablas y CSV

Unidad electoral por cargo (se agrega sumando los distritos de cada unidad):
    provincial -> provincia | regional -> departamento | distrital -> el propio distrito
    (consejero no se incluye por defecto: reparte escaños y el margen entre primero y segundo no define el resultado)

Que calcula:
  1. Margen actual: votos y puntos porcentuales (sobre votos validos de agrupaciones) entre el primer y el segundo
     lugar, al ultimo corte de cada distrito.
  2. Estabilidad entre cortes: con los snapshots historicos reconstruye el resultado de la unidad en cada corte
     (cada distrito conserva su ultimo valor conocido) y cuenta cuantas veces cambio el primer lugar.
  3. Sensibilidad (SUPUESTO EXTREMO, no una prediccion): las actas en JEE podrian aportar, como orden de magnitud,
     `actas_en_jee x promedio de votos validos por acta ya contabilizada x factor`. Si el margen es MAYOR que ese
     potencial, el orden entre el primero y el segundo no podria invertirse ni aunque todos esos votos fueran al
     segundo lugar y ninguno al primero. Si es menor, el orden NO esta garantizado bajo ese supuesto extremo, lo
     que NO significa que vaya a cambiar. No considera terceros lugares ni actas anuladas.
     `ventaja_necesaria_pp` mide cuan extremo es ese supuesto: son los puntos porcentuales por los que el segundo
     lugar tendria que SUPERAR al primero dentro de los votos de las actas en JEE para invertir el orden (se compara
     con `margen_pp`, la ventaja actual del primero sobre el total). Las actas en JEE no son una muestra al azar,
     por eso esto no estima ningun resultado.

Son resultados PARCIALES: toda cifra lleva el corte al que corresponde. "Primer lugar" es el que va primero
en votos validos de agrupaciones a ese corte, no un resultado oficial.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd

from erm2026.constantes import CARGOS, CODIGOS_ESPECIALES, DIR_SALIDAS
from erm2026.snapshots import leer_snapshots
from erm2026.ubigeos import normalizar6, tabla_nombres


def cargar(data_dir: Path):
    votos, tots = [], []
    nombres_distrito = tabla_nombres(Path(data_dir) / "ubigeos")  # rotula por ubigeo, no por el nombre del snapshot
    for _, s in leer_snapshots(Path(data_dir) / "snapshots"):
        m, t = s["meta"], s["totales"]
        base = {
            "cargo": m["cargo"],
            "ubigeo": m["ubigeo"],
            "distrito": nombres_distrito.get(normalizar6(m["ubigeo"]), m["distrito"]),
            "provincia": m["provincia"],
            "departamento": m["departamento"],
            "corte": pd.Timestamp(m["fecha_actualizacion"]),
        }
        tots.append({**base, "actas": t["totalActas"], "contab": t["contabilizadas"], "jee": t["enviadasJee"]})
        for f in s["participantes"]:
            cod = str(f["codigoAgrupacionPolitica"])
            if cod in CODIGOS_ESPECIALES:
                continue
            votos.append(
                {
                    **base,
                    "codigo": cod,
                    "agrupacion": f["nombreAgrupacionPolitica"],
                    "votos": int(f["totalVotosValidos"]),
                }
            )
    votos, tots = pd.DataFrame(votos), pd.DataFrame(tots)
    for df in (votos, tots):
        if not df.empty:
            df["corte"] = pd.to_datetime(df["corte"], utc=True)
            df["unidad"] = df["departamento"] + " / " + df["provincia"]
            df.loc[df["cargo"] == "regional", "unidad"] = df["departamento"]
            df.loc[df["cargo"] == "distrital", "unidad"] = (
                df["departamento"] + " / " + df["provincia"] + " / " + df["distrito"] + " (" + df["ubigeo"] + ")"
            )
    return votos, tots


def corto(texto, n=26) -> str:
    texto = str(texto)
    return texto if len(texto) <= n else texto[: n - 1] + "~"


def _top2(serie_votos: pd.Series):
    orden = serie_votos.sort_values(ascending=False, kind="stable")
    v1 = int(orden.iloc[0]) if len(orden) else 0
    v2 = int(orden.iloc[1]) if len(orden) > 1 else 0
    return (orden.index[0] if len(orden) else None), v1, (orden.index[1] if len(orden) > 1 else None), v2


def margenes_actuales(votos: pd.DataFrame, tots: pd.DataFrame, factor: float) -> pd.DataFrame:
    ult = tots.sort_values("corte").groupby(["cargo", "ubigeo"], as_index=False).tail(1)
    v = votos.merge(ult[["cargo", "ubigeo", "corte"]], on=["cargo", "ubigeo", "corte"])
    nombres = votos.sort_values("corte").groupby(["cargo", "codigo"])["agrupacion"].last()
    filas = []
    for (cargo, unidad), g in v.groupby(["cargo", "unidad"]):
        por_cod = g.groupby("codigo")["votos"].sum()
        validos = int(por_cod.sum())
        c1, v1, c2, v2 = _top2(por_cod)
        t = ult[(ult["cargo"] == cargo) & (ult["unidad"] == unidad)]
        actas, contab, jee = int(t["actas"].sum()), int(t["contab"].sum()), int(t["jee"].sum())
        prom = validos / contab if contab else float("nan")
        potencial = jee * prom * factor if contab else float("nan")
        margen = v1 - v2
        if validos == 0:
            est = "sin_votos_contabilizados"
        elif jee == 0:
            est = "sin_actas_en_jee"
        elif np.isnan(potencial):
            est = "sin_datos_para_estimar"
        elif margen > potencial:
            est = "orden_estable_bajo_supuesto_extremo"
        else:
            est = "orden_no_garantizado_bajo_supuesto_extremo"
        filas.append(
            {
                "cargo": cargo,
                "unidad": unidad,
                "distritos": int(t["ubigeo"].nunique()),
                "primer_lugar": nombres.get((cargo, c1)) if c1 else None,
                "votos_1": v1,
                "segundo_lugar": nombres.get((cargo, c2)) if c2 else None,
                "votos_2": v2,
                "votos_validos": validos,
                "pct_1": round(v1 / validos * 100, 2) if validos else np.nan,
                "pct_2": round(v2 / validos * 100, 2) if validos else np.nan,
                "margen_votos": margen,
                "margen_pp": round(margen / validos * 100, 2) if validos else np.nan,
                "actas": actas,
                "contabilizadas": contab,
                "actas_en_jee": jee,
                "votos_por_acta": round(prom, 1) if contab else np.nan,
                "potencial_jee": round(potencial, 1) if not np.isnan(potencial) else np.nan,
                "margen_sobre_potencial": round(margen / potencial, 2)
                if potencial and not np.isnan(potencial)
                else np.nan,
                "ventaja_necesaria_pp": (
                    round(margen / potencial * 100, 1)
                    if potencial and not np.isnan(potencial) and margen <= potencial
                    else np.nan
                ),
                "estabilidad": est,
                "corte_mas_viejo": t["corte"].min(),
                "corte_mas_nuevo": t["corte"].max(),
            }
        )
    return pd.DataFrame(filas)


def estabilidad_entre_cortes(votos: pd.DataFrame, nombres: pd.Series) -> pd.DataFrame:
    filas = []
    for (cargo, unidad), g in votos.groupby(["cargo", "unidad"]):
        inicio = g.groupby("ubigeo")["corte"].min().max()  # desde que TODOS los distritos tienen dato
        p = g.pivot_table(index="corte", columns=["ubigeo", "codigo"], values="votos", aggfunc="last")
        p = p.sort_index().ffill()
        p = p[p.index >= inicio].fillna(0)
        if p.empty:
            continue
        s = p.T.groupby(level="codigo").sum().T  # votos por agrupacion en cada corte
        tot = s.sum(axis=1)
        orden = np.sort(s.values, axis=1)[:, ::-1]
        margen = orden[:, 0] - (orden[:, 1] if s.shape[1] > 1 else 0)
        primero = s.idxmax(axis=1)
        pp = np.where(tot > 0, margen / tot.replace(0, np.nan) * 100, np.nan)
        cambios = int((primero != primero.shift()).sum() - 1) if len(primero) > 1 else 0
        filas.append(
            {
                "cargo": cargo,
                "unidad": unidad,
                "cortes_observados": int(len(s)),
                "desde": s.index[0],
                "hasta": s.index[-1],
                "primer_lugar_inicial": nombres.get((cargo, primero.iloc[0])),
                "primer_lugar_final": nombres.get((cargo, primero.iloc[-1])),
                "cambios_de_primer_lugar": max(cambios, 0),
                "margen_votos_inicial": int(margen[0]),
                "margen_votos_final": int(margen[-1]),
                "margen_pp_minimo": round(float(np.nanmin(pp)), 2) if not np.all(np.isnan(pp)) else np.nan,
                "margen_pp_maximo": round(float(np.nanmax(pp)), 2) if not np.all(np.isnan(pp)) else np.nan,
            }
        )
    return pd.DataFrame(filas)


def formatear_fechas(df: pd.DataFrame, columnas) -> pd.DataFrame:
    out = df.copy()
    for c in columnas:
        if c in out.columns:
            out[c] = out[c].dt.strftime("%m-%d %H:%M")
    return out


def etiqueta(unidad: str) -> str:
    """Nombre corto para rotular un grafico: distrito (provincia), provincia (departamento) o departamento."""
    partes = [re.sub(r"\s*\(\d{6}\)$", "", p) for p in str(unidad).split(" / ")]
    if len(partes) == 3:
        return f"{partes[2]} ({partes[1]})"
    if len(partes) == 2:
        return f"{partes[1]} ({partes[0]})"
    return partes[0]


def graficar(mg: pd.DataFrame, salida: Path, factor: float, corte: str) -> list:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator

    hechos = []
    cargos = sorted(mg["cargo"].unique())
    fig, axes = plt.subplots(1, len(cargos), figsize=(4.9 * len(cargos), 4.4), squeeze=False)
    for ax, cargo in zip(axes[0], cargos):
        g = mg[mg["cargo"] == cargo].dropna(subset=["margen_pp"])
        if len(g) <= 8:  # con tan pocas unidades un histograma no dice nada
            g = g.sort_values("margen_pp", ascending=True)  # barh dibuja de abajo hacia arriba
            ax.barh([etiqueta(u) for u in g["unidad"]], g["margen_pp"])
            for y, v in enumerate(g["margen_pp"]):
                ax.text(v, y, f" {v:.2f}", va="center", fontsize=8)
            ax.set_xlim(0, g["margen_pp"].max() * 1.15)
        else:
            ax.hist(g["margen_pp"], bins=20)
            med = g["margen_pp"].median()
            ax.axvline(med, color="k", ls="--", lw=1)
            ax.text(med, ax.get_ylim()[1] * 0.97, f" mediana {med:.1f}", fontsize=8, va="top")
            ax.yaxis.set_major_locator(MaxNLocator(integer=True))
            ax.set_ylabel("unidades")
        ax.set_title(f"{cargo} (n={len(g)})")
        ax.set_xlabel("margen 1.\u00ba \u2212 2.\u00ba (puntos porcentuales)")
    fig.suptitle(f"Margen entre el primer y el segundo lugar\nResultados parciales al corte {corte}", fontsize=11)
    plt.tight_layout()
    ruta = salida / "02_histograma_margenes.png"
    plt.savefig(ruta, dpi=130)
    plt.close()
    hechos.append(ruta)

    d = mg[(mg["actas_en_jee"] > 0) & (mg["potencial_jee"] > 0) & (mg["margen_votos"] > 0)].copy()
    if not d.empty:
        fig, ax = plt.subplots(figsize=(7.2, 6.4))
        for cargo, g in d.groupby("cargo"):
            ax.scatter(g["potencial_jee"], g["margen_votos"], s=16, alpha=0.75, label=cargo)
        lo = min(d["potencial_jee"].min(), d["margen_votos"].min()) * 0.6
        hi = max(d["potencial_jee"].max(), d["margen_votos"].max()) * 1.8
        ax.plot([lo, hi], [lo, hi], "k--", lw=1, label="margen = potencial")
        ax.fill_between([lo, hi], [lo, hi], lo, color="red", alpha=0.06)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xlim(lo, hi)
        ax.set_ylim(lo, hi)
        debajo = d[d["margen_votos"] <= d["potencial_jee"]]
        marcar = pd.concat(
            [debajo.nsmallest(6, "ventaja_necesaria_pp"), d.nlargest(1, "potencial_jee")]
        ).drop_duplicates()
        for _, r in marcar.iterrows():
            ax.annotate(
                etiqueta(r["unidad"]),
                (r["potencial_jee"], r["margen_votos"]),
                xytext=(5, -9),
                textcoords="offset points",
                fontsize=7,
            )
        ax.text(
            0.98,
            0.03,
            f"{len(debajo)} de {len(d)} unidades con actas en JEE\nquedan bajo la linea",
            transform=ax.transAxes,
            ha="right",
            fontsize=8.5,
        )
        ax.set_xlabel("votos potenciales de las actas en JEE (estimacion, supuesto extremo)")
        ax.set_ylabel("margen entre 1.\u00ba y 2.\u00ba (votos)")
        ax.set_title(
            f"Margen frente a los votos potenciales de las actas en JEE (factor {factor})\n"
            f"Resultados parciales al corte {corte}. Bajo la linea: el orden no esta garantizado\n"
            "bajo el supuesto extremo (no significa que cambie)",
            fontsize=9,
        )
        ax.legend(fontsize=8, loc="upper left")
        plt.tight_layout()
        ruta = salida / f"02_margen_vs_potencial_jee_factor{factor}.png"
        plt.savefig(ruta, dpi=130)
        plt.close()
        hechos.append(ruta)
    return hechos


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--cargos", nargs="+", default=["provincial", "regional", "distrital"], choices=CARGOS)
    ap.add_argument(
        "--factor",
        type=float,
        default=1.0,
        help="multiplica el promedio de votos validos por acta para el potencial de las actas en JEE",
    )
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--sin-graficos", action="store_true")
    ap.add_argument(
        "--salida",
        default=str(DIR_SALIDAS),
        help="carpeta donde se escriben los CSV y graficos (por defecto analisis/salidas)",
    )
    args = ap.parse_args(argv)

    votos, tots = cargar(Path(args.data_dir))
    if votos.empty:
        print("No hay snapshots en", Path(args.data_dir) / "snapshots")
        return 1
    votos, tots = votos[votos["cargo"].isin(args.cargos)], tots[tots["cargo"].isin(args.cargos)]
    salida = Path(args.salida)
    salida.mkdir(parents=True, exist_ok=True)
    nombres = votos.sort_values("corte").groupby(["cargo", "codigo"])["agrupacion"].last()

    mg = margenes_actuales(votos, tots, args.factor)
    mg.to_csv(salida / f"02_margenes_actuales_factor{args.factor}.csv", index=False, encoding="utf-8")
    print(
        f"Cargos: {args.cargos} | factor {args.factor} | cortes entre {tots['corte'].min():%m-%d %H:%M} "
        f"y {tots['corte'].max():%m-%d %H:%M} UTC (resultados parciales)"
    )

    print("\n== Resumen por cargo ==")
    res = mg.groupby("cargo").agg(
        unidades=("unidad", "count"),
        margen_pp_mediana=("margen_pp", "median"),
        margen_pp_minimo=("margen_pp", "min"),
        con_actas_en_jee=("actas_en_jee", lambda x: int((x > 0).sum())),
    )
    res["orden_no_garantizado"] = (
        mg[mg["estabilidad"] == "orden_no_garantizado_bajo_supuesto_extremo"].groupby("cargo")["unidad"].count()
    )
    res["sin_votos_contabilizados"] = (
        mg[mg["estabilidad"] == "sin_votos_contabilizados"].groupby("cargo")["unidad"].count()
    )
    print(res.fillna(0).astype({"orden_no_garantizado": int, "sin_votos_contabilizados": int}).to_string())

    cols = ["cargo", "unidad", "primer_lugar", "pct_1", "segundo_lugar", "pct_2", "margen_votos", "margen_pp"]
    for cargo, g in mg[mg["votos_validos"] > 0].groupby("cargo"):
        print(f"\n== Menor margen - {cargo} (primer y segundo lugar al ultimo corte) ==")
        t = g.nsmallest(args.top, "margen_pp")[cols].copy()
        t["unidad"], t["primer_lugar"], t["segundo_lugar"] = (
            t["unidad"].map(lambda x: corto(x, 34)),
            t["primer_lugar"].map(corto),
            t["segundo_lugar"].map(corto),
        )
        print(t.to_string(index=False))

    ng = mg[mg["estabilidad"] == "orden_no_garantizado_bajo_supuesto_extremo"].sort_values("margen_sobre_potencial")
    print(f"\n== Orden NO garantizado bajo el supuesto extremo ({len(ng)} unidades; supuesto, no prediccion) ==")
    if ng.empty:
        print("(ninguna)")
    else:
        t = ng.head(args.top * 2)[
            [
                "cargo",
                "unidad",
                "margen_votos",
                "margen_pp",
                "actas_en_jee",
                "votos_por_acta",
                "potencial_jee",
                "ventaja_necesaria_pp",
            ]
        ].copy()
        t["unidad"] = t["unidad"].map(lambda x: corto(x, 40))
        print(t.to_string(index=False))

    es = estabilidad_entre_cortes(votos, nombres)
    es.to_csv(salida / "02_estabilidad_entre_cortes.csv", index=False, encoding="utf-8")
    print("\n== Estabilidad del primer lugar entre cortes (resultado reconstruido en cada corte) ==")
    if es.empty:
        print("(sin datos)")
    else:
        r = es.groupby("cargo").agg(
            unidades=("unidad", "count"),
            con_cambio_de_primer_lugar=("cambios_de_primer_lugar", lambda x: int((x > 0).sum())),
            cortes_promedio=("cortes_observados", "mean"),
        )
        print(r.round(1).to_string())
        cam = es[es["cambios_de_primer_lugar"] > 0]
        if not cam.empty:
            print("\nUnidades en las que el primer lugar cambio entre cortes:")
            t = formatear_fechas(cam, ["desde", "hasta"])[
                [
                    "cargo",
                    "unidad",
                    "desde",
                    "hasta",
                    "primer_lugar_inicial",
                    "primer_lugar_final",
                    "cambios_de_primer_lugar",
                    "margen_votos_inicial",
                    "margen_votos_final",
                ]
            ].copy()
            t["unidad"], t["primer_lugar_inicial"], t["primer_lugar_final"] = (
                t["unidad"].map(lambda x: corto(x, 34)),
                t["primer_lugar_inicial"].map(corto),
                t["primer_lugar_final"].map(corto),
            )
            print(t.to_string(index=False))

    if not args.sin_graficos:
        for ruta in graficar(
            mg[mg["votos_validos"] > 0], salida, args.factor, f"{tots['corte'].max():%Y-%m-%d %H:%M} UTC"
        ):
            print("Grafico:", ruta)
    print("\nArchivos en", salida)
    for ruta in sorted(salida.glob("02_*")):
        print("  ", ruta.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
