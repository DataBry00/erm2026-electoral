"""Validadores de consistencia para los endpoints de resultados de ONPE.

Cada funcion devuelve una lista de `Hallazgo`. Lista vacia = todo coherente.
Los invariantes marcados [VERIFICADO] se comprobaron con datos reales de ERM2026
(capturas del 12-oct-2026).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .constantes import CODIGOS_ESPECIALES

# Diferencia maxima (en votos) entre la suma de todas las filas y totalVotosEmitidos que se tolera como AVISO,
# y solo si los votos validos cuadran exactamente. Caso real: MIRAFLORES 140115 distrital, 95,429 filas contra
# 95,430 emitidos, estable en dos cortes (20-oct-2026). Una lectura partida entre cortes difiere en actas enteras.
TOLERANCIA_EMITIDOS = 2


@dataclass(frozen=True)
class Hallazgo:
    nivel: Literal["ERROR", "AVISO"]
    codigo: str
    mensaje: str

    def __str__(self) -> str:
        return f"[{self.nivel}] {self.codigo}: {self.mensaje}"


def _casi_iguales(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol


def verificar_totales(t: dict, pct_tol: float = 0.1) -> list[Hallazgo]:
    """Totales de actas y votos de /resumen-general/totales (campo `data`).

    [VERIFICADO] contabilizadas + enviadasJee + pendientesJee == totalActas
    [VERIFICADO] actasContabilizadas (%) == contabilizadas / totalActas * 100
    [VERIFICADO] totalVotosEmitidos >= totalVotosValidos
    """
    issues = []
    suma = t["contabilizadas"] + t["enviadasJee"] + t["pendientesJee"]
    if suma != t["totalActas"]:
        issues.append(
            Hallazgo(
                "ERROR",
                "actas_no_cuadran",
                f"contabilizadas+enviadasJee+pendientesJee={suma} != totalActas={t['totalActas']}",
            )
        )
    if t["totalActas"]:
        pct = t["contabilizadas"] / t["totalActas"] * 100
        if not _casi_iguales(pct, t["actasContabilizadas"], pct_tol):
            issues.append(
                Hallazgo("AVISO", "pct_actas", f"% calculado {pct:.3f} vs reportado {t['actasContabilizadas']}")
            )
    if t["totalVotosEmitidos"] < t["totalVotosValidos"]:
        issues.append(
            Hallazgo(
                "ERROR",
                "emitidos_menor_validos",
                f"emitidos={t['totalVotosEmitidos']} < validos={t['totalVotosValidos']}",
            )
        )
    return issues


def separar_especiales(filas: list[dict]) -> tuple[list[dict], list[dict]]:
    """Separa (agrupaciones, [blancos y nulos]) usando los codigos 80/81."""
    normales = [r for r in filas if str(r["codigoAgrupacionPolitica"]) not in CODIGOS_ESPECIALES]
    especiales = [r for r in filas if str(r["codigoAgrupacionPolitica"]) in CODIGOS_ESPECIALES]
    return normales, especiales


def verificar_participantes_ubicacion(filas: list[dict], totales: dict, pct_tol: float = 0.05) -> list[Hallazgo]:
    """*/participantes-ubicacion-geografica-nombre (cualquier cargo).

    Aqui `totalVotosValidos` es en realidad el conteo de votos de cada fila, e incluye
    las filas de blancos (80) y nulos (81), que no traen porcentajeVotosValidos.
    [VERIFICADO] suma(todas las filas) == totales.totalVotosEmitidos
                 (excepcion: si los validos cuadran y la diferencia es de TOLERANCIA_EMITIDOS votos o menos, AVISO
                 `emitidos_dentro_de_tolerancia` en lugar de ERROR; no se corrige ni se oculta)
    [VERIFICADO] suma(sin 80/81) == totales.totalVotosValidos
    [VERIFICADO] suma(porcentajeVotosValidos sin 80/81) ~= 100
    """
    issues = []
    normales, especiales = separar_especiales(filas)
    total_filas = sum(r["totalVotosValidos"] for r in filas)
    validos = sum(r["totalVotosValidos"] for r in normales)
    dif_emitidos = total_filas - totales["totalVotosEmitidos"]
    if dif_emitidos and validos == totales["totalVotosValidos"] and abs(dif_emitidos) <= TOLERANCIA_EMITIDOS:
        issues.append(
            Hallazgo(
                "AVISO",
                "emitidos_dentro_de_tolerancia",
                f"suma de todas las filas={total_filas} difiere en {dif_emitidos:+d} de "
                f"totalVotosEmitidos={totales['totalVotosEmitidos']}; los validos cuadran",
            )
        )
    elif dif_emitidos:
        issues.append(
            Hallazgo(
                "ERROR",
                "suma_emitidos",
                f"suma de todas las filas={total_filas} != totalVotosEmitidos={totales['totalVotosEmitidos']}",
            )
        )
    if validos != totales["totalVotosValidos"]:
        issues.append(
            Hallazgo(
                "ERROR",
                "suma_validos",
                f"suma sin blancos/nulos={validos} != totalVotosValidos={totales['totalVotosValidos']}",
            )
        )
    pct = sum(r.get("porcentajeVotosValidos", 0) for r in normales)
    if not _casi_iguales(pct, 100.0, pct_tol):
        issues.append(Hallazgo("AVISO", "suma_pct_validos", f"suma % validos={pct:.3f}"))
    if len(especiales) != 2:
        issues.append(Hallazgo("AVISO", "filas_especiales", f"se esperaban 2 filas (80 y 81) y hay {len(especiales)}"))
    return issues
