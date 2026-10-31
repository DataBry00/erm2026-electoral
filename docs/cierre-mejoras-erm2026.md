# ERM2026 — Cierre de mejoras de código

**Fecha de cierre:** 18-oct-2026
**Alcance:** poller, geo, analytics y validar del scraper ONPE ERM2026 (regionales y municipales)
**Estado:** mejoras cerradas. 21 pruebas offline OK y recaptura validada en los cuatro departamentos del piloto (Lima, Cajamarca, La Libertad y Cusco).

Convención de estados: CONFIRMADO (comprobado con una salida real), HIPÓTESIS (inferido, sin comprobar), PENDIENTE (falta verificar). Todo lo que no sale de una salida real registrada va marcado como tal.

---

## 1. Resumen

| Indicador | Resultado |
|---|---|
| Pruebas offline (`python tests/test_offline.py`) | 21 de 21 OK |
| Departamentos recapturados y validados | 4 (Cusco, La Libertad, Lima, Cajamarca) |
| Snapshots vigentes | 953 (232 + 168 + 299 + 254) |
| Grupos validados contra totales oficiales | 52 de 52 OK |
| Alertas en el ciclo del poller | 4 AVISO (distritos sin actas); 0 ERROR; 0 en cuarentena |
| Hallazgos abiertos | ubigeos sin nombre o ambiguos (ver adenda), cortes mezclados y dos registros con corte rezagado |

---

## 2. Qué se cerró y qué prueba lo respalda

| Mejora | Comportamiento | Pruebas que la cubren |
|---|---|---|
| Nombres desde el GeoJSON (`geo.py`) | Distrito sin nombre o con id repetido se marca, no se inventa; `--refrescar-ubigeos` renueva la caché | `test_geo_y_nombres`, `test_geo_distrito_sin_nombre_y_id_repetido`, `test_geo_refrescar_cache` |
| `--departamento` | Resuelve el departamento, junta todas sus provincias e ignora las que ONPE devuelve de otro departamento | `test_resolver_departamento`, `test_departamento_junta_todas_sus_provincias`, `test_main_departamento_de_punta_a_punta` |
| Reintentos y lectura partida | Ante error de suma se reintenta (2 reintentos); si adopta un corte nuevo, se queda con él; si persiste, va a cuarentena y se vuelve a pedir en el ciclo siguiente | `test_poller_lectura_partida_reintenta_y_adopta_el_corte_nuevo`, `test_poller_lectura_partida_persistente_va_a_cuarentena_y_se_reintenta`, `test_transmision_vista_por_alcance` |
| AVISO distinto de ERROR | Un AVISO (p. ej. suma de % válidos = 0) no provoca reintentos | `test_poller_aviso_no_provoca_reintentos`, `test_analytics_separa_error_de_aviso` |
| Desafío anti-bots | `202` con desafío: se registra BLOQUEADO, se detiene el ciclo y no se evade | `test_desafio_detiene_el_ciclo` |
| Ciclo con checkpoint | El ciclo guarda estado y se valida | `test_ciclo_checkpoint_y_validacion` |
| Detección de rupturas (`analytics`) | Marca caídas de votos entre cortes consecutivos; las diferencias que cruzan una ruptura no se leen como cambios reales; detalle en `rupturas.csv` | `test_rupturas_deteccion_y_marcas`, `test_rupturas_en_evolucion_ranking_y_main`, `test_regional_y_analytics`, `test_lider_ignora_especiales_y_orden` |
| `validar` | Clasifica cada grupo (OK, DESFASE, ERROR, AVISO, INCOMPLETO, SIN_OFICIAL, FALLO), escribe CSV de detalle, admite `--excluir-provincias CARGO:PROVINCIA` y devuelve códigos de salida | `test_validar_clasifica_desfase_error_aviso`, `test_validar_incompleto_sin_oficial_y_exclusiones`, `test_validar_main_csv_filtros_y_codigos_de_salida`, `test_validar_ok_con_totales_reales_de_onpe` |

---

## 3. Pruebas offline

`python tests/test_offline.py` → **21 pruebas pasaron** (18-oct-2026).

Varias líneas de la salida parecen errores y no lo son: las emiten las pruebas que ejercitan a propósito las rutas de fallo.

