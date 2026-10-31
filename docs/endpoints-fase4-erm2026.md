## Adenda ERM2026 — consejero regional y municipal distrital (capturas del 18-oct-2026)

Fuente: tres HAR del navegador (`autoridades.har`, `autoridades_reg.har`, `autoridades_mun.har`), todos tomados desde la página de resumen de ONPE. Ninguno contiene cookies ni tokens. Estados: CONFIRMADO (comprobado con una salida real), HIPÓTESIS (inferido, sin comprobar), PENDIENTE (falta verificar).

### `idEleccion` completo

| `idEleccion` | Cargo | Estado | Evidencia |
|---|---|---|---|
| 1 | Gobernador y vicegobernador | CONFIRMADO | Ruta `eleccion-gobernador-vicegobernador/...` (ya catalogado) |
| 2 | Consejero regional | CONFIRMADO | Ruta `eleccion-consejero/...` con `idEleccion=2` (`autoridades_reg.har`) |
| 3 | Municipal provincial | CONFIRMADO | Ruta `eleccion-provincial/...` (ya catalogado) |
| 4 | Municipal distrital | CONFIRMADO | Ruta `eleccion-distrital/...` con `idEleccion=4` (`autoridades_mun.har`) |

Esto reemplaza el pendiente "significado de `idEleccion=2` y `idEleccion=4`" de `endpoints.md`.

### Endpoints nuevos

| Endpoint | Estado | Parámetros | Visto con |
|---|---|---|---|
| `eleccion-consejero/participantes-ubicacion-geografica-nombre` | CONFIRMADO | `idEleccion=2`, `idAmbitoGeografico=1`, `tipoFiltro`, `ubigeoNivel1/2/3` | `ubigeo_nivel_02` (060600) y `ubigeo_nivel_03` (060601) |
| `eleccion-distrital/participantes-ubicacion-geografica-nombre` | CONFIRMADO | `idEleccion=4`, `idAmbitoGeografico=1`, `tipoFiltro`, `ubigeoNivel1/2/3` | `ubigeo_nivel_03` (140133) |

Forma de la respuesta idéntica a la de regional y provincial: filas con `codigoAgrupacionPolitica`, `nombreAgrupacionPolitica`, `totalVotosValidos` (conteo de votos de la fila), `porcentajeVotosEmitidos` y `porcentajeVotosValidos`; `nombreCandidato` y `dniCandidato` vacíos; incluye las filas de blancos (80) y nulos (81).

### Qué niveles responden por cargo

| `idEleccion` | `ubigeo_nivel_01` | `ubigeo_nivel_02` | `ubigeo_nivel_03` | `ambito_geografico` |
|---|---|---|---|---|
| 1 | 200 | 200 | 200 | 204 |
| 2 | 204 | 200 (13 de 13 provincias de Cajamarca y 9 de 9 con snapshots en Lima) | 200 (127 de 127 distritos de Cajamarca y 128 de 128 de Lima sin la provincia 140100); 204 en los 43 distritos de Lima provincia | 204 |
| 3 | sin ver | 200 | 200 | sin ver |
| 4 | sin ver | 204 (las 10 provincias de Lima) | 200 en 161 de 171 distritos de Lima; 204 en los 10 distritos capitales | sin ver |

Medido en `resumen-general/totales`. El 204 de `idEleccion=4` a nivel provincia se vio en las 10 provincias de Lima (la de Lima en el HAR y las otras nueve con `validar`, 19-oct-2026). Para listar los distritos con elección distrital de una provincia, `resumen-general/mapa-calor` con `idEleccion=4` y `ubigeo_nivel_02` responde 200 (42 unidades en Lima).

### Otras observaciones

