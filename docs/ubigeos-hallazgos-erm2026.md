## Adenda ERM2026 — hallazgos de ubigeos (corridas del 17 y 18-oct-2026)

Origen: corridas del poller y de `validar` sobre Lima, Cajamarca, La Libertad y Cusco. Estados: CONFIRMADO (comprobado con una salida real), HIPÓTESIS (inferido, sin comprobar), PENDIENTE (falta verificar). Los nombres oficiales no se adivinan: se completan solo desde una fuente oficial. Fuente usada para los nombres: el catálogo estático de ONPE `/assets/ubig/v1.json` (2114 ubigeos con jerarquía), visto en la captura `autoridades.har` del 18-oct-2026.

### Distritos con problema de nombre

| Ubigeo | Provincia | Síntoma | Evidencia | Estado |
|---|---|---|---|---|
| 120113 | 120100 | No tiene nombre en el GeoJSON de ONPE; el poller lo rotula `SIN NOMBRE 120113` | Corrida de La Libertad, 18-oct-2026: snapshots provincial (actas 98.8%) y regional (100.0%) guardados. La provincia 120100 validó OK con 12 distritos incluyéndolo, o sea que su suma coincide con el total oficial provincial | CONFIRMADO que existe en los resultados y que el GeoJSON no lo nombra. Nombre según el catálogo ONPE: **ALTO TRUJILLO** (CONFIRMADO en `/assets/ubig/v1.json`). Cruce con INEI: PENDIENTE |
| 070916 | 070900 | Sin nombre | Corrida de Cusco, 17-oct-2026 (resumen del proyecto) | CONFIRMADO el síntoma. Nombre según el catálogo ONPE: **KUMPIRUSHIATO**, provincia LA CONVENCIÓN (CONFIRMADO en `/assets/ubig/v1.json`). Cruce con INEI: PENDIENTE |
| 070918 | 070900 | Ambiguo (el módulo de nombres no lo resuelve a un único distrito) | Corrida de Cusco, 17-oct-2026 (resumen del proyecto); `geo.py` cubre el caso de identificador repetido en la prueba `test_geo_distrito_sin_nombre_y_id_repetido` | CONFIRMADO el síntoma. Nombre según el catálogo ONPE: **MANITEA**, provincia LA CONVENCIÓN, entrada única (CONFIRMADO en `/assets/ubig/v1.json`). Por qué el GeoJSON lo marca ambiguo: PENDIENTE de comparar con las entradas del GeoJSON que comparten ese ID. Cruce con INEI: PENDIENTE |

### Departamentos sin hallazgos

| Departamento | Distritos | Resultado |
|---|---|---|
| Lima (140000) | 171 | Todos con nombre; ningún `SIN NOMBRE` ni ambiguo |
| Cajamarca (060000) | 127 | Todos con nombre; ningún `SIN NOMBRE` ni ambiguo (dos corridas, 18-oct-2026) |
| La Libertad (120000) | 84 | Solo el 120113 |

### Nombres repetidos dentro de un mismo departamento (CONFIRMADO, 18-oct-2026)

| Departamento | Nombre | Ubigeos |
|---|---|---|
| Lima | SAN LUIS | 140138, 140413 |
| Lima | MIRAFLORES | 140115, 140718 |
| Lima | SAN ANTONIO | 140412, 140615 |
| Cajamarca | SANTA CRUZ | 060511, 060901 |

Regla práctica: cruzar siempre por ubigeo de 6 dígitos (texto), nunca por nombre.

### Catálogo ONPE `/assets/ubig/v1.json` frente a los resultados (CONFIRMADO, 18-oct-2026)
- Trae 2114 ubigeos únicos, cada uno con `c_nombre`, `c_departamento`, `c_provincia` y `n_ubigeo_padre` (el padre sin cero inicial, p. ej. `70900`).
- Los distritos que cuenta coinciden con los que recorre el poller: Lima 171, Cajamarca 127, La Libertad 84 y Cusco 116 (498 en total).
- Los ubigeos 120108 y 060204 no existen en el catálogo. Los huecos de numeración que se ven en las listas del poller (por ejemplo, la provincia 060200 tiene 060201, 060202, 060203 y 060205) son ausencias reales, no errores de captura.
- Comprobación puntual de nombres frente a los que usa el poller: 140135 EL AGUSTINO, 060107 LOS BAÑOS DEL INCA y 060903 CHANCAYBAÑOS coinciden.
- Cada distrito listado devolvió snapshot, salvo el regional de Lima provincia (`204`, sin datos, esperado).
- Regla práctica: el catálogo sirve para completar nombres faltantes, pero la clave de cruce sigue siendo el ubigeo de 6 dígitos (texto).