| Línea en la salida | Qué la produce |
|---|---|
| `ONPE devolvio provincias de otro departamento, se ignoran: ['140100']` | Filtro de provincias ajenas (`--departamento`) |
| `Desafio anti-bots ... BLOQUEADO; no se evade ... Ciclo detenido` | Prueba del desafío anti-bots |
| `el distrito 120113 no tiene nombre en el GeoJSON de ONPE` | Aviso del módulo de nombres, con el caso real de Trujillo |
| `[AVISO] suma_pct_validos` en `DIST UNO` | Prueba de que un AVISO no dispara reintentos |
| `lectura partida ... en cuarentena` y `[ERROR] suma_emitidos/suma_validos` en `DIST UNO` | Pruebas de cuarentena y de transmisión vista por alcance |
| Bloque `AVISO: 2 serie(s) ... ruptura` y rankings con `DISTRITO SINT` | Prueba de rupturas con datos sintéticos |

Los datos de estas pruebas son sintéticos (`DIST UNO`, ubigeo 990101, `DISTRITO SINT`) y los consolidados se escriben en un directorio temporal, no en `data/`.

---

## 4. Evidencia en corridas reales

| Departamento | Corrida | Snapshots | Grupos | Resultado | Detalle |
|---|---|---|---|---|---|
| Cusco | 17-oct-2026 (según el resumen del proyecto) | 232 | 14 | 14 OK | salidas completas pendientes |
| La Libertad | 18-oct, 01:05–01:08 | 168 | 13 | 13 OK | `validacion_20261018T060853Z.csv` |
| Lima | 18-oct, 01:11–01:18 | 299 | 11 | 1 INCOMPLETO; con `--excluir-provincias regional:140100`, 11 OK | `validacion_20261018T061828Z.csv` (inicial), `...T062254Z.csv`, `...T171821Z.csv` |
| Cajamarca | 18-oct, 01:23–01:28 y recaptura 12:20–12:25 | 254 | 14 | 14 OK en ambas | `validacion_20261018T062828Z.csv`, `...T172649Z.csv` |

Invariantes comprobados con cifras:

- **Cobertura:** 232 + 168 + 299 + 254 = 953 snapshots, la misma cifra que dejó la Fase 3. La recaptura reprodujo el universo.
- **Distritos por departamento:** La Libertad 84 (12 provincias), Lima 171 (10 provincias), Cajamarca 127 (13 provincias). Los conteos por provincia que imprime `validar` suman esas cifras.
- **Lima, regional:** 43 distritos de Lima provincia devuelven `204` ("sin datos"); el regional queda con 128 distritos y cuadra con el total oficial al excluir la provincia 140100.
- **Lima, estabilidad:** la revalidación de las 12:18, unas 11 h después de la captura, sigue dando 11 de 11 OK.

---

## 5. Hallazgos de las corridas

### 5.1 Ubigeos sin nombre o ambiguos — CONFIRMADO
Ver la adenda `ubigeos-hallazgos-erm2026.md`. En Lima (171) y Cajamarca (127) todos los distritos salen con nombre; en La Libertad solo el 120113. Los nombres de 120113, 070916 y 070918 quedan resueltos con el catálogo ONPE `/assets/ubig/v1.json` (visto en el HAR del 18-oct-2026): ALTO TRUJILLO, KUMPIRUSHIATO y MANITEA; el cruce con INEI sigue pendiente.

### 5.2 Distritos sin actas — CONFIRMADO
URPAY (120612) y LUCMA (121102), en La Libertad, tienen 0.0% de actas en provincial y regional: 4 AVISO `suma_pct_validos=0.000`, sin reintentos. El partido que aparece como líder (con 0.00%) es solo el primero de la lista, no un resultado. Estos registros no deben entrar en rankings de líder. El 19-oct-2026 se comprobó en la web oficial de ONPE que URPAY también muestra 0% de actas contabilizadas, así que el vacío viene de la fuente (LUCMA tiene los mismos datos en la API; no se contrastó aparte).

### 5.3 Cortes mezclados dentro de un ciclo — CONFIRMADO
ONPE publica un corte cada 4,5 a 5,6 minutos y un ciclo de departamento dura de 3 a 6, por lo que casi siempre cruza uno.

| Corrida | Cargo | Corte | Cambia en |
|---|---|---|---|
| La Libertad | regional | `060025Z` → `060600Z` | MOLLEBAMBA (120703) |
| Lima | provincial | `060600Z` → `061032Z` | MALA (140408) |
| Lima | regional | `061032Z` → `061525Z` | PATIVILCA (140903) |
| Cajamarca | regional | `062024Z` → `062523Z` | JOSE SABOGAL (061206) |
| Cajamarca, recaptura | regional | `171600Z` → `172031Z` | SOROCHUCO (060309) |