- **Los distritos capitales no tienen elección distrital:** en Lima el mapa de calor de `idEleccion=3` lista 43 unidades en la provincia 140100 y el de `idEleccion=4` lista 42 (falta 140101). La corrida del 19-oct-2026 lo confirma en las 10 provincias: los 10 distritos capitales (140101, 140201, 140301, 140401, 140501, 140601, 140701, 140801, 140901 y 141001) respondieron 204 a nivel distrito y los otros 161 distritos devolvieron datos. Los esperados por provincia (42, 4, 6, 15, 11, 31, 32, 11, 4 y 5) suman 161. Se repite en Cajamarca (13 de 13 capitales), La Libertad (12 de 12) y Cusco (13 de 13): 48 de 48 capitales con 204 a nivel distrito. CONFIRMADO el hecho; que el motivo sea que la municipalidad provincial gobierna su capital es HIPÓTESIS.
- **Consejero regional por provincia:** el mapa de calor de `idEleccion=2` en la provincia 060600 devuelve sus 19 distritos.
- **Regidores:** no aparece ningún endpoint en las cuatro vistas capturadas, y las etiquetas de la web solo mencionan "regidores" en las preguntas frecuentes. No hay evidencia de que la web los publique como resultado separado, y la información de cada regidor (nombres, estudios) no está en la página de ONPE: fuera del alcance de la Fase 4 por decisión del proyecto (18-oct-2026). No se debe suponer una ruta.
- **Mismo corte en toda la captura:** en los dos HAR nuevos todas las respuestas llevan `fechaActualizacion` `18:30:31Z`.

### Corridas reales con el poller y `validar` (19-oct-2026)

| Cargo | Departamento | Guardados | Vacíos | Cuarentena | `validar` |
|---|---|---|---|---|---|
| Consejero (2) | Cajamarca | 127 de 127 | 0 | 0 | 13 de 13 grupos OK |
| Distrital (4) | Lima | 160 de 171 | 10 (los distritos capitales) | 1 (MIRAFLORES, 140115) | 9 SIN_OFICIAL y 1 INCOMPLETO (Lima, 41/42) |
| Consejero (2) | Lima | 128 de 171 | 43 (los distritos de Lima provincia, 204) | 0 | 9 de 9 grupos OK |
| Consejero (2) | La Libertad | 84 de 84 | 0 | 0 | 12 de 12 grupos OK (2 AVISO: URPAY y LUCMA, sin actas) |
| Consejero (2) | Cusco | 116 de 116 | 0 | 0 (CUSCO, 070101, pasó por cuarentena y se recapturó) | 13 de 13 grupos OK (antes de recapturar: 12 OK y 1 ERROR) |
| Distrital (4) | Cajamarca | 114 de 127 | 13 (distritos capitales) | 0 | 13 SIN_OFICIAL |
| Distrital (4) | La Libertad | 72 de 84 | 12 (distritos capitales) | 0 | 12 SIN_OFICIAL (2 AVISO: URPAY y LUCMA) |
| Distrital (4) | Cusco | 103 de 116 | 13 (distritos capitales) | 0 (SAYLLA, 070107, pasó por cuarentena y se recapturó) | 13 SIN_OFICIAL |

