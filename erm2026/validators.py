"""Validadores de consistencia para los endpoints de resultados de ONPE.

Cada funcion devuelve una lista de `Issue`. Lista vacia = todo coherente.
Los invariantes marcados [VERIFICADO] se comprobaron con datos reales de ERM2026
(capturas del 12-oct-2026); los marcados [ESPERADO] son logicos pero no se han
contrastado empiricamente: tratarlos como alertas, no como errores duros.
"""
from __future__ import annotations

from dataclasses import dataclass

# En los endpoints *-participantes-ubicacion-geografica-nombre las filas de votos en blanco
# y nulos vienen como si fueran agrupaciones (codigos 80 y 81).
CODIGO_BLANCO = "80"
CODIGO_NULO = "81"
CODIGOS_ESPECIALES = {CODIGO_BLANCO, CODIGO_NULO}
# Diferencia maxima (en votos) entre la suma de todas las filas y totalVotosEmitidos que se tolera como AVISO,
# y solo si los votos validos cuadran exactamente. Caso real: MIRAFLORES 140115 distrital, 95,429 filas contra
# 95,430 emitidos, estable en dos cortes (20-oct-2026). Una lectura partida entre cortes difiere en actas enteras.
TOLERANCIA_EMITIDOS = 2


@dataclass
class Issue:
    level: str   # "ERROR" | "AVISO"
    code: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.code}: {self.message}"


