"""Utilidades de ubigeos para datos del Estado peruano (ONPE, INEI, etc.).

Hechos verificados con capturas de ONPE (ERM2026, 12-oct-2026):
  * ONPE usa codigos de 6 digitos: DD0000 (departamento), DDPP00 (provincia), DDPPDD (distrito).
  * Algunas respuestas devuelven el departamento como entero sin cero inicial (040000 -> 40000).
  * Los codigos de ONPE NO coinciden con los de INEI, ni siquiera en departamento
    (ONPE: Lima 140000, Callao 240000; INEI: Lima 150000, Callao 070000). Por eso no se
    cruzan por sufijo de codigo.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from .constantes import DIR_UBIGEOS

log = logging.getLogger(__name__)

# Departamentos tal como los devuelve ONPE (/ubigeos/departamentos), 12-oct-2026.
ONPE_DEPARTAMENTOS = {
    "010000": "AMAZONAS",
    "020000": "ANCASH",
    "030000": "APURIMAC",
    "040000": "AREQUIPA",
    "050000": "AYACUCHO",
    "060000": "CAJAMARCA",
    "240000": "CALLAO",
    "070000": "CUSCO",
    "080000": "HUANCAVELICA",
    "090000": "HUANUCO",
    "100000": "ICA",
    "110000": "JUNIN",
    "120000": "LA LIBERTAD",
    "130000": "LAMBAYEQUE",
    "140000": "LIMA",
    "150000": "LORETO",
    "160000": "MADRE DE DIOS",
    "170000": "MOQUEGUA",
    "180000": "PASCO",
    "190000": "PIURA",
    "200000": "PUNO",
    "210000": "SAN MARTIN",
    "220000": "TACNA",
    "230000": "TUMBES",
    "250000": "UCAYALI",
}


def normalizar6(codigo) -> str:
    """Normaliza un ubigeo a texto de 6 digitos con ceros a la izquierda.

    Acepta int, str o float entero. Lanza ValueError si no es un codigo valido.
    """
    if codigo is None:
        raise ValueError("ubigeo vacio")
    s = str(codigo).strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    if not re.fullmatch(r"\d{1,6}", s):
        raise ValueError(f"ubigeo invalido: {codigo!r}")
    s = s.zfill(6)
    if s[:2] == "00":
        raise ValueError(f"ubigeo invalido (departamento 00): {codigo!r}")
    return s


def nivel(codigo) -> int:
    """1 = departamento, 2 = provincia, 3 = distrito."""
    c = normalizar6(codigo)
    if c[2:] == "0000":
        return 1
    if c[4:] == "00":
        return 2
    return 3


def niveles(codigo) -> dict:
    """Codigos de cada nivel del ubigeo, incluido el propio:
    {'n1': 'DD0000', 'n2': 'DDPP00' | None, 'n3': 'DDPPDD' | None}."""
    c = normalizar6(codigo)
    lv = nivel(c)
    return {
        "n1": c[:2] + "0000",
        "n2": c[:4] + "00" if lv >= 2 else None,
        "n3": c if lv == 3 else None,
    }


def clave_nombre(texto: str) -> str:
    """Clave de comparacion: sin tildes, mayusculas, sin signos, espacios simples."""
    if texto is None:
        return ""
    t = unicodedata.normalize("NFKD", str(texto))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"[^A-Za-z0-9 ]+", " ", t).upper()
    return re.sub(r"\s+", " ", t).strip()


def sin_ambiguos(pares: Iterable[tuple[str, str]]) -> tuple[dict[str, str], set[str]]:
    """De pares (ubigeo, nombre) devuelve ({ubigeo: nombre} sin los ambiguos, {ubigeos descartados}).

    No se adivina: un ubigeo que aparece con dos nombres distintos queda fuera de la tabla."""
    nombres: dict[str, set[str]] = {}
    for ub, nombre in pares:
        nombres.setdefault(ub, set()).add(nombre)
    tabla = {ub: next(iter(n)) for ub, n in nombres.items() if len(n) == 1}
    return tabla, {ub for ub, n in nombres.items() if len(n) > 1}


def tabla_nombres(cache_dir: Path = DIR_UBIGEOS) -> dict[str, str]:
    """{ubigeo: nombre del distrito} leido de las caches `distritos_*.json` (nunca de v1.json ni de la red).

    Sirve para que los analisis rotulen por ubigeo sin depender del nombre guardado en cada snapshot, que puede
    ser anterior al parche de nombres. Una cache ilegible se salta con aviso; un ubigeo con nombres distintos
    en varias caches queda fuera (no se adivina)."""
    pares: list[tuple[str, str]] = []
    for ruta in sorted(Path(cache_dir).glob("distritos_*.json")):
        try:
            for f in json.loads(ruta.read_text(encoding="utf-8")):
                pares.append((normalizar6(f["ubigeo"]), f["distrito"]))
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("No se pudo leer la cache %s (%s)", ruta, e)
    return sin_ambiguos(pares)[0]
