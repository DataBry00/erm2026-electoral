"""Compara la primera y la segunda elección regional con los datos de docs/segunda-eleccion.html.

Uso: python analisis/comparar_elecciones.py [--pagina RUTA] [--salida CARPETA]
Porcentajes sobre votos válidos. La comparación no dice de quién vinieron los votos.
"""

import argparse
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd


def leer_datos(pagina: Path) -> dict:
    html = pagina.read_text(encoding="utf-8")
    m = re.search(r'<script id="datos" type="application/json">(.*?)</script>', html, re.DOTALL)
    if not m:
        raise SystemExit(f"No hay datos incrustados en {pagina}")
    return json.loads(m.group(1))


def comparar(datos: dict) -> pd.DataFrame:
    filas = []
    for u in datos["nacional"]["unidades"]:
        if not u.get("f") or not u.get("h"):
            continue  # región sin segunda elección
        segunda = u["f"]["top"]
        primera = u["h"]["f"]["top"]
        previo = {t["p"]: t["pct"] for t in primera}
        ganador, otro = segunda[0], segunda[1]
        filas.append(
            {
                "region": u["n"],
                "ganador": ganador["p"],
                "pct_ganador_1a": previo[ganador["p"]],
                "pct_ganador_2a": ganador["pct"],
                "segundo": otro["p"],
                "pct_segundo_1a": previo[otro["p"]],
                "pct_segundo_2a": otro["pct"],
                "lider_1a": primera[0]["p"],
                "remontada": ganador["p"] != primera[0]["p"],
                "margen_2a_pp": round(ganador["pct"] - otro["pct"], 2),
            }
        )
    tabla = pd.DataFrame(filas)
    for quien in ("ganador", "segundo"):
        tabla[f"cambio_{quien}_pp"] = (tabla[f"pct_{quien}_2a"] - tabla[f"pct_{quien}_1a"]).round(2)
    return tabla.sort_values("margen_2a_pp").reset_index(drop=True)


def graficar(tabla: pd.DataFrame, destino: Path) -> None:
    fig, ax = plt.subplots(figsize=(9, 7))
    y = range(len(tabla))
    colores = ["#d1495b" if r else "#2e6f95" for r in tabla["remontada"]]
    ax.barh(y, tabla["margen_2a_pp"], color=colores)
    ax.set_yticks(y, tabla["region"])
    ax.invert_yaxis()
    ax.bar_label(ax.containers[0], fmt="%.1f", padding=3, fontsize=8)
    ax.set_xlabel("Margen final (puntos porcentuales de votos válidos)")
    ax.set_title("Segunda elección regional: margen final y remontadas")
    marcas = [plt.Rectangle((0, 0), 1, 1, color=c) for c in ("#d1495b", "#2e6f95")]
    ax.legend(marcas, ["Ganó quien no iba primero", "Ganó el líder de la primera"], loc="center right")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(destino, dpi=150)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pagina", type=Path, default=Path("docs/segunda-eleccion.html"))
    ap.add_argument("--salida", type=Path, default=Path("analisis/salidas"))
    args = ap.parse_args()
    tabla = comparar(leer_datos(args.pagina))
    args.salida.mkdir(parents=True, exist_ok=True)
    tabla.to_csv(args.salida / "06_comparacion_elecciones.csv", index=False)
    graficar(tabla, args.salida / "06_margen_y_remontadas.png")
    print(f"Regiones comparadas: {len(tabla)} | remontadas: {int(tabla['remontada'].sum())}")
    columnas = ["region", "remontada", "cambio_ganador_pp", "cambio_segundo_pp", "margen_2a_pp"]
    print(tabla[columnas].to_string(index=False))


if __name__ == "__main__":
    main()
