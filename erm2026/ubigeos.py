"""Utilidades de ubigeos para datos del Estado peruano (ONPE, INEI, etc.).

Hechos verificados con capturas de ONPE (ERM2026, 12-oct-2026):
  * ONPE usa codigos de 6 digitos: DD0000 (departamento), DDPP00 (provincia), DDPPDD (distrito).
  * Algunas respuestas devuelven el departamento como entero sin cero inicial (040000 -> 40000).
  * Los codigos de ONPE NO coinciden con los de INEI, ni siquiera en departamento
    (ONPE: Lima 140000, Callao 240000; INEI: Lima 150000, Callao 070000) y, en el ejemplo
    visto, tampoco en distrito (ONPE 140113 = Lurin; en INEI Lurin es 150119, verificar
    contra el catalogo INEI vigente). Por eso el cruce se hace por NOMBRE, no por sufijo.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable

# Departamentos tal como los devuelve ONPE (/ubigeos/departamentos), 12-oct-2026.
ONPE_DEPARTAMENTOS = {
    "010000": "AMAZONAS", "020000": "ANCASH", "030000": "APURIMAC", "040000": "AREQUIPA",
    "050000": "AYACUCHO", "060000": "CAJAMARCA", "240000": "CALLAO", "070000": "CUSCO",
    "080000": "HUANCAVELICA", "090000": "HUANUCO", "100000": "ICA", "110000": "JUNIN",
    "120000": "LA LIBERTAD", "130000": "LAMBAYEQUE", "140000": "LIMA", "150000": "LORETO",
    "160000": "MADRE DE DIOS", "170000": "MOQUEGUA", "180000": "PASCO", "190000": "PIURA",
    "200000": "PUNO", "210000": "SAN MARTIN", "220000": "TACNA", "230000": "TUMBES",
    "250000": "UCAYALI",
}

# Departamentos segun INEI (codigo oficial de ubigeo, 2 digitos).
INEI_DEPARTAMENTOS = {
    "01": "AMAZONAS", "02": "ANCASH", "03": "APURIMAC", "04": "AREQUIPA", "05": "AYACUCHO",
    "06": "CAJAMARCA", "07": "CALLAO", "08": "CUSCO", "09": "HUANCAVELICA", "10": "HUANUCO",
    "11": "ICA", "12": "JUNIN", "13": "LA LIBERTAD", "14": "LAMBAYEQUE", "15": "LIMA",
    "16": "LORETO", "17": "MADRE DE DIOS", "18": "MOQUEGUA", "19": "PASCO", "20": "PIURA",
    "21": "PUNO", "22": "SAN MARTIN", "23": "TACNA", "24": "TUMBES", "25": "UCAYALI",
}


def norm6(code) -> str:
    """Normaliza un ubigeo a texto de 6 digitos con ceros a la izquierda.

    Acepta int, str o float entero. Lanza ValueError si no es un codigo valido.
    """
    if code is None:
        raise ValueError("ubigeo vacio")
    s = str(code).strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    if not re.fullmatch(r"\d{1,6}", s):
        raise ValueError(f"ubigeo invalido: {code!r}")
    s = s.zfill(6)
    if s[:2] == "00":
        raise ValueError(f"ubigeo invalido (departamento 00): {code!r}")
    return s


def level(code) -> int:
    """1 = departamento, 2 = provincia, 3 = distrito."""
    c = norm6(code)
    if c[2:] == "0000":
        return 1
    if c[4:] == "00":
        return 2
    return 3


def parents(code) -> dict:
    """Codigos de los niveles superiores: {'n1': 'DD0000', 'n2': 'DDPP00' | None, 'n3': 'DDPPDD' | None}."""
    c = norm6(code)
    lv = level(c)
    return {
        "n1": c[:2] + "0000",
        "n2": c[:4] + "00" if lv >= 2 else None,
        "n3": c if lv == 3 else None,
    }


def name_key(text: str) -> str:
    """Clave de comparacion: sin tildes, mayusculas, sin signos, espacios simples."""
    if text is None:
        return ""
    t = unicodedata.normalize("NFKD", str(text))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"[^A-Za-z0-9 ]+", " ", t).upper()
    return re.sub(r"\s+", " ", t).strip()


def map_departamentos_onpe_to_inei() -> dict:
    """{'140000': '15', ...} cruzando por nombre normalizado."""
    inei_by_name = {name_key(n): c for c, n in INEI_DEPARTAMENTOS.items()}
    return {o: inei_by_name[name_key(n)] for o, n in ONPE_DEPARTAMENTOS.items()}


def map_by_name(onpe_rows: Iterable[dict], inei_rows: Iterable[dict]) -> tuple[dict, list]:
    """Cruza provincias/distritos de ONPE con INEI por (departamento, provincia, distrito).

    Cada fila debe traer: {'dep': str, 'prov': str (opcional), 'dist': str (opcional), 'ubigeo': str}.
    Devuelve ({ubigeo_onpe: ubigeo_inei}, [filas ONPE sin pareja o ambiguas]).
    No adivina: si el nombre no coincide exactamente (tras normalizar) queda como pendiente.
    """
    index: dict[tuple, list] = {}
    for r in inei_rows:
        k = (name_key(r.get("dep")), name_key(r.get("prov")), name_key(r.get("dist")))
        index.setdefault(k, []).append(r["ubigeo"])
    mapping, pending = {}, []
    for r in onpe_rows:
        k = (name_key(r.get("dep")), name_key(r.get("prov")), name_key(r.get("dist")))
        hits = index.get(k, [])
        if len(hits) == 1:
            mapping[norm6(r["ubigeo"])] = norm6(hits[0])
        else:
            pending.append({**r, "motivo": "sin pareja" if not hits else "ambiguo"})
    return mapping, pending