`validar` no marcó ningún DESFASE en estos casos.

### 5.4 Registros con corte rezagado — CONFIRMADO el hecho, HIPÓTESIS la causa
Dos snapshots llevan un corte una posición más antiguo que sus vecinos de la misma pasada:

- Corrida de la madrugada: provincial de LOS BAÑOS DEL INCA (060107) en `061525Z`, entre registros en `062024Z`.
- Recaptura de las 12:20: regional de CHANCAYBAÑOS (060903) en `171600Z`, entre registros en `172031Z`.

En ambos casos las cifras coinciden con las de la otra corrida (25.77% y 29.95%), y en la recaptura LOS BAÑOS DEL INCA ya sale alineado en `171600Z`. Son distritos distintos cada vez, así que no parece una propiedad del distrito. **Hipótesis (sin confirmar):** respuesta servida con estampa anterior (caché o nodo rezagado). `validar` dio OK en los dos casos, pero si los votos hubieran cambiado entre cortes, el grupo habría mostrado DESFASE: la red de seguridad funciona.

### 5.5 Estabilidad de Cajamarca entre la madrugada y las 12:20 — CONFIRMADO (cotejo puntual)
Los 8 registros con actas inferiores a 100% no variaron en unas 11 h: provincial CHOTA 99.3% y LAJAS 97.4%; regional CHOTA 99.3%, QUEROCOTILLO 97.6%, LLAMA 94.7%, PACCHA 93.8%, BAMBAMARCA 99.5% y ANDABAMBA 80.0%. ONPE sigue publicando cortes cada ~5 minutos, pero el contenido de esos distritos no cambió. Un cotejo completo exige comparar los CSV de `data/`.

### 5.6 Reintento por red — CONFIRMADO
En Lima hubo un `reintento 1/4 en 1.4s (error de red (SSLError))` antes de PACHANGARA (141005); se recuperó solo.

### 5.7 Nombres repetidos — CONFIRMADO
Dentro de Lima: SAN LUIS (140138, 140413), MIRAFLORES (140115, 140718) y SAN ANTONIO (140412, 140615). Dentro de Cajamarca: SANTA CRUZ (060511, 060901). Los cruces van siempre por ubigeo de 6 dígitos (texto), nunca por nombre.

### 5.8 Nombre de partido cortado — HIPÓTESIS
En Lima aparece "PARTIDO POLÍTICO PRIN" (Huacho, Hualmay, Caleta de Carquín, San Mateo de Otao y Sumbilca). Otros nombres salen completos y más largos, por lo que no parece recorte del poller. No completarlo a mano: confirmar contra el campo oficial de agrupaciones.

---

## 6. Candidatas para la Fase 4 (sin implementar; requieren visto bueno)

1. Que `validar` o el poller registren cuántos cortes distintos mezcla cada grupo, y marquen como "rezagado" un snapshot cuyo corte sea inferior al máximo ya visto en el ciclo (5.3 y 5.4).
2. Excluir de rankings de líder los registros con 0.0% de actas (5.2).
3. Cruzar con INEI los nombres de 120113, 070916 y 070918 (ya resueltos con el catálogo ONPE) y confirmar el nombre completo del partido cortado (5.8).
4. Fase 4 propiamente dicha: capturar el HAR de alcalde distrital, consejeros y regidores; validar con `mesa/totales`, el resumen y el mapa de calor; revisar la deduplicación por contenido; vigilar la segunda elección regional del 29 de noviembre.

## 7. Pendiente del cierre documental

- Entrada de bitácora de Cusco con las salidas completas de sus corridas.
- Pegar la adenda de ubigeos al final de `ubigeos.md` del módulo Perú.

---

## Anexo A. Entradas de bitácora (formato común)

### A.1 La Libertad, 18-oct-2026

**Comando 1:** `python -m erm2026.poller --departamento "la libertad" --una-vez` (01:05:13 a 01:08:37)
- `Departamento 120000 (LA LIBERTAD): 12 provincias` y `84 distritos, cargos ['provincial', 'regional']`: el ciclo prevé 168 snapshots.
- `provincial/regional DISTRITO: PARTIDO X % | actas % | archivo.json`: snapshot guardado; el sufijo `...Z` es el corte oficial.
- Cortes: `060025Z`; el regional pasa a `060600Z` desde MOLLEBAMBA (120703).
- `SIN NOMBRE 120113`: distrito sin nombre en el GeoJSON, con datos en ambos cargos.
- `[AVISO] suma_pct_validos=0.000` (URPAY y LUCMA, ambos cargos): 0.0% de actas.
- `Ciclo: guardados 168, sin_cambios 0, vacios 0, con_problemas 4, cuarentena 0`: todo guardado; los 4 son los AVISO.

