"""Constantes compartidas por el paquete: un solo lugar para no repetirlas en cada modulo."""

from __future__ import annotations

from pathlib import Path

# Cargos que el proyecto sabe descargar. Deben coincidir con las claves de cliente_onpe.RUTAS (lo vigila una prueba).
CARGOS = ("provincial", "regional", "consejero", "distrital")

# En los endpoints *-participantes-ubicacion-geografica-nombre las filas de votos en blanco y nulos
# vienen como si fueran agrupaciones (codigos 80 y 81).
CODIGO_BLANCO = "80"
CODIGO_NULO = "81"
CODIGOS_ESPECIALES = frozenset({CODIGO_BLANCO, CODIGO_NULO})

# Fallos de red o de API seguidos tras los cuales poller y validar se detienen para no cargar al servidor.
MAX_FALLOS_SEGUIDOS = 5

# Carpeta de datos por defecto y su cache de nombres y codigos de distrito.
DIR_DATOS = Path("data")
DIR_UBIGEOS = DIR_DATOS / "ubigeos"

# Carpeta de salida por defecto de los scripts de analisis (CSV y graficos).
DIR_SALIDAS = Path("analisis") / "salidas"
