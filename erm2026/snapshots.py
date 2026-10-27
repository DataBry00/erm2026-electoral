"""Snapshots fechados con la hora del SERVIDOR (fechaActualizacion) y estado de checkpoint."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _escribir_atomico(ruta: Path, contenido: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    tmp.write_text(contenido, encoding="utf-8")
    os.replace(tmp, ruta)


def fecha_compacta(fecha_iso: str) -> str:
    """'2026-10-12T21:00:31.822Z' -> '20261012T210031Z'."""
    if not isinstance(fecha_iso, str):
        raise ValueError(f"fecha invalida: {fecha_iso!r}")
    d = re.sub(r"\D", "", fecha_iso)[:14]
    if len(d) < 14:
        raise ValueError(f"fecha invalida (se esperaban al menos 14 digitos): {fecha_iso!r}")
    return f"{d[:8]}T{d[8:14]}Z"


def huella_contenido(totales: dict, filas: list) -> str:
    """Huella del CONTENIDO de una lectura de un distrito: totales y votos por agrupacion (con sus porcentajes),
    sin la fecha del corte ni los nombres. Dos lecturas con la misma huella dicen lo mismo aunque ONPE las haya
    publicado en cortes distintos (la fecha avanza cada ~5 minutos aunque los datos no cambien).

    Se comparan las FILAS completas, no solo los totales: en un recuento los votos pueden pasar de una agrupacion
    a otra sin que cambie el total."""
    t = {k: v for k, v in totales.items() if k != "fechaActualizacion"}
    f = sorted(([str(r["codigoAgrupacionPolitica"]), r["totalVotosValidos"], r.get("porcentajeVotosEmitidos"),
                 r.get("porcentajeVotosValidos")] for r in filas), key=lambda x: x[0])
    crudo = json.dumps([t, f], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(crudo.encode("utf-8")).hexdigest()


class Estado:
    """Checkpoint en disco: ultima transmision vista, ultimo corte guardado por unidad y unidades pendientes
    (lecturas partidas en cuarentena que hay que volver a pedir aunque la transmision ya se haya visto)."""

    def __init__(self, ruta: Path):
        self.ruta = Path(ruta)
        self.datos: dict[str, Any] = {"ultima_transmision": None, "proceso_id": None, "menu": [], "unidades": {}, "pendientes": [],
                                     "transmisiones": {}, "huellas": {}}
        if self.ruta.exists():
            self.datos.update(json.loads(self.ruta.read_text(encoding="utf-8")))

    def guardar(self) -> None:
        _escribir_atomico(self.ruta, json.dumps(self.datos, ensure_ascii=False, indent=1))

    def ultimo_corte(self, clave: str) -> Optional[str]:
        return self.datos["unidades"].get(clave)

    def marcar(self, clave: str, fecha: str) -> None:
        self.datos["unidades"][clave] = fecha

    def huella(self, clave: str) -> Optional[str]:
        """Huella de contenido de la ultima lectura GUARDADA de la unidad (ver `huella_contenido`)."""
        return self.datos["huellas"].get(clave)

    def marcar_huella(self, clave: str, huella: str) -> None:
        self.datos["huellas"][clave] = huella

    def transmision(self, alcance: Optional[str] = None) -> Optional[str]:
        """Ultima transmision vista. Con `alcance` (conjunto de unidades de una corrida) es la de ESE alcance;
        sin alcance, la global de siempre."""
        return self.datos["ultima_transmision"] if alcance is None else self.datos["transmisiones"].get(alcance)

    def marcar_transmision(self, alcance: Optional[str], fecha: str) -> None:
        if alcance is None:
            self.datos["ultima_transmision"] = fecha
        else:
            self.datos["transmisiones"][alcance] = fecha

    def es_pendiente(self, clave: str) -> bool:
        return clave in self.datos["pendientes"]

    def marcar_pendiente(self, clave: str) -> None:
        if clave not in self.datos["pendientes"]:
            self.datos["pendientes"].append(clave)

    def quitar_pendiente(self, clave: str) -> None:
        if clave in self.datos["pendientes"]:
            self.datos["pendientes"].remove(clave)


def guardar_snapshot(directorio: Path, meta: dict, totales: dict, filas: list, problemas: list) -> Path:
    """Guarda {meta, totales, participantes, problemas}. El nombre usa fechaActualizacion del servidor."""
    nombre = f"{meta['cargo']}_{meta['ubigeo']}_{fecha_compacta(totales['fechaActualizacion'])}.json"
    ruta = Path(directorio) / nombre
    meta = dict(meta, capturado_en=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    payload = {"meta": meta, "totales": totales, "participantes": filas,
               "problemas": [str(p) for p in problemas]}
    _escribir_atomico(ruta, json.dumps(payload, ensure_ascii=False, indent=1))
    return ruta
