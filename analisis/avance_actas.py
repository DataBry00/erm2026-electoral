"""Analisis 1 - Avance del recuento ERM2026: actas contabilizadas y enviadas al JEE.

Uso (desde la carpeta del proyecto, con el venv activo):
    python analisis/avance_actas.py                  # lee data/snapshots y escribe analisis/salidas/
    python analisis/avance_actas.py --data-dir data --top 15
    python analisis/avance_actas.py --sin-graficos   # solo tablas y CSV: no importa matplotlib

Responde dos preguntas con los snapshots del poller:
  1. Avance: que parte de las actas esta contabilizada, enviada al JEE o pendiente, por cargo y departamento.
  2. Ritmo: como cambia en el tiempo el total de actas en el JEE (serie escalonada: cada distrito conserva su
     ultimo valor conocido hasta que cambia).

Reglas de honestidad de los datos:
  * Son resultados PARCIALES: toda cifra lleva el corte (hora UTC del servidor de ONPE) al que corresponde.
  * Desde la deduplicacion por contenido, el poller solo guarda un snapshot cuando los datos CAMBIAN. Por eso el
    corte del ultimo snapshot de un distrito es el de su ultimo CAMBIO, no el de su ultima verificacion. La tabla
    de avance muestra ambos: `ultimo_cambio_*` (del snapshot) y `verificado_*` (de data/estado.json: el ultimo
    corte en que el poller comprobo ese distrito).
  * La serie temporal solo empieza cuando TODOS los distritos del grupo ya tenian al menos una captura.
  * Las actas en JEE son `enviadasJee`; esta fuente no dice si todas son impugnadas.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from erm2026.constantes import DIR_SALIDAS
from erm2026.snapshots import leer_snapshots
from erm2026.ubigeos import normalizar6, tabla_nombres


def cargar(data_dir: Path) -> pd.DataFrame:
    filas = []
    nombres = tabla_nombres(Path(data_dir) / "ubigeos")  # rotula por ubigeo, no por el nombre del snapshot
    for _, s in leer_snapshots(Path(data_dir) / "snapshots"):
        m, t = s["meta"], s["totales"]
        filas.append(
            {
                "cargo": m["cargo"],
                "ubigeo": m["ubigeo"],
                "distrito": nombres.get(normalizar6(m["ubigeo"]), m["distrito"]),
                "provincia": m["provincia"],
                "departamento": m["departamento"],
                "corte": pd.Timestamp(m["fecha_actualizacion"]),
                "actas": t["totalActas"],
                "contab": t["contabilizadas"],
                "jee": t["enviadasJee"],
                "pend": t["pendientesJee"],
            }
        )
    df = pd.DataFrame(filas)
    if not df.empty:
        df["corte"] = pd.to_datetime(df["corte"], utc=True)
    return df


def cargar_vistos(data_dir: Path) -> dict:
    """Ultimo corte comprobado por unidad ('cargo:ubigeo' -> fecha ISO), tomado del checkpoint del poller."""
    ruta = Path(data_dir) / "estado.json"
    if not ruta.exists():
        return {}
    return json.loads(ruta.read_text(encoding="utf-8")).get("unidades", {})


def ultimo_por_unidad(df: pd.DataFrame, vistos: dict | None = None) -> pd.DataFrame:
    ult = df.sort_values("corte").groupby(["cargo", "ubigeo"], as_index=False).tail(1).reset_index(drop=True)
    ult["visto"] = pd.to_datetime(
        [(vistos or {}).get(f"{c}:{u}") for c, u in zip(ult["cargo"], ult["ubigeo"])], utc=True
    )
    return ult


def formatear_fechas(df: pd.DataFrame, columnas: list) -> pd.DataFrame:
    """Copia para imprimir con las fechas como 'MM-DD HH:MM' (UTC)."""
    out = df.copy()
    for c in columnas:
        if c in out.columns:
            out[c] = out[c].dt.strftime("%m-%d %H:%M")
    return out


def avance(ult: pd.DataFrame) -> pd.DataFrame:
    g = (
        ult.groupby(["cargo", "departamento"])
        .agg(
            distritos=("ubigeo", "nunique"),
            actas=("actas", "sum"),
            contabilizadas=("contab", "sum"),
            enviadas_jee=("jee", "sum"),
            pendientes=("pend", "sum"),
            ultimo_cambio_mas_viejo=("corte", "min"),
            ultimo_cambio_mas_nuevo=("corte", "max"),
            verificado_mas_viejo=("visto", "min"),
            verificado_mas_nuevo=("visto", "max"),
        )
        .reset_index()
    )
    g["pct_contabilizado"] = (g["contabilizadas"] / g["actas"] * 100).round(2)
    g["pct_en_jee"] = (g["enviadas_jee"] / g["actas"] * 100).round(2)
    return g


def serie_jee(df: pd.DataFrame) -> pd.DataFrame:
    """Total de actas en JEE (y contabilizadas) por cargo y departamento en cada corte en que algo cambio."""
    salida = []
    for (cargo, dep), g in df.groupby(["cargo", "departamento"]):
        ancho = {}
        for campo in ("jee", "contab", "actas"):
            p = g.pivot_table(index="corte", columns="ubigeo", values=campo, aggfunc="last").sort_index().ffill()
            ancho[campo] = p.dropna()  # solo cortes en que todos los distritos ya tenian dato
        for corte in ancho["jee"].index:
            salida.append(
                {
                    "cargo": cargo,
                    "departamento": dep,
                    "corte": corte,
                    "actas": int(ancho["actas"].loc[corte].sum()),
                    "contabilizadas": int(ancho["contab"].loc[corte].sum()),
                    "enviadas_jee": int(ancho["jee"].loc[corte].sum()),
                    "distritos": int(ancho["jee"].shape[1]),
                }
            )
    return pd.DataFrame(salida)


def eventos_cambio(serie: pd.DataFrame) -> pd.DataFrame:
    """Cada cambio del total de actas en JEE entre dos capturas consecutivas de un grupo.

    OJO: el cambio ocurrio en algun momento ENTRE `corte_previo` y `corte_nuevo`; si hay horas o dias entre ambos,
    no se sabe cuando exactamente dentro de esa ventana (por eso se muestra `horas_entre_capturas`)."""
    filas = []
    for (cargo, dep), g in serie.groupby(["cargo", "departamento"]):
        g = g.sort_values("corte").reset_index(drop=True)
        for i in range(1, len(g)):
            a, b = g.iloc[i - 1], g.iloc[i]
            d_jee = int(b["enviadas_jee"] - a["enviadas_jee"])
            if d_jee != 0:
                filas.append(
                    {
                        "cargo": cargo,
                        "departamento": dep,
                        "corte_previo": a["corte"],
                        "corte_nuevo": b["corte"],
                        "horas_entre_capturas": round((b["corte"] - a["corte"]).total_seconds() / 3600, 1),
                        "delta_jee": d_jee,
                        "delta_contabilizadas": int(b["contabilizadas"] - a["contabilizadas"]),
                    }
                )
    return pd.DataFrame(filas)


def resumen_serie(serie: pd.DataFrame) -> pd.DataFrame:
    filas = []
    for (cargo, dep), g in serie.groupby(["cargo", "departamento"]):
        g = g.sort_values("corte")
        a, b = g.iloc[0], g.iloc[-1]
        filas.append(
            {
                "cargo": cargo,
                "departamento": dep,
                "desde": a["corte"],
                "hasta": b["corte"],
                "jee_inicial": a["enviadas_jee"],
                "jee_final": b["enviadas_jee"],
                "cambio_jee": b["enviadas_jee"] - a["enviadas_jee"],
                "contab_inicial": a["contabilizadas"],
                "contab_final": b["contabilizadas"],
                "cortes_con_cambio": int((g["enviadas_jee"].diff().fillna(0) != 0).sum()),
            }
        )
    return pd.DataFrame(filas)


def graficar(av: pd.DataFrame, serie: pd.DataFrame, salida: Path, corte: str) -> list:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    hechos = []
    # 1) porcentaje de actas en JEE por departamento y cargo
    piv = av.pivot(index="departamento", columns="cargo", values="pct_en_jee")
    ax = piv.plot(kind="barh", figsize=(8, 5))
    ax.set_xlabel("% de actas enviadas al JEE (\u00faltimo corte de cada distrito)")
    ax.set_title(f"Actas en JEE por departamento y cargo\nResultados parciales, verificados hasta {corte}")
    plt.tight_layout()
    ruta = salida / "01_pct_en_jee.png"
    plt.savefig(ruta, dpi=130)
    plt.close()
    hechos.append(ruta)
    # 2) serie de actas en JEE en el tiempo, un panel por cargo
    if not serie.empty:
        cargos = sorted(serie["cargo"].unique())
        fig, axes = plt.subplots(len(cargos), 1, figsize=(9, 3.2 * len(cargos)), sharex=True, squeeze=False)
        verificado = av.set_index(["cargo", "departamento"])["verificado_mas_viejo"]
        for ax, cargo in zip(axes[:, 0], cargos):
            for dep, g in serie[serie["cargo"] == cargo].groupby("departamento"):
                g = g.sort_values("corte")
                pct = g["enviadas_jee"] / g["actas"] * 100
                (linea,) = ax.step(g["corte"], pct, where="post", marker=".", markersize=4, label=dep)
                fin = verificado.get((cargo, dep))  # ultimo corte en que TODOS los distritos del grupo se comprobaron
                if pd.notna(fin) and fin > g["corte"].iloc[-1]:
                    ax.plot([g["corte"].iloc[-1], fin], [pct.iloc[-1]] * 2, ls=":", color=linea.get_color())
            ax.set_title(f"Actas enviadas al JEE - {cargo}")
            ax.set_ylabel("% de actas")
            ax.legend(fontsize=7)
            ax.tick_params(axis="x", labelrotation=25, labelbottom=True)
        axes[-1, 0].xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
        axes[-1, 0].set_xlabel("corte (UTC) | puntos: capturas guardadas | punteado: verificado sin cambios")
        fig.suptitle(
            f"Actas enviadas al JEE en el tiempo (% del total de actas)\nResultados parciales, verificados hasta {corte}",
            fontsize=11,
        )
        plt.tight_layout()
        ruta = salida / "01_serie_actas_jee.png"
        plt.savefig(ruta, dpi=130)
        plt.close()
        hechos.append(ruta)
    return hechos


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--sin-graficos", action="store_true", help="no genera graficos: escribe solo tablas y CSV")
    ap.add_argument(
        "--salida",
        default=str(DIR_SALIDAS),
        help="carpeta donde se escriben los CSV y graficos (por defecto analisis/salidas)",
    )
    args = ap.parse_args(argv)

    df = cargar(Path(args.data_dir))
    if df.empty:
        print("No hay snapshots en", Path(args.data_dir) / "snapshots")
        return 1
    salida = Path(args.salida)
    salida.mkdir(parents=True, exist_ok=True)
    ult = ultimo_por_unidad(df, cargar_vistos(Path(args.data_dir)))
    print(
        f"Snapshots: {len(df)} | unidades (cargo x distrito): {len(ult)} | "
        f"cortes entre {df['corte'].min():%Y-%m-%d %H:%M} y {df['corte'].max():%Y-%m-%d %H:%M} UTC"
    )

    av = avance(ult)
    ref = av["verificado_mas_nuevo"].max()
    corte = f"{(ref if pd.notna(ref) else df['corte'].max()):%Y-%m-%d %H:%M} UTC"
    av.to_csv(salida / "01_avance_por_cargo_departamento.csv", index=False, encoding="utf-8")
    print("\n== Pregunta 1: avance de actas (ultimo corte de cada distrito; resultados parciales) ==")
    cols_f = ["ultimo_cambio_mas_viejo", "ultimo_cambio_mas_nuevo", "verificado_mas_viejo", "verificado_mas_nuevo"]
    print(formatear_fechas(av, cols_f).to_string(index=False))
    print("(fechas en UTC; `verificado_*` viene de data/estado.json: si esta vacio, ese checkpoint no existe)")

    sin_ninguna = ult[(ult["contab"] == 0) & (ult["actas"] > 0)]
    if not sin_ninguna.empty:
        print("\n== Distritos sin ninguna acta contabilizada (se muestran tal cual) ==")
        print(
            sin_ninguna.sort_values(["cargo", "departamento", "distrito"])[
                ["cargo", "departamento", "provincia", "distrito", "actas", "contab", "jee", "pend"]
            ].to_string(index=False)
        )
        sin_ninguna.to_csv(salida / "01_distritos_sin_actas_contabilizadas.csv", index=False, encoding="utf-8")

    ult["fuera"] = ult["jee"] + ult["pend"]
    top = ult[ult["fuera"] > 0].sort_values(["cargo", "fuera"], ascending=[True, False])
    top.to_csv(salida / "01_distritos_con_actas_en_jee.csv", index=False, encoding="utf-8")
    for cargo, g in top.groupby("cargo"):
        print(f"\n== Distritos con mas actas en JEE - {cargo} ==")
        print(
            formatear_fechas(g.head(args.top), ["corte", "visto"])[
                ["departamento", "provincia", "distrito", "actas", "contab", "jee", "pend", "corte", "visto"]
            ].to_string(index=False)
        )

    serie = serie_jee(df)
    serie.to_csv(salida / "01_serie_actas_jee.csv", index=False, encoding="utf-8")
    eventos = eventos_cambio(serie) if not serie.empty else pd.DataFrame()
    if not eventos.empty:
        eventos.to_csv(salida / "01_eventos_de_cambio_jee.csv", index=False, encoding="utf-8")
    print("\n== Pregunta 2: cambio en el total de actas en JEE entre la primera y la ultima captura ==")
    if serie.empty:
        print("(no hay cortes con cobertura completa del grupo)")
    else:
        rs = resumen_serie(serie)
        print(formatear_fechas(rs, ["desde", "hasta"]).to_string(index=False))
        if not eventos.empty:
            print("\n== Eventos de cambio del total en JEE (el cambio ocurrio entre las dos capturas indicadas) ==")
            print(
                formatear_fechas(eventos, ["corte_previo", "corte_nuevo"])
                .sort_values("delta_jee")
                .head(args.top * 2)
                .to_string(index=False)
            )
    if args.sin_graficos:
        print("(graficos omitidos por --sin-graficos)")
    else:
        for ruta in graficar(av, serie, salida, corte):
            print("Grafico:", ruta)
    print("\nArchivos en", salida)
    for ruta in sorted(salida.glob("01_*")):
        print("  ", ruta.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