- **Distrital no tiene total oficial agregado a nivel provincia:** 204 en las 48 provincias de Lima, Cajamarca, La Libertad y Cusco (10, 13, 12 y 13; la de Lima provincia, vista en el HAR). `validar` solo comprueba que el grupo esté completo; la coherencia de cada distrito la comprueba el poller al capturarlo (sumas contra sus propios totales). Si ONPE publica algún total distrital agregado en otro nivel (departamento, ámbito) no está comprobado: PENDIENTE.
- **MIRAFLORES (140115), distrital:** ERROR `suma_emitidos`, suma de todas las filas 95,429 contra 95,430 en `totalVotosEmitidos` (diferencia de 1 voto; `suma_validos` sí cuadra). Persistió tras 2 reintentos con el corte `051532Z` y se repitió, con las mismas cifras (95,429 contra 95,430), al recapturarlo a las 00:28 con el corte siguiente (`052031Z`): CONFIRMADO que no es una lectura partida entre cortes y que es estable entre dos cortes consecutivos. HIPÓTESIS: inconsistencia de ONPE entre `totales` y las filas de votos (como `suma_validos` cuadra, falta 1 voto en las filas de blancos y nulos o sobra 1 en los emitidos). Quedó en `data/cuarentena/` y fuera de analytics; el grupo de Lima distrital sigue INCOMPLETO (41 de 42).
- **CUSCO (070101), consejero, y SAYLLA (070107), distrital, pasaron por cuarentena y se resolvieron (19-oct-2026):** en la primera lectura las filas sumaban más que los totales, con diferencias casi iguales. CUSCO: 75,334 contra 75,092 emitidos (+242) y 62,086 contra 61,881 válidos (+205). SAYLLA: 4,546 contra 4,306 (+240) y 3,683 contra 3,479 (+204). Recapturados a las 19:41 hora local (corte `003600Z` del 20-oct UTC) cuadraron y se guardaron sin problemas. CONFIRMADO que el desfase fue transitorio. HIPÓTESIS: las filas incluían una mesa más que los totales (la diferencia es del orden de un acta), es decir, las dos peticiones vieron cortes distintos y los 2 reintentos, hechos en segundos, no los alinearon. Es distinto de Miraflores, que sigue en −1 voto estable entre dos cortes.
- **Grupo consejero 070100 (Cusco) en ERROR, resuelto:** mientras CUSCO estaba en cuarentena, `validar` lo marcó ERROR con 8 de 8 distritos porque en `data/snapshots/` quedaba un snapshot anterior de 070101 (corte `162600Z`, de las 11:28 hora local del 19-oct; el de SAYLLA distrital, corte `163032Z`, de las 11:35) mezclado con los nuevos. `clasificar` lo mostró como ERROR y no como DESFASE porque compara el oficial con el corte más nuevo del grupo (`23:46:00Z`, igual al oficial) y no con el más viejo. Tras recapturar, los 13 grupos de consejero de Cusco quedaron OK (`validacion_20261020T004201Z.csv`). Mejora candidata: clasificar con el corte más viejo del grupo.
- **Distritos sin actas contabilizadas:** URPAY (120612) y LUCMA (121102), en La Libertad, devuelven 0.0% de actas y 0 votos en provincial y regional (18-oct) y en consejero y distrital (19-oct), con AVISO `suma_pct_validos=0.000`. La web oficial de ONPE también muestra 0% de actas contabilizadas para URPAY (verificado por el usuario el 19-oct-2026), así que el vacío viene de la fuente y no de la captura. LUCMA tiene los mismos datos en la API; no se contrastó aparte con la web.
- **Lima provincia no tiene consejero:** los 43 distritos de 140100 respondieron 204 (igual que el regional). `validar` no crea grupo para esa provincia porque no hay snapshots, así que no hace falta `--excluir-provincias` con consejero. Si a nivel provincia (`ubigeo_nivel_02`) también es 204 no se consultó: PENDIENTE.
- **Cortes:** consejero en Cajamarca `051031Z` → `051532Z` en CELENDIN (060301) y en Lima `052531Z` → `053024Z` en SAN BARTOLOME (140616), ambos sin registros rezagados. Distrital `051532Z` → `052031Z` en AZANGARO (140705), con 6 de los 49 registros posteriores todavía en `051532Z`: CHANCAY (140805), IHUARI (140806), PATIVILCA (140903), SUPE (140904), SUPE PUERTO (140905) y CAUJUL (141003). Mismo patrón de corte rezagado que en Cajamarca; en distrital `validar` no puede detectarlo porque no hay total oficial con el que comparar.

### Invariantes comprobados (`validadores.py`, 18-oct-2026)

8 de 8 pares participantes/totales/mesa sin ninguna incidencia:

| Cargo | Nivel | Ubigeo | Σ filas = emitidos | Σ sin 80/81 = válidos | Σ % válidos |
|---|---|---|---|---|---|
| Consejero (2) | provincia | 060600 | 96,642 | 82,367 | 100.001 |
| Consejero (2) | distrito | 060601 | 30,669 | 25,624 | 100.000 |
| Municipal distrital (4) | distrito | 140133 | 95,076 | 89,307 | 100.000 |
| Gobernador (1) | departamento, provincia y distrito | 060000, 060100, 060101 | 887,673; 232,141; 136,585 | 746,102; 195,003; 116,114 | 100.000; 99.999; 100.000 |
| Municipal provincial (3) | provincia y distrito | 140100, 140105 | 5,798,247; 194,031 | 5,362,942; 175,576 | 100.000; 99.999 |

`mesa/totales` también cuadró con `totales` en los ocho casos. En `resumen-general/participantes` (sin blancos ni nulos), 7 de 7 pares de `autoridades.har` cuadran con `totalVotosValidos`.

### Assets estáticos (CONFIRMADO)

- `/assets/ubig/v1.json`: catálogo de 2114 ubigeos con nombre y jerarquía (ver la adenda de ubigeos).
- `/assets/i18n/es.json`: textos de la web, con los cuatro tipos de elección y las preguntas frecuentes.
