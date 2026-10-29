"""Analytics ERM2026: consolida los snapshots del poller y calcula evolucion y rankings.

Uso:
    python -m erm2026.analytics                 # lee data/snapshots y escribe data/consolidado_votos.csv
    python -m erm2026.analytics --cargo provincial --top 8

Cada fila del consolidado es: un corte (fecha_actualizacion del servidor) x cargo x distrito x agrupacion.
Las filas de votos en blanco y nulos se marcan (es_blanco / es_nulo) y se excluyen de los rankings.

Rupturas de serie: si los votos de una agrupacion BAJAN entre dos cortes consecutivos del mismo distrito y cargo
(los votos acumulados normalmente solo suben), se registra en data/rupturas.csv y la columna `ruptura_serie` del
consolidado marca esa serie. Se informa tambien cuanto subieron los nulos en el mismo intervalo como evidencia.
La causa no se asume: queda "por confirmar".
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from .constantes import CARGOS, CODIGO_BLANCO, CODIGO_NULO
from .snapshots import leer_snapshots
from .ubigeos import normalizar6, tabla_nombres


def cargar_snapshots(directorio: Path, nombres: dict | None = None) -> pd.DataFrame:
    """Aplana todos los snapshots en un DataFrame tidy. Vacio si no hay archivos.

    `nombres` ({ubigeo: distrito}, ver `ubigeos.tabla_nombres`) rotula cada distrito por su ubigeo y no por el nombre
    guardado en el snapshot, que puede ser anterior al parche de nombres."""
    nombres = nombres or {}
    registros = []
    for ruta, snap in leer_snapshots(directorio):
        meta, tot = snap["meta"], snap["totales"]
        for fila in snap["participantes"]:
            codigo = str(fila["codigoAgrupacionPolitica"])
            registros.append(
                {
                    "fecha_actualizacion": meta["fecha_actualizacion"],
                    "cargo": meta["cargo"],
                    "id_eleccion": meta["id_eleccion"],
                    "ubigeo": meta["ubigeo"],
                    "distrito": nombres.get(normalizar6(meta["ubigeo"]), meta["distrito"]),
                    "codigo_agrupacion": codigo,
                    "agrupacion": fila["nombreAgrupacionPolitica"],
                    "votos": fila["totalVotosValidos"],  # en esta API es el conteo de la fila
                    "pct_validos": fila.get("porcentajeVotosValidos"),
                    "pct_emitidos": fila.get("porcentajeVotosEmitidos"),
                    "es_blanco": codigo == CODIGO_BLANCO,
                    "es_nulo": codigo == CODIGO_NULO,
                    "actas_contabilizadas_pct": tot["actasContabilizadas"],
                    "total_actas": tot["totalActas"],
                    "votos_emitidos_distrito": tot["totalVotosEmitidos"],
                    "con_problemas": bool(snap["problemas"]),
                    "con_error": any("[ERROR]" in str(x) for x in snap["problemas"]),
                    "archivo": ruta.name,
                }
            )
    df = pd.DataFrame(registros)
    if df.empty:
        return df
    df["fecha_actualizacion"] = pd.to_datetime(df["fecha_actualizacion"], utc=True)
    df["votos"] = pd.to_numeric(df["votos"], errors="coerce").astype("Int64")
    return df.sort_values(
        ["cargo", "ubigeo", "fecha_actualizacion", "votos"], ascending=[True, True, True, False]
    ).reset_index(drop=True)


def solo_agrupaciones(df: pd.DataFrame) -> pd.DataFrame:
    return df[~(df["es_blanco"] | df["es_nulo"])]


NOTA_RUPTURA = "caida de votos entre cortes consecutivos (causa por confirmar)"
COLUMNAS_RUPTURA = [
    "cargo",
    "ubigeo",
    "distrito",
    "codigo_agrupacion",
    "agrupacion",
    "corte_previo",
    "corte_actual",
    "votos_previo",
    "votos_actual",
    "dif_votos",
    "nulos_dif",
    "coincide_con_nulos",
    "emitidos_dif",
    "ausente_en_corte_actual",
    "nota",
]


def _ent(x) -> int:
    """Entero seguro: los votos son Int64 anulable y un NA cuenta como 0."""
    return 0 if pd.isna(x) else int(x)


def detectar_rupturas(df: pd.DataFrame) -> pd.DataFrame:
    """Series (cargo, distrito, agrupacion) cuyos votos BAJAN entre dos cortes consecutivos.

    Los votos acumulados normalmente solo suben, asi que una baja es una ruptura de la serie: comparar el antes y
    el despues de esa baja no mide un cambio real de votos. No se asume la causa; se reporta cuanto subieron los
    nulos del distrito en el mismo intervalo (`nulos_dif`) y si coincide exactamente con la baja
    (`coincide_con_nulos`). Si la fila de la agrupacion desaparece en el corte actual, `ausente_en_corte_actual`.
    Solo se revisan agrupaciones (sin blancos ni nulos) presentes en el corte previo.
    """
    if df.empty:
        return pd.DataFrame(columns=COLUMNAS_RUPTURA)
    d = df.drop_duplicates(["cargo", "ubigeo", "fecha_actualizacion", "codigo_agrupacion"], keep="last")
    filas = []
    for (cargo, ubigeo), g in d.groupby(["cargo", "ubigeo"]):
        cortes = sorted(g["fecha_actualizacion"].unique())
        for previo, actual in zip(cortes, cortes[1:]):
            a, b = g[g["fecha_actualizacion"] == previo], g[g["fecha_actualizacion"] == actual]
            va, vb = (
                solo_agrupaciones(a).set_index("codigo_agrupacion"),
                solo_agrupaciones(b).set_index("codigo_agrupacion"),
            )
            nulos_dif = _ent(b.loc[b["es_nulo"], "votos"].sum()) - _ent(a.loc[a["es_nulo"], "votos"].sum())
            emitidos_dif = _ent(b["votos_emitidos_distrito"].iloc[0]) - _ent(a["votos_emitidos_distrito"].iloc[0])
            for cod in va.index:
                v0 = _ent(va.loc[cod, "votos"])
                v1 = _ent(vb.loc[cod, "votos"]) if cod in vb.index else 0
                if v1 >= v0:
                    continue
                filas.append(
                    {
                        "cargo": cargo,
                        "ubigeo": ubigeo,
                        "distrito": g["distrito"].iloc[0],
                        "codigo_agrupacion": cod,
                        "agrupacion": va.loc[cod, "agrupacion"],
                        "corte_previo": previo,
                        "corte_actual": actual,
                        "votos_previo": v0,
                        "votos_actual": v1,
                        "dif_votos": v1 - v0,
                        "nulos_dif": nulos_dif,
                        "coincide_con_nulos": nulos_dif == v0 - v1,
                        "emitidos_dif": emitidos_dif,
                        "ausente_en_corte_actual": cod not in vb.index,
                        "nota": NOTA_RUPTURA,
                    }
                )
    out = pd.DataFrame(filas, columns=COLUMNAS_RUPTURA)
    return out.sort_values(["cargo", "ubigeo", "corte_actual"]).reset_index(drop=True) if not out.empty else out


def marcar_rupturas(df: pd.DataFrame, rupturas: pd.DataFrame | None = None) -> pd.DataFrame:
    """Copia de `df` con `ruptura_serie` = True en TODAS las filas de una serie (cargo, distrito, agrupacion) rota."""
    rup = detectar_rupturas(df) if rupturas is None else rupturas
    claves = set(zip(rup["cargo"], rup["ubigeo"], rup["codigo_agrupacion"]))
    out = df.copy()
    out["ruptura_serie"] = [k in claves for k in zip(out["cargo"], out["ubigeo"], out["codigo_agrupacion"])]
    return out


def evolucion_por_distrito(df: pd.DataFrame, cargo: str, rupturas: pd.DataFrame | None = None) -> pd.DataFrame:
    """Para cada distrito compara su primer y ultimo corte (del MISMO distrito y cargo).

    El distrito se identifica por ubigeo y las agrupaciones por su codigo: un nombre que cambie entre cortes
    (p. ej. por el parche de nombres) no parte la serie. El nombre mostrado es el del corte mas reciente.
    `cruza_ruptura` = True si esa serie tiene una ruptura entre ambos cortes: la diferencia no es un cambio real.
    """
    rup = detectar_rupturas(df) if rupturas is None else rupturas
    rup = rup[rup["cargo"] == cargo]
    rotas = set(zip(rup["ubigeo"], rup["codigo_agrupacion"]))
    d = solo_agrupaciones(df[df["cargo"] == cargo])
    filas = []
    for ubigeo, g in d.groupby("ubigeo"):
        cortes = sorted(g["fecha_actualizacion"].unique())
        if len(cortes) < 2:
            continue
        distrito = g.sort_values("fecha_actualizacion")["distrito"].iloc[-1]
        ini = g[g["fecha_actualizacion"] == cortes[0]].set_index("codigo_agrupacion")
        fin = g[g["fecha_actualizacion"] == cortes[-1]].set_index("codigo_agrupacion")
        for cod in ini.index.intersection(fin.index):
            v0, v1 = _ent(ini.loc[cod, "votos"]), _ent(fin.loc[cod, "votos"])
            filas.append(
                {
                    "ubigeo": ubigeo,
                    "distrito": distrito,
                    "agrupacion": fin.loc[cod, "agrupacion"],
                    "corte_inicial": cortes[0],
                    "corte_final": cortes[-1],
                    "votos_inicial": v0,
                    "votos_final": v1,
                    "dif_votos": v1 - v0,
                    "pct_inicial": ini.loc[cod, "pct_validos"],
                    "pct_final": fin.loc[cod, "pct_validos"],
                    "cruza_ruptura": (ubigeo, cod) in rotas,
                }
            )
    out = pd.DataFrame(filas)
    return out.sort_values("dif_votos", ascending=False).reset_index(drop=True) if not out.empty else out


def ranking_ultimo_corte(df: pd.DataFrame, cargo: str, rupturas: pd.DataFrame | None = None) -> pd.DataFrame:
    """Suma, por agrupacion, el ULTIMO corte de cada distrito (los distritos disponibles en los snapshots).

    `distritos_con_ruptura` cuenta los distritos de la suma cuya serie de esa agrupacion tiene una ruptura detectada;
    los demas distritos pueden no tenerla porque nunca se rompio o porque solo hay un corte para compararlos.
    """
    d = solo_agrupaciones(df[df["cargo"] == cargo])
    if d.empty:
        return d
    rup = detectar_rupturas(df) if rupturas is None else rupturas
    claves = set(zip(rup["cargo"], rup["ubigeo"], rup["codigo_agrupacion"]))
    ultimo = d.groupby("ubigeo")["fecha_actualizacion"].transform("max")
    d = d[d["fecha_actualizacion"] == ultimo].copy()
    d["_ruptura"] = [(cargo, u, c) in claves for u, c in zip(d["ubigeo"], d["codigo_agrupacion"])]
    r = d.groupby(["codigo_agrupacion", "agrupacion"], as_index=False).agg(
        votos=("votos", "sum"), distritos=("ubigeo", "nunique"), distritos_con_ruptura=("_ruptura", "sum")
    )
    r["pct_sobre_validos_cubiertos"] = (r["votos"] / r["votos"].sum() * 100).round(3)
    return r.sort_values("votos", ascending=False).reset_index(drop=True)


def distritos_sin_votos(df: pd.DataFrame, cargo: str) -> pd.DataFrame:
    """Distritos cuyo ultimo corte no tiene ni un voto en las agrupaciones (blancos y nulos aparte).

    No se excluyen ni se corrigen: se muestran tal cual, con 0 votos y las actas contabilizadas que reporta ONPE,
    sin atribuirles una causa. Siguen contando en la columna `distritos` de `ranking_ultimo_corte`."""
    columnas = ["ubigeo", "distrito", "votos", "actas_contabilizadas_pct"]
    d = df[df["cargo"] == cargo]
    if d.empty:
        return pd.DataFrame(columns=columnas)
    ultimo = d.groupby("ubigeo")["fecha_actualizacion"].transform("max")
    g = (
        solo_agrupaciones(d[d["fecha_actualizacion"] == ultimo])
        .groupby(["ubigeo", "distrito"], as_index=False)
        .agg(votos=("votos", "sum"), actas_contabilizadas_pct=("actas_contabilizadas_pct", "first"))
    )
    return g[g["votos"] == 0].reset_index(drop=True)[columnas]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--cargo", choices=CARGOS, help="limitar el reporte a un cargo")
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args(argv)

    data = Path(args.data_dir)
    df = cargar_snapshots(data / "snapshots", tabla_nombres(data / "ubigeos"))
    if df.empty:
        print("No hay snapshots en", data / "snapshots", "- ejecuta primero: python -m erm2026.poller --una-vez")
        return 1
    print(
        f"Registros: {len(df)} | cortes: {df['fecha_actualizacion'].nunique()} | "
        f"distritos: {df['ubigeo'].nunique()} | cargos: {sorted(df['cargo'].unique())}"
    )
    if df["con_problemas"].any():
        n_err = df.loc[df["con_error"], "archivo"].nunique()
        n_avi = df.loc[df["con_problemas"] & ~df["con_error"], "archivo"].nunique()
        print(
            f"AVISO: {n_err} snapshot(s) con ERROR de validacion y {n_avi} solo con AVISO "
            f"(revisa el campo 'problemas')."
        )
    rup = detectar_rupturas(df)
    df = marcar_rupturas(df, rup)
    vista = rup if not args.cargo else rup[rup["cargo"] == args.cargo]
    if not vista.empty:
        res = (
            vista.groupby(["cargo", "agrupacion"])
            .agg(
                distritos=("ubigeo", "nunique"),
                votos_caidos=("dif_votos", lambda x: -int(x.sum())),
                coinciden_con_nulos=("coincide_con_nulos", "sum"),
            )
            .reset_index()
        )
        print(f"\nAVISO: {len(vista)} serie(s) distrito-agrupacion con ruptura: {NOTA_RUPTURA}.")
        print("Las diferencias que cruzan una ruptura no son cambios reales de votos. Detalle: rupturas.csv")
        print(res.to_string(index=False))
    for cargo in [args.cargo] if args.cargo else sorted(df["cargo"].unique()):
        print(f"\n== Ranking {cargo} (ultimo corte de cada distrito cargado) ==")
        print(ranking_ultimo_corte(df, cargo, rup).head(args.top).to_string(index=False))
        sv = distritos_sin_votos(df, cargo)
        if not sv.empty:
            print(
                f"\n== Distritos sin votos contabilizados en {cargo} (ultimo corte; se muestran tal cual, con 0 votos) =="
            )
            print(sv.to_string(index=False))
            print("Siguen contando en la columna 'distritos' del ranking, con 0 votos.")
        ev = evolucion_por_distrito(df, cargo, rup)
        if ev.empty:
            print("(se necesitan al menos 2 cortes del mismo distrito para calcular evolucion)")
        else:
            print(f"\n== Mayores cambios {cargo} (primer vs ultimo corte, por distrito) ==")
            print(
                ev.head(args.top)[
                    ["distrito", "agrupacion", "dif_votos", "pct_inicial", "pct_final", "cruza_ruptura"]
                ].to_string(index=False)
            )
    salida = data / "consolidado_votos.csv"
    df.to_csv(salida, index=False, encoding="utf-8")
    rup.to_csv(data / "rupturas.csv", index=False, encoding="utf-8")
    print(f"\nDataset consolidado: {salida} | rupturas: {data / 'rupturas.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
