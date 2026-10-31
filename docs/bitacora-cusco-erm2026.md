# ERM2026 — Bitácora de Cusco

**Departamento:** Cusco (070000), 13 provincias y 116 distritos.
**Corridas documentadas:** 17-oct-2026 (resumen del proyecto), 19-oct-2026 (resumen del proyecto) y 20-oct-2026 (salida completa, sección 2).
**Estado:** provincial, regional, consejero y distrital capturados y validados.

Convención de estados: CONFIRMADO (comprobado con una salida real), HIPÓTESIS (inferido, sin comprobar), PENDIENTE (falta verificar). Horas locales de Perú (UTC-5); el sufijo `...Z` de cada archivo es el corte oficial en UTC.

---

## 1. Resumen

| Cargo | Snapshots | Vacíos | Cuarentena | `validar` | Corrida |
|---|---|---|---|---|---|
| Provincial + regional | 232 (116 + 116) | 0 | 0 | 14 de 14 OK (13 provincias + regional) | 20-oct, 11:56–12:01 |
| Consejero | 116 | 0 | 0 | 13 de 13 OK | 20-oct, 12:01–12:06 |
| Distrital | 103 | 13 (distritos capitales, 204) | 0 | 13 SIN_OFICIAL | 20-oct, 12:01–12:06 |

Los conteos cuadran con el universo: 116 distritos, 13 provincias, 13 capitales sin elección distrital (CUSCO, ACOMAYO, ANTA, CALCA, YANAOCA, SICUANI, SANTO TOMAS, ESPINAR, SANTA ANA, PARURO, PAUCARTAMBO, URCOS y URUBAMBA) y 116 − 13 = 103 distritos con elección distrital.

---

## 2. Corrida del 20-oct-2026 (salida completa)

### 2.1 Provincial y regional

**Comando 1:** `python -m erm2026.poller --departamento cusco --una-vez` (11:56:45 a 12:01:26, unos 4 min 41 s)
- `Departamento 070000 (CUSCO): 13 provincias`: ONPE devolvió las 13 provincias del departamento.
- `Departamento(s) cusco: 116 distritos, cargos ['provincial', 'regional']`: el ciclo prevé 232 snapshots.
- `provincial|regional DISTRITO: PARTIDO X % | actas Y % | archivo.json`: snapshot guardado; el partido es el que lidera por votos válidos, el segundo porcentaje son las actas contabilizadas y el sufijo del archivo es el corte oficial.
- Cortes: provincial `165200Z` desde CUSCO (070101) hasta SUYCKUTAMBO (070807) y `165600Z` desde ALTO PICHIGUA (070808). Regional en `165600Z`, salvo CUSCO (070101) y SAN SEBASTIAN (070105) en `165200Z` (ver 3.1).
- `SIN NOMBRE 070916` y `MANITEA | KUMPIRUSHIATO (AMBIGUO)` (070918): distritos con problema de nombre en el GeoJSON (ver 3.2).
- `Ciclo: guardados 232, sin_cambios 0, vacios 0, con_problemas 0, cuarentena 0`: todo guardado; ninguna alerta ni cuarentena.

**Comando 2:** `python -m erm2026.validar --departamento cusco` (12:01:27 a 12:01:44)
- `Validando provincial 070100 … 071300` con 8, 7, 9, 8, 8, 8, 8, 8, 18, 9, 6, 12 y 7 distritos (suman 116) y `Validando regional 070000 (116 distritos con snapshot)`.
- `Validacion contra totales oficiales: 14 grupo(s)` y `OK 14`: las 13 provinciales y el regional coinciden con el total oficial de ONPE.
- `Detalle: data/validacion/validacion_20261020T170144Z.csv`.

### 2.2 Consejero y distrital

**Comando 3:** `python -m erm2026.poller --departamento cusco --cargos consejero distrital --una-vez` (12:01:45 a 12:06:17, unos 4 min 32 s)
- `Departamento(s) cusco: 116 distritos, cargos ['consejero', 'distrital']`: 232 unidades previstas.
- `consejero DISTRITO: ...`: 116 snapshots. Cortes: `165600Z` hasta ALTO PICHIGUA (070808) y `170200Z` desde SANTA ANA (070901).
- `distrital DISTRITO: sin datos (204)` (13 líneas): los distritos capitales no tienen elección distrital; cuentan como vacío, no como error.
- `distrital DISTRITO: ...`: 103 snapshots. Corte `170200Z`, salvo CCORCA, POROY, SAN JERONIMO, SAN SEBASTIAN, SANTIAGO y WANCHAQ en `165600Z` (ver 3.1).
- `Ciclo: guardados 219, sin_cambios 0, vacios 13, con_problemas 0, cuarentena 0`: 116 consejero + 103 distrital; sin cuarentena.

**Comando 4:** `python -m erm2026.validar --departamento cusco --cargos consejero distrital` (12:06:18 a 12:06:56)
- `Validando consejero 070100 … 071300` con 8, 7, 9, 8, 8, 8, 8, 8, 18, 9, 6, 12 y 7 distritos (116), y `Validando distrital 070100 … 071300` con 7, 6, 8, 7, 7, 7, 7, 7, 17, 8, 5, 11 y 6 distritos (103).
- `Validacion contra totales oficiales: 26 grupo(s)`, `OK 13` y `SIN_OFICIAL 13`: los 13 grupos de consejero coinciden con el total oficial; los 13 de distrital solo se comprueban como completos porque ONPE responde 204 a nivel provincia.
- `Detalle: data/validacion/validacion_20261020T170657Z.csv`.