**Comando 2:** `python -m erm2026.validar --departamento "la libertad"` (01:08:38 a 01:08:52)
- `Validando provincial 1201xx … 1212xx` (3 a 13 distritos) y `Validando regional 120000 (84 distritos con snapshot)`.
- `OK 13`: las 12 provinciales y el regional coinciden con el total oficial.
- `Detalle: data/validacion/validacion_20261018T060853Z.csv`.

### A.2 Lima, 18-oct-2026

**Comando 1:** `python -m erm2026.poller --departamento lima --una-vez` (01:11:46 a 01:18:14)
- `Departamento 140000 (LIMA): 10 provincias` y `171 distritos`: el ciclo prevé 342 consultas.
- `regional DISTRITO: sin datos (204)` (43 líneas): Lima provincia no tiene regional; cuenta como vacío, no como error.
- `reintento 1/4 en 1.4s (error de red (SSLError))`: falla momentánea, recuperada (PACHANGARA).
- Cortes: provincial `060600Z` → `061032Z` en MALA; regional `061032Z` → `061525Z` en PATIVILCA.
- `Ciclo: guardados 299, sin_cambios 0, vacios 43, con_problemas 0, cuarentena 0`: 171 + 128 snapshots.

**Comando 2:** `python -m erm2026.validar --departamento lima` (01:18:16 a 01:18:28)
- `OK 10 / INCOMPLETO 1`: el regional tiene 128/171 distritos; faltan los 43 de la provincia 140100.
- `Detalle: data/validacion/validacion_20261018T061828Z.csv`.

**Comando 3:** `python -m erm2026.validar --departamento lima --excluir-provincias regional:140100` (01:22:40 a 01:22:53 y de nuevo 12:18:07 a 12:18:20)
- `--excluir-provincias regional:140100`: no exige el regional de Lima provincia.
- `OK 11`: las 10 provinciales y el regional coinciden con el total oficial; el INCOMPLETO queda resuelto.
- `Detalle: ...validacion_20261018T062254Z.csv` y `...validacion_20261018T171821Z.csv`.

### A.3 Cajamarca, 18-oct-2026

**Comando 1:** `python -m erm2026.poller --departamento cajamarca --una-vez` (01:23:04 a 01:28:10)
- `Departamento 060000 (CAJAMARCA): 13 provincias` y `127 distritos`: el ciclo prevé 254 snapshots.
- Cortes: casi todo `062024Z`; el provincial de LOS BAÑOS DEL INCA sale en `061525Z` (rezagado) y el regional pasa a `062523Z` desde JOSE SABOGAL.
- `Ciclo: guardados 254, sin_cambios 0, vacios 0, con_problemas 0, cuarentena 0`: sin alertas.

**Comando 2:** `python -m erm2026.validar --departamento cajamarca` (01:28:11 a 01:28:27)
- `Validando provincial 0601xx … 0613xx` (3 a 19 distritos) y `Validando regional 060000 (127 distritos con snapshot)`.
- `OK 14`. `Detalle: ...validacion_20261018T062828Z.csv`.

**Recaptura (12:20:00 a 12:25:07) y validación (12:26:32 a 12:26:48):** mismos comandos.
- Cortes `171600Z` y `172031Z` (cambio en SOROCHUCO, 060309); el regional de CHANCAYBAÑOS (060903) sale en `171600Z`, rezagado.
- `Ciclo: guardados 254, sin_cambios 0, vacios 0, con_problemas 0, cuarentena 0`; `OK 14`; `Detalle: ...validacion_20261018T172649Z.csv`.

### A.4 Pruebas offline, 18-oct-2026

**Comando:** `python tests/test_offline.py`
- Una línea `OK test_...` por prueba (21) y, al final, `21 pruebas pasaron`.
- Las líneas de aviso intermedias son salida esperada de pruebas de fallo (ver sección 3).

### A.5 Cusco, 17-oct-2026 (resumen; faltan las salidas completas)

- `validar --departamento cusco`: 14 grupos, 14 OK.
- `poller --departamento cusco --una-vez`: 232 guardados, 0 con problemas, 0 en cuarentena; una segunda corrida dio 231 guardados y 1 `sin_cambios`.
