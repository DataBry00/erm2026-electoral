"""Construye el mapa base de Peru (data/geo/peru_base.geojson) desde los GeoJSON oficiales de ONPE.

Uso (desde la carpeta del proyecto, con el venv activo):
    python analisis/construir_mapa_base.py --comprobar      # regenera en memoria y compara con el archivo versionado
    python analisis/construir_mapa_base.py --sobrescribir   # regenera y reemplaza data/geo/peru_base.geojson
    python analisis/construir_mapa_base.py --salida /tmp/peru_base_nuevo.geojson

Que hace: baja el GeoJSON de cada departamento (25 peticiones; quedan en data/geo/departamento_<codigo>.geojson)
y el de la provincia de Lima (data/geo/provincia_140100.geojson), une las provincias de cada departamento y
simplifica el contorno. El resultado tiene 26 regiones: los 24 departamentos y el Callao, con Lima partida en
`140000` (Lima region = departamento menos la provincia de Lima) y `140100` (Lima Metropolitana).

Como se construye (para que el resultado sea reproducible):
  * Cada geometria se repara con make_valid antes de unirla: el GeoJSON de ONPE trae poligonos invalidos.
  * Se simplifica con tolerancia 0.005 grados (unos 500 m), sin conservar la topologia, y se redondea a 4 decimales.
  * Lima region se calcula restando la provincia de Lima ANTES de simplificar; restar despues deja fragmentos sueltos.
  * La etiqueta de cada region es el punto representativo de la geometria ya simplificada.
  * Nombres y abreviaturas no salen de la descarga: estan fijos en REGIONES.

Si el archivo de destino ya existe, no se toca salvo que se pase --sobrescribir. Con --comprobar nunca se escribe:
se compara la regeneracion con el archivo (mismas regiones, nombres y abreviaturas, area de la diferencia simetrica
por region y distancia de las etiquetas). El resultado es equivalente al versionado, no identico byte a byte.

Necesita shapely (esta en requirements.txt); mapa_nacional.py solo lee el archivo y no lo necesita.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from shapely import make_valid, set_precision
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.ops import unary_union

from erm2026.cliente_onpe import ClienteOnpe, ErrorOnpe
from erm2026.constantes import DIR_DATOS
from erm2026.geo import descargar_geojson

TOLERANCIA = 0.005  # grados de longitud/latitud
DECIMALES = 4
TOL_AREA = 0.005  # area maxima (grados cuadrados) de la diferencia simetrica por region al comprobar
TOL_ETIQUETA = 0.01  # distancia maxima (grados) entre etiquetas al comprobar

CODIGO_LIMA_REGION = "140000"
CODIGO_LIMA_METROPOLITANA = "140100"

# (codigo ONPE, nombre, abreviatura, tipo). Es la tabla del mapa versionado: no se puede derivar de la descarga.
REGIONES = (
    ("010000", "Amazonas", "AMA", "departamento"),
    ("020000", "Áncash", "ANC", "departamento"),
    ("030000", "Apurímac", "APU", "departamento"),
    ("040000", "Arequipa", "ARE", "departamento"),
    ("050000", "Ayacucho", "AYA", "departamento"),
    ("060000", "Cajamarca", "CAJ", "departamento"),
    ("070000", "Cusco", "CUS", "departamento"),
    ("080000", "Huancavelica", "HVC", "departamento"),
    ("090000", "Huánuco", "HUC", "departamento"),
    ("100000", "Ica", "ICA", "departamento"),
    ("110000", "Junín", "JUN", "departamento"),
    ("120000", "La Libertad", "LAL", "departamento"),
    ("130000", "Lambayeque", "LAM", "departamento"),
    ("140000", "Lima (región)", "LIM", "departamento"),
    ("140100", "Lima Metropolitana", "LMA", "provincia"),
    ("150000", "Loreto", "LOR", "departamento"),
    ("160000", "Madre de Dios", "MDD", "departamento"),
    ("170000", "Moquegua", "MOQ", "departamento"),
    ("180000", "Pasco", "PAS", "departamento"),
    ("190000", "Piura", "PIU", "departamento"),
    ("200000", "Puno", "PUN", "departamento"),
    ("210000", "San Martín", "SMA", "departamento"),
    ("220000", "Tacna", "TAC", "departamento"),
    ("230000", "Tumbes", "TUM", "departamento"),
    ("240000", "Callao", "CAL", "departamento"),
    ("250000", "Ucayali", "UCA", "departamento"),
)


def poligonos(g):
    """Deja solo poligonos: make_valid puede devolver colecciones con lineas o puntos sueltos."""
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    piezas = []
    for p in getattr(g, "geoms", []):
        q = poligonos(p)
        if not q.is_empty:
            piezas += [q] if q.geom_type == "Polygon" else list(q.geoms)
    if not piezas:
        return Polygon()
    return piezas[0] if len(piezas) == 1 else MultiPolygon(piezas)


def unir(geo: dict):
    """Une todas las features de un GeoJSON (las provincias de un departamento) en una sola geometria valida."""
    piezas = [make_valid(shape(f["geometry"])) for f in geo["features"] if f.get("geometry")]
    if not piezas:
        raise ErrorOnpe("el GeoJSON no trae geometrias")
    return poligonos(unary_union(piezas))


def reducir(g):
    """Simplifica y redondea a DECIMALES; el resultado es siempre un poligono valido."""
    simple = g.simplify(TOLERANCIA, preserve_topology=False)
    return poligonos(make_valid(set_precision(simple, 10**-DECIMALES)))


def _redondear(c):
    if c and isinstance(c[0], (int, float)):
        return [round(c[0], DECIMALES), round(c[1], DECIMALES)]
    return [_redondear(x) for x in c]


def construir(departamentos: dict, provincia_lima: dict) -> dict:
    """FeatureCollection de las 26 regiones. `departamentos` va por codigo; no hace peticiones ni toca el disco."""
    metropolitana = unir(provincia_lima)
    features = []
    for codigo, nombre, abrev, tipo in REGIONES:
        if codigo == CODIGO_LIMA_METROPOLITANA:
            crudo = metropolitana
        elif codigo == CODIGO_LIMA_REGION:
            crudo = poligonos(unir(departamentos[codigo]).difference(metropolitana))
        else:
            crudo = unir(departamentos[codigo])
        g = reducir(crudo)
        if g.is_empty or not g.is_valid:
            raise ErrorOnpe(f"la geometria de {nombre} ({codigo}) quedo vacia o invalida")
        punto = g.representative_point()
        geometria = mapping(g)
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "codigo": codigo,
                    "tipo": tipo,
                    "nombre": nombre,
                    "abrev": abrev,
                    "etiqueta_lon": round(punto.x, DECIMALES),
                    "etiqueta_lat": round(punto.y, DECIMALES),
                },
                "geometry": {"type": geometria["type"], "coordinates": _redondear(geometria["coordinates"])},
            }
        )
    return {"type": "FeatureCollection", "features": features}


def comparar(nuevo: dict, actual: dict) -> tuple[list[str], float, float]:
    """(problemas, mayor area de diferencia, mayor distancia de etiqueta) entre el mapa regenerado y el existente."""
    a = {f["properties"]["codigo"]: f for f in actual["features"]}
    n = {f["properties"]["codigo"]: f for f in nuevo["features"]}
    problemas = []
    if set(a) != set(n):
        problemas.append(f"regiones distintas: faltan {sorted(set(n) - set(a))}, sobran {sorted(set(a) - set(n))}")
    max_area = max_etiqueta = 0.0
    for codigo in sorted(set(a) & set(n)):
        pa, pn = a[codigo]["properties"], n[codigo]["properties"]
        for clave in ("nombre", "abrev", "tipo"):
            if pa.get(clave) != pn.get(clave):
                problemas.append(f"{codigo}: {clave} distinto ({pa.get(clave)!r} frente a {pn.get(clave)!r})")
        previo = poligonos(make_valid(shape(a[codigo]["geometry"])))
        area = previo.symmetric_difference(shape(n[codigo]["geometry"])).area
        dist = max(abs(pa["etiqueta_lon"] - pn["etiqueta_lon"]), abs(pa["etiqueta_lat"] - pn["etiqueta_lat"]))
        max_area, max_etiqueta = max(max_area, area), max(max_etiqueta, dist)
        if area > TOL_AREA:
            problemas.append(f"{codigo} {pn['nombre']}: la geometria difiere (area {area:.4f} > {TOL_AREA})")
        if dist > TOL_ETIQUETA:
            problemas.append(f"{codigo} {pn['nombre']}: la etiqueta se movio {dist:.4f} grados (> {TOL_ETIQUETA})")
    return problemas, max_area, max_etiqueta


def escribir(ruta: Path, texto: str) -> None:
    """Escritura atomica: se escribe a un temporal y se reemplaza, para no dejar un archivo a medias."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, ruta)


