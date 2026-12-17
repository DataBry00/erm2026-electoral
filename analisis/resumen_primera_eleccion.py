"""Resumen de la primera eleccion por region, para el historial de la pagina de la segunda eleccion.

Lee los snapshots de la primera eleccion (data/snapshots) y guarda un archivo pequeno y versionado: los datos crudos no
se versionan y ONPE ya no sirve la primera eleccion por el mismo endpoint.

Uso (desde la carpeta del proyecto):
    python analisis/resumen_primera_eleccion.py
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import mapa_nacional

DESTINO = Path(__file__).with_name("datos") / "primera_eleccion_regional.json"
CORTE_MAXIMO = "2026-12-01"  # la segunda eleccion se descargo desde el 7-dic; los datos de la primera son anteriores
ESQUEMA = 1


def cortes_fuera_de_rango(snapshots: dict, corte_maximo: str = CORTE_MAXIMO) -> list[str]:
    """Ubigeos cuyo ultimo corte es posterior al limite: delatan datos de la segunda eleccion mezclados."""
    return sorted(
        ubigeo for (_, ubigeo), snap in snapshots.items() if snap["meta"]["fecha_actualizacion"][:10] > corte_maximo
    )


def construir_resumen(base: dict, resultados: dict, generado: str) -> dict:
    """Resumen por region (codigo del mapa base) con el ranking completo; omite las regiones sin votos."""
    regiones = {}
    for f in base["features"]:
        codigo = f["properties"]["codigo"]
        res = resultados.get(codigo)
        if not res:
            continue
        lima = codigo == mapa_nacional.LIMA_METROPOLITANA
        regiones[codigo] = {
            "nombre": f["properties"]["nombre"],
            "cargo": "Alcalde provincial" if lima else "Gobernador regional",
            "va_a_segunda": bool(mapa_nacional.va_a_segunda_eleccion(codigo, res)),
            "distritos": res["distritos"],
            "votos_validos": res["votos_validos"],
            "actas_contabilizadas": res["actas_contabilizadas"],
            "actas_totales": res["actas_totales"],
            "corte": res["corte_max"],
            "ranking": [
                {"agrupacion": r["agrupacion"], "votos": r["votos"], "pct": round(r["pct"], 3)} for r in res["ranking"]
            ],
        }
    return {
        "esquema": ESQUEMA,
        "eleccion": "Primera eleccion (ERM2026)",
        "fuente": "snapshots de ONPE (data/snapshots)",
        "generado": generado,
        "regiones": regiones,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Guarda el resumen de la primera eleccion por region.")
    ap.add_argument("--data-dir", default="data", help="carpeta de datos de la primera eleccion (por defecto data)")
    ap.add_argument("--geojson", default=None, help="por defecto <data-dir>/geo/peru_base.geojson")
    ap.add_argument("--salida", type=Path, default=DESTINO, help="archivo JSON de salida")
    args = ap.parse_args(argv)

    data_dir = Path(args.data_dir)
    ruta_base = Path(args.geojson) if args.geojson else data_dir / "geo" / "peru_base.geojson"
    try:
        base = json.loads(ruta_base.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"No existe el mapa base {ruta_base}.")
        return 2
    snapshots = mapa_nacional.ultimos_snapshots(data_dir / "snapshots")
    if not snapshots:
        print(f"No hay snapshots en {data_dir / 'snapshots'}.")
        return 1
    fuera = cortes_fuera_de_rango(snapshots)
    if fuera:
        print(
            f"{len(fuera)} distritos tienen cortes posteriores al {CORTE_MAXIMO} (p. ej. {fuera[:3]}): "
            "parecen datos de la segunda eleccion. No se escribe nada."
        )
        return 3
    resultados = mapa_nacional.resultados_por_region(base, snapshots)
    resumen = construir_resumen(base, resultados, date.today().isoformat())
    args.salida.parent.mkdir(parents=True, exist_ok=True)
    args.salida.write_text(json.dumps(resumen, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    regiones = resumen["regiones"]
    va = [c for c, r in regiones.items() if r["va_a_segunda"]]
    print(f"Regiones con resultados: {len(regiones)} | van a segunda eleccion: {len(va)}")
    for codigo in va:
        r = regiones[codigo]
        (a, b) = (r["ranking"][0], r["ranking"][1])
        print(
            f"  {r['nombre']:<14} {mapa_nacional.estilo_partido(a['agrupacion'])[0]} {a['pct']:.1f} % | "
            f"{mapa_nacional.estilo_partido(b['agrupacion'])[0]} {b['pct']:.1f} %"
        )
    print(f"Escrito: {args.salida} ({args.salida.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