---

## 3. Observaciones de la corrida del 20-oct

### 3.1 Registros con corte rezagado — CONFIRMADO el hecho, HIPÓTESIS la causa

| Cargo | Corte vigente | Registros un corte detrás |
|---|---|---|
| Regional | `165600Z` | CUSCO (070101) y SAN SEBASTIAN (070105), en `165200Z` |
| Distrital | `170200Z` | CCORCA (070102), POROY (070103), SAN JERONIMO (070104), SAN SEBASTIAN (070105), SANTIAGO (070106) y WANCHAQ (070108), en `165600Z` |

- Todos son de la provincia de Cusco (070100). El provincial y el consejero no mostraron rezagados.
- `validar` dio OK en el regional, así que las cifras de esos dos registros coinciden con el total oficial. En distrital no hay total oficial con el que compararlos.
- Es el mismo fenómeno visto en Lima distrital (ver `fase-4-cargos-consejero-y-distrital.md`, 4.6), pero los distritos son otros: no hay una zona fija. HIPÓTESIS: respuestas servidas un corte tarde; sin evidencia de la causa.

### 3.2 Distritos con problema de nombre — CONFIRMADO el síntoma, HIPÓTESIS la causa
- 070916 sale como `SIN NOMBRE 070916` y 070918 como `MANITEA | KUMPIRUSHIATO (AMBIGUO)`.
- Según el rótulo, el GeoJSON de ONPE asocia los dos nombres al ID 070918 y ninguno al 070916. El catálogo ONPE `/assets/ubig/v1.json` da 070916 = KUMPIRUSHIATO y 070918 = MANITEA.
- HIPÓTESIS: el GeoJSON asigna a KUMPIRUSHIATO el ID 070918 en lugar de 070916. PENDIENTE: comprobarlo en las entradas del GeoJSON guardadas en `data/ubigeos`.
- El código sigue usando el GeoJSON; los nombres del catálogo están resueltos solo en la documentación.

### 3.3 Nombre de partido "PARTIDO POLÍTICO PRIN" — HIPÓTESIS
Aparece como líder en decenas de distritos de Cusco (provincial, regional, consejero y distrital), igual que en Lima. Al repetirse en todos los cargos y departamentos, apunta a un campo de ONPE con el nombre cortado y no a un recorte del poller. No completarlo a mano: confirmar contra el campo oficial de agrupaciones.

---

## 4. Corridas previas (resúmenes del proyecto)

### 4.1 17-oct-2026, provincial y regional
- `poller --departamento cusco --una-vez`: 232 guardados, 0 con problemas, 0 en cuarentena; una segunda corrida dio 231 guardados y 1 `sin_cambios`.
- `validar --departamento cusco`: 14 grupos, 14 OK.
- Hallazgos de nombre: 070916 sin nombre y 070918 ambiguo.

### 4.2 19-oct-2026, consejero y distrital (18:50 a 19:41 hora local)
- Consejero: 115 guardados y 1 en cuarentena (CUSCO 070101: 75,334 contra 75,092 emitidos, +242, y 62,086 contra 61,881 válidos, +205). `validar`: 12 OK y 1 ERROR (grupo 070100).
- Distrital: 102 guardados, 13 vacíos y 1 en cuarentena (SAYLLA 070107: 4,546 contra 4,306 emitidos, +240, y 3,683 contra 3,479 válidos, +204). `validar`: 13 SIN_OFICIAL.
- El ERROR del grupo 070100 se debió a un snapshot anterior de CUSCO (corte `162600Z`) mezclado con los nuevos; `clasificar` comparaba con el corte más nuevo del grupo. Corregido en `fase4b`: ahora lo clasifica como DESFASE y nombra el distrito.
- Recaptura a las 19:41 (corte `003600Z` del 20-oct UTC): CUSCO y SAYLLA cuadraron y se guardaron. `validar`: consejero 13 OK y distrital 13 SIN_OFICIAL (`validacion_20261020T004201Z.csv`).
- CONFIRMADO que el desfase fue transitorio. HIPÓTESIS: las filas incluían una mesa más que los totales (dos peticiones con cortes distintos que los reintentos hechos en segundos no alinearon).

---

## 5. Pendientes de Cusco

| # | Pendiente | Estado |
|---|---|---|
| 1 | Comprobar en `data/ubigeos` por qué el GeoJSON deja 070916 sin nombre y 070918 ambiguo | PENDIENTE |
| 2 | Cruce con INEI de los nombres de 070916 (KUMPIRUSHIATO) y 070918 (MANITEA) | PENDIENTE |
| 3 | Confirmar el nombre completo de "PARTIDO POLÍTICO PRIN" | HIPÓTESIS |

---

## Anexo. Texto para pegar en `ubigeos.md` (completa la fila 070918)

> **Corrida del 20-oct-2026 (Cusco):** el poller rotula 070916 como `SIN NOMBRE 070916` y 070918 como `MANITEA | KUMPIRUSHIATO (AMBIGUO)`. Según el rótulo, el GeoJSON asocia ambos nombres al ID 070918 y ninguno al 070916. El catálogo ONPE (`/assets/ubig/v1.json`) da 070916 = KUMPIRUSHIATO y 070918 = MANITEA. HIPÓTESIS: el GeoJSON asigna a KUMPIRUSHIATO el ID 070918 en lugar de 070916. PENDIENTE: confirmarlo con las entradas del GeoJSON guardadas en `data/ubigeos`. Cruce con INEI: PENDIENTE.