def obtener(ruta: Path, descargar, refrescar: bool) -> tuple[dict, bool]:
    """(GeoJSON, vino_de_cache). Usa el archivo en data/geo si existe y es legible; si no, lo descarga."""
    if ruta.exists() and not refrescar:
        try:
            geo = json.loads(ruta.read_text(encoding="utf-8"))
            if geo.get("features"):
                return geo, True
        except (OSError, ValueError):
            pass  # cache ilegible: se vuelve a bajar
    return descargar(), False


def bajar_departamento(cliente, codigo: str, ruta: Path) -> dict:
    geo = cliente.geodatos("departamentos", codigo)
    if not geo or not geo.get("features"):
        raise ErrorOnpe(f"No se pudo obtener el GeoJSON del departamento {codigo}")
    escribir(ruta, json.dumps(geo, ensure_ascii=False))
    return geo


def main(argv=None, cliente=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(DIR_DATOS))
    ap.add_argument("--salida", default=None, help="por defecto <data-dir>/geo/peru_base.geojson")
    ap.add_argument(
        "--comprobar", action="store_true", help="regenera en memoria y compara con el archivo de --salida; no escribe"
    )
    ap.add_argument("--sobrescribir", action="store_true", help="permite reemplazar el archivo de salida si ya existe")
    ap.add_argument("--refrescar", action="store_true", help="vuelve a bajar los GeoJSON aunque esten en data/geo")
    args = ap.parse_args(argv)

    geo_dir = Path(args.data_dir) / "geo"
    salida = Path(args.salida) if args.salida else geo_dir / "peru_base.geojson"
    if args.comprobar and not salida.exists():
        print(f"No existe {salida}: no hay con que comparar. Generalo sin --comprobar.")
        return 1
    if not args.comprobar and salida.exists() and not args.sobrescribir:
        print(f"Ya existe {salida}. Usa --comprobar para compararlo o --sobrescribir para reemplazarlo.")
        return 1

    cliente = cliente or ClienteOnpe()
    try:
        departamentos, desde_cache = {}, 0
        for codigo, _, _, tipo in REGIONES:
            if tipo != "departamento":
                continue
            ruta = geo_dir / f"departamento_{codigo}.geojson"
            geo, cache = obtener(ruta, lambda c=codigo, r=ruta: bajar_departamento(cliente, c, r), args.refrescar)
            departamentos[codigo] = geo
            desde_cache += cache
        ruta_lima = geo_dir / f"provincia_{CODIGO_LIMA_METROPOLITANA}.geojson"
        lima, cache = obtener(
            ruta_lima, lambda: descargar_geojson(cliente, CODIGO_LIMA_METROPOLITANA, ruta_lima), args.refrescar
        )
        desde_cache += cache
        nuevo = construir(departamentos, lima)
    except ErrorOnpe as exc:
        print(f"No se pudo construir el mapa base: {exc}")
        return 2

    total = len(departamentos) + 1
    print(f"GeoJSON de ONPE: {desde_cache} de {total} desde data/geo, {total - desde_cache} descargados.")
    if args.comprobar:
        problemas, max_area, max_etiqueta = comparar(nuevo, json.loads(salida.read_text(encoding="utf-8")))
        if problemas:
            print(f"El mapa regenerado NO coincide con {salida}:")
            for p in problemas:
                print("  -", p)
            return 1
        print(
            f"El mapa regenerado coincide con {salida} ({len(nuevo['features'])} regiones; mayor diferencia de area "
            f"{max_area:.4f}, de etiqueta {max_etiqueta:.4f} grados)."
        )
        return 0
    escribir(salida, json.dumps(nuevo, ensure_ascii=False, separators=(",", ":")))
    print(f"Mapa base escrito en {salida}: {len(nuevo['features'])} regiones.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