def _close(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol


def check_totales(t: dict, pct_tol: float = 0.01) -> list[Issue]:
    """Totales de actas y votos de /resumen-general/totales (campo `data`).

    [VERIFICADO] contabilizadas + enviadasJee + pendientesJee == totalActas
    [VERIFICADO] actasContabilizadas (%) == contabilizadas / totalActas * 100
    [VERIFICADO] totalVotosEmitidos >= totalVotosValidos
    """
    issues = []
    suma = t["contabilizadas"] + t["enviadasJee"] + t["pendientesJee"]
    if suma != t["totalActas"]:
        issues.append(Issue("ERROR", "actas_no_cuadran",
                            f"contabilizadas+enviadasJee+pendientesJee={suma} != totalActas={t['totalActas']}"))
    if t["totalActas"]:
        pct = t["contabilizadas"] / t["totalActas"] * 100
        if not _close(pct, t["actasContabilizadas"], pct_tol * 10):
            issues.append(Issue("AVISO", "pct_actas",
                                f"% calculado {pct:.3f} vs reportado {t['actasContabilizadas']}"))
    if t["totalVotosEmitidos"] < t["totalVotosValidos"]:
        issues.append(Issue("ERROR", "emitidos_menor_validos",
                            f"emitidos={t['totalVotosEmitidos']} < validos={t['totalVotosValidos']}"))
    return issues


def check_participantes_resumen(rows: list[dict], totales: dict, pct_tol: float = 0.05) -> list[Issue]:
    """/resumen-general/participantes: solo agrupaciones (sin blancos ni nulos).

    [VERIFICADO] suma(totalVotosValidos) == totales.totalVotosValidos
    [VERIFICADO] suma(porcentajeVotosValidos) ~= 100
    """
    issues = []
    s = sum(r["totalVotosValidos"] for r in rows)
    if s != totales["totalVotosValidos"]:
        issues.append(Issue("ERROR", "suma_votos_validos",
                            f"suma agrupaciones={s} != totalVotosValidos={totales['totalVotosValidos']}"))
    p = sum(r.get("porcentajeVotosValidos", 0) for r in rows)
    if not _close(p, 100.0, pct_tol):
        issues.append(Issue("AVISO", "suma_pct_validos", f"suma % validos={p:.3f}"))
    return issues


def split_especiales(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Separa (agrupaciones, [blancos y nulos]) usando los codigos 80/81."""
    normales = [r for r in rows if str(r["codigoAgrupacionPolitica"]) not in CODIGOS_ESPECIALES]
    especiales = [r for r in rows if str(r["codigoAgrupacionPolitica"]) in CODIGOS_ESPECIALES]
    return normales, especiales


def check_participantes_ubicacion(rows: list[dict], totales: dict, pct_tol: float = 0.05) -> list[Issue]:
    """*/participantes-ubicacion-geografica-nombre (regional/provincial).

    Aqui `totalVotosValidos` es en realidad el conteo de votos de cada fila, e incluye
    las filas de blancos (80) y nulos (81), que no traen porcentajeVotosValidos.
    [VERIFICADO] suma(todas las filas) == totales.totalVotosEmitidos
                 (excepcion: si los validos cuadran y la diferencia es de TOLERANCIA_EMITIDOS votos o menos, AVISO
                 `emitidos_dentro_de_tolerancia` en lugar de ERROR; no se corrige ni se oculta)
    [VERIFICADO] suma(sin 80/81) == totales.totalVotosValidos
    [VERIFICADO] suma(porcentajeVotosValidos sin 80/81) ~= 100
    """
    issues = []
    normales, especiales = split_especiales(rows)
    total_filas = sum(r["totalVotosValidos"] for r in rows)
    validos = sum(r["totalVotosValidos"] for r in normales)
    dif_emitidos = total_filas - totales["totalVotosEmitidos"]
    if dif_emitidos and validos == totales["totalVotosValidos"] and abs(dif_emitidos) <= TOLERANCIA_EMITIDOS:
        issues.append(Issue("AVISO", "emitidos_dentro_de_tolerancia",
                            f"suma de todas las filas={total_filas} difiere en {dif_emitidos:+d} de "
                            f"totalVotosEmitidos={totales['totalVotosEmitidos']}; los validos cuadran"))
    elif dif_emitidos:
        issues.append(Issue("ERROR", "suma_emitidos",
                            f"suma de todas las filas={total_filas} != totalVotosEmitidos={totales['totalVotosEmitidos']}"))
    if validos != totales["totalVotosValidos"]:
        issues.append(Issue("ERROR", "suma_validos",
                            f"suma sin blancos/nulos={validos} != totalVotosValidos={totales['totalVotosValidos']}"))
    pct = sum(r.get("porcentajeVotosValidos", 0) for r in normales)
    if not _close(pct, 100.0, pct_tol):
        issues.append(Issue("AVISO", "suma_pct_validos", f"suma % validos={pct:.3f}"))
    if len(especiales) != 2:
        issues.append(Issue("AVISO", "filas_especiales",
                            f"se esperaban 2 filas (80 y 81) y hay {len(especiales)}"))
    return issues


def check_mesa_totales(mesa: dict, totales: dict) -> list[Issue]:
    """/mesa/totales vs /resumen-general/totales.

    [VERIFICADO en 2 casos con pendientes=0 y noInstaladas=0] mesasInstaladas == totalActas
    [ESPERADO] instaladas + noInstaladas + pendientes == totalActas cuando hay mesas sin instalar.
    """
    issues = []
    suma = mesa["mesasInstaladas"] + mesa["mesasNoInstaladas"] + mesa["mesasPendientes"]
    if suma != totales["totalActas"]:
        level = "ERROR" if mesa["mesasNoInstaladas"] == 0 and mesa["mesasPendientes"] == 0 else "AVISO"
        issues.append(Issue(level, "mesas_vs_actas",
                            f"instaladas+noInstaladas+pendientes={suma} != totalActas={totales['totalActas']}"))
    return issues


def check_same_snapshot(*totales: dict) -> list[Issue]:
    """Avisa si las respuestas comparadas vienen de transmisiones distintas (fechaActualizacion)."""
    fechas = {t.get("fechaActualizacion") for t in totales}
    if len(fechas) > 1:
        return [Issue("AVISO", "snapshots_distintos",
                      f"fechaActualizacion distintas: {sorted(map(str, fechas))}. Compara solo datos del mismo corte.")]
    return []


def check_hierarchy(parent: dict, children: list[dict]) -> list[Issue]:
    """[ESPERADO] La suma de actas y votos de los hijos iguala al padre (mismo corte).

    Solo es valido si todas las respuestas comparten fechaActualizacion.
    """
    issues = check_same_snapshot(parent, *children)
    for campo in ("totalActas", "contabilizadas", "enviadasJee", "totalVotosEmitidos", "totalVotosValidos"):
        s = sum(c[campo] for c in children)
        if s != parent[campo]:
            issues.append(Issue("AVISO", f"jerarquia_{campo}", f"suma hijos={s} != padre={parent[campo]}"))
    return issues
