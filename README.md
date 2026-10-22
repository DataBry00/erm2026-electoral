# ERM2026 — poller y analytics de resultados ONPE

Proyecto basado solo en endpoints abiertos de `resultadoelectoral.onpe.gob.pe/presentacion-backend`
(catálogo y validaciones en la skill `gov-open-data-finder-peru`). No usa `/actas`: ese endpoint está protegido
por un desafío anti-bots y el proyecto no intenta evadirlo.

## Instalación (Linux)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python tests/test_offline.py        # debe terminar con "5 pruebas pasaron"
```

## Uso

```bash
python -m erm2026.poller --una-vez --distritos Ate Lince --cargos provincial   # primera prueba pequeña
python -m erm2026.poller --una-vez                                              # los 43 distritos, provincial y regional
python -m erm2026.poller                                                        # cada 300 s hasta Ctrl+C
python -m erm2026.analytics                                                     # consolida data/snapshots
```

Salida en `data/`: `snapshots/` (un JSON por cargo, distrito y corte del servidor), `estado.json` (checkpoint),
`ubigeos/` (nombres de distrito desde el GeoJSON de ONPE), `logs/poller.log`, `consolidado_votos.csv`.

## Reglas que cumple

- Consulta primero `fecha/listarFecha`; si no hubo transmisión nueva, no descarga nada.
- Por distrito solo guarda cortes nuevos (`fechaActualizacion` distinta) y valida sumas antes de guardar.
- Los nombres de distrito salen del GeoJSON de ONPE; nunca se escriben a mano (el orden de ONPE no es alfabético).
- Se detiene ante un desafío anti-bots o tras 5 fallos seguidos.
