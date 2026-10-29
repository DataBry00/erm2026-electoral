# ERM2026 — Fase 4: consejero regional y municipal distrital

**Fecha de cierre:** 20-oct-2026
**Alcance:** incorporar al scraper ONPE ERM2026 los cargos `consejero` (idEleccion 2) y `distrital` (idEleccion 4), opcionales vía `--cargos`, en Lima, Cajamarca, La Libertad y Cusco.
**Estado:** cerrada. 36 pruebas offline OK y corridas reales validadas (ver sección 3).

Convención de estados (skill `gov-open-data-finder-peru`, regla 1): CONFIRMADO, HIPÓTESIS, PENDIENTE. Todo lo que no sale de una salida pegada en el proyecto va marcado como tal. Las corridas del 19-oct provienen de los resúmenes registrados en el proyecto, no de salidas completas pegadas.

---

## 1. Resumen

| Indicador | Resultado |
|---|---|
| Cargos añadidos | `consejero` (ruta `eleccion-consejero`, idEleccion 2) y `distrital` (ruta `eleccion-distrital`, idEleccion 4) |
| Regidores | Fuera de alcance: la información de cada regidor (nombres, estudios) no está en la página de ONPE (decisión del 18-oct-2026) |
| Pruebas offline | 29 con el parche de la Fase 4; 33 con `fase4b`; 36 con `fase4c` (20-oct-2026) |
| Consejero | 47 provincias de los 4 departamentos cuadran con el total oficial (Lima provincia no tiene consejero; sus 43 distritos responden 204) |
| Distrital | 48 distritos capitales sin elección distrital (204); no existe total oficial por provincia (204), `validar` solo comprueba que el grupo esté completo |
| Hallazgos abiertos | Diferencia de 1 voto en MIRAFLORES (140115) estable en 5 cortes; cuatro distritos del norte de Lima que siempre van un corte detrás |

---

## 2. Qué se cambió

### 2.1 Parche de la Fase 4 (aplicado el 18/19-oct-2026)
Añade ambos cargos en `ROUTES`, `validar` y `analytics`. Fuente de los endpoints: tres HAR del 18-oct-2026 (`autoridades.har`, `autoridades_reg.har`, `autoridades_mun.har`), todos desde la página de resumen de ONPE. Seis fixtures `f4_` en `tests/fixtures`. Resultado: 29 pruebas OK.

### 2.2 Parche `fase4b-erm2026.patch` (aplicado el 20-oct-2026)

| Archivo | Cambio |
|---|---|
| `validadores.py` | `TOLERANCIA_EMITIDOS = 2`. Si los votos válidos cuadran exactamente y las filas difieren de `totalVotosEmitidos` en 2 votos o menos, se emite el AVISO `emitidos_dentro_de_tolerancia` en lugar del ERROR `suma_emitidos`. Fuera de esa condición sigue siendo ERROR. |
| `validar.py` | `clasificar` compara contra el corte del snapshot **más viejo** del grupo: si alguno es anterior al oficial, DESFASE (recapturar). Columna nueva `rezagados` (en pantalla y en el CSV) con los distritos que tienen snapshot anterior al oficial. |
| `tests/test_offline.py` | 4 pruebas nuevas: `test_clasificar_con_el_corte_mas_viejo_del_grupo`, `test_validar_snapshot_rezagado_es_desfase_y_se_nombra`, `test_emitidos_fuera_por_poco_es_aviso_solo_si_los_validos_cuadran` y `test_poller_emitidos_fuera_por_poco_se_guarda_con_aviso_y_sin_reintentos`. |

`poller.py` y `analytics.py` no cambian en este parche. Como el AVISO nuevo no está en `CODIGOS_LECTURA_PARTIDA`, no provoca reintentos ni cuarentena, y la marca `con_error` de analytics (busca `[ERROR]`) no se activa. La tolerancia es una decisión de criterio del proyecto: relaja `suma_emitidos` solo con válidos exactos y diferencia mínima, y deja el hecho registrado como AVISO.

### 2.3 Parche `fase4c-erm2026.patch` (aplicado el 20-oct-2026): distritos con 0 votos tal cual

Decisión del proyecto: si un distrito tiene 0 votos porque ONPE no tiene conteo ahí, se muestra tal cual, sin líder inventado y sin excluirlo.

| Archivo | Cambio |
|---|---|
| `poller.py` | `lider()` devuelve `None` si ninguna agrupación tiene votos. El log pasa a `sin votos contabilizados (0 votos, actas X%)` en lugar de nombrar a la primera agrupación de la lista. No atribuye ninguna causa. |
| `analytics.py` | Función nueva `distritos_sin_votos` y bloque `Distritos sin votos contabilizados en <cargo>` en la salida, con ubigeo, distrito, votos (0) y actas contabilizadas. Siguen contando en la columna `distritos` del ranking, con 0 votos. |
| `tests/test_offline.py` | 3 pruebas nuevas (`test_lider_sin_votos_es_none`, `test_poller_distrito_sin_votos_se_muestra_tal_cual_sin_lider`, `test_analytics_distritos_sin_votos_se_listan_tal_cual`) y parámetro opcional `actas` en `_snap`. |

No cambian `validar` ni `validadores.py`: el AVISO `suma_pct_validos=0.000` de esos distritos sigue apareciendo en cada ciclo.

---

## 3. Evidencia en corridas reales

| Cargo | Departamento | Fecha | Guardados | Vacíos | Cuarentena | `validar` |
|---|---|---|---|---|---|---|
| Consejero | Cajamarca | 19-oct | 127 | 0 | 0 | 13 de 13 OK |
| Consejero | Lima | 19-oct | 128 | 43 (Lima provincia) | 0 | 9 de 9 OK |
| Consejero | La Libertad | 19-oct | 84 | 0 | 0 | 12 de 12 OK (2 AVISO: URPAY y LUCMA, sin actas) |
| Consejero | Cusco | 19-oct | 115 (+1 recapturado) | 0 | 1 (CUSCO 070101), resuelto al recapturar | 13 de 13 OK tras recapturar (antes: 12 OK y 1 ERROR) |
| Distrital | Cajamarca | 19-oct | 114 | 13 capitales | 0 | 13 SIN_OFICIAL |
| Distrital | La Libertad | 19-oct | 72 | 12 capitales | 0 | 12 SIN_OFICIAL (2 AVISO: URPAY y LUCMA) |
| Distrital | Cusco | 19-oct | 102 (+1 recapturado) | 13 capitales | 1 (SAYLLA 070107), resuelto al recapturar | 13 SIN_OFICIAL |
| Distrital | Lima | 19-oct | 160 | 10 capitales | 1 (MIRAFLORES 140115) | 9 SIN_OFICIAL y 1 INCOMPLETO (41/42) |
| Distrital | Lima | 20-oct, 02:39 (con `fase4b`) | 161 | 10 capitales | 0 | 10 SIN_OFICIAL (Lima 42/42) |
| Consejero | Cusco | 20-oct, 12:01 | 116 | 0 | 0 | 13 de 13 OK |
| Provincial + regional | La Libertad | 20-oct, 18:19 (con `fase4c`, `--forzar`) | 168 | 0 | 0 | sin `validar` en esta corrida; 4 AVISO (URPAY y LUCMA) |
| Distrital | Cusco | 20-oct, 12:04 | 103 | 13 capitales | 0 | 13 SIN_OFICIAL |

Detalle de las validaciones: `validacion_20261019T052040Z.csv`, `...T052416Z.csv`, `...T052845Z.csv`, `...T053448Z.csv`, `validacion_20261020T000146Z.csv`, `...T004201Z.csv`, `...T074330Z.csv`, `...T170144Z.csv` (Cusco provincial y regional) y `...T170657Z.csv` (Cusco consejero y distrital).

Invariantes comprobados con cifras (HAR del 18-oct, `validadores.py`): 8 de 8 pares participantes/totales/mesa sin incidencias, incluido distrital 140133 (95,076 emitidos, 89,307 válidos).

---

## 4. Hallazgos

### 4.1 Distritos capitales sin elección distrital — CONFIRMADO el hecho, HIPÓTESIS el motivo
Los 48 distritos capitales (10 de Lima, 13 de Cajamarca, 12 de La Libertad y 13 de Cusco) responden 204 a nivel distrito. Los esperados por provincia de Lima (42, 4, 6, 15, 11, 31, 32, 11, 4 y 5) suman 161 y es lo que se captura. Que el motivo sea que la municipalidad provincial gobierna su capital es HIPÓTESIS.

### 4.2 Distrital no tiene total oficial por provincia — CONFIRMADO; otros niveles PENDIENTE
`resumen-general/totales` con `idEleccion=4` y `ubigeo_nivel_02` responde 204 en las 48 provincias. `validar` comprueba solo que el grupo esté completo (SIN_OFICIAL); la coherencia de cada distrito la verifica el poller (sumas contra sus propios totales). Si ONPE publica un total distrital en otro nivel (departamento, ámbito) está PENDIENTE de comprobar.

### 4.3 MIRAFLORES (140115), distrital: 1 voto de diferencia — CONFIRMADO el hecho, HIPÓTESIS la causa
- Filas: 11. `totalVotosEmitidos` 95,430; suma de todas las filas 95,429; suma sin 80/81 = 89,461 = `totalVotosValidos` (cuadra); blancos (80) 3,169; nulos (81) 2,799.
- Persistente en 5 cortes: `051532Z` y `052031Z` (19-oct, JSON de cuarentena analizados), y `071543Z`, `072600Z` y `073600Z` (20-oct, por el log del poller).
- Los `porcentajeVotosEmitidos` de las 11 filas se reproducen con denominador 95,429; dos filas (códigos 94 y 123) excluyen 95,430. Las filas son coherentes entre sí; el 95,430 viene del agregado `totales`.
- **HIPÓTESIS:** inconsistencia interna de ONPE entre el agregado y la consulta de participantes. No se sabe cuál de las dos cifras es la correcta.
- Tratamiento: AVISO `emitidos_dentro_de_tolerancia`. El snapshot se guarda (20-oct, corte `073600Z`, actas 99.2%) y el grupo de Lima distrital queda 42/42. Los JSON viejos de `data/cuarentena/` se conservan como evidencia.

### 4.4 CUSCO (070101) consejero y SAYLLA (070107) distrital pasaron por cuarentena — CONFIRMADO transitorio, HIPÓTESIS la causa
- CUSCO: 75,334 contra 75,092 emitidos (+242) y 62,086 contra 61,881 válidos (+205). SAYLLA: 4,546 contra 4,306 (+240) y 3,683 contra 3,479 (+204).
- Recapturados el 19-oct a las 19:41 (corte `003600Z`) cuadraron. HIPÓTESIS: las filas incluían una mesa más que los totales (dos peticiones con cortes distintos que los 2 reintentos, hechos en segundos, no alinearon). Es distinto de MIRAFLORES: aquí la diferencia es de un acta, no de un voto, y se resuelve al recapturar.

### 4.5 Grupo consejero 070100 (Cusco) en ERROR en vez de DESFASE — CONFIRMADO, corregido en `fase4b`
Mientras CUSCO estaba en cuarentena, quedaba en `data/snapshots/` un snapshot anterior de 070101 (corte `162600Z`, de las 11:28 hora local del 19-oct). `clasificar` comparaba el oficial con el corte más nuevo del grupo (`23:46:00Z`, igual al oficial) y marcaba ERROR. Con el parche compara con el más viejo y lo clasifica como DESFASE y nombra el distrito en `rezagados`.

### 4.6 Registros con corte rezagado en Lima distrital — CONFIRMADO el hecho, HIPÓTESIS la causa
En cada corrida ONPE cambia de corte a mitad del ciclo y algunos distritos quedan un corte detrás de sus vecinos.

| Corrida | Corte previo → nuevo (primer distrito con el nuevo) | Registros en el corte previo, tras el cambio |
|---|---|---|
| 19-oct | `051532Z` → `052031Z` (AZANGARO 140705) | CHANCAY, IHUARI, PATIVILCA, SUPE, SUPE PUERTO, CAUJUL |
| 20-oct 02:20 | `071543Z` → `072043Z` (PUTINZA 140732) | IHUARI, PATIVILCA, SUPE, SUPE PUERTO, CAUJUL |
| 20-oct 02:30 | `072600Z` → `073200Z` (OMAS 140719) | IHUARI, PARAMONGA, PATIVILCA, SUPE, SUPE PUERTO, CAUJUL |
| 20-oct 02:39 | `073600Z` → `074025Z` (VEINTISIETE DE NOVIEMBRE 140810) | PATIVILCA, SUPE, SUPE PUERTO, CAUJUL |

- Los distritos PATIVILCA (140903), SUPE (140904), SUPE PUERTO (140905) y CAUJUL (141003) van un corte detrás en las cuatro corridas. Todos están en el norte de Lima (Barranca y Oyón); IHUARI, CHANCAY y PARAMONGA aparecen solo en algunas.
- **Descartado:** que el rezago sea por tener actas por debajo de 100% (PARAMONGA, con 100%, también quedó rezagado el 20-oct 02:30), y que la fecha sea la del último cambio del distrito (cuatro de los cinco distritos comparados entre el 19-oct `051532Z` y el 20-oct `071543Z` tienen cifras idénticas pero la fecha avanzó; SUPE sí cambió, de 68 a 69 actas contabilizadas).
- **HIPÓTESIS:** las peticiones de esa zona se sirven un corte tarde (caché o ruta de publicación distinta). Sin evidencia de la causa.
- **Cusco (20-oct, 11:56 a 12:06):** también hubo rezagados, en otros distritos y todos de la provincia de Cusco: regional CUSCO (070101) y SAN SEBASTIAN (070105) en `165200Z` con el resto en `165600Z`, y distrital CCORCA, POROY, SAN JERONIMO, SAN SEBASTIAN, SANTIAGO y WANCHAQ en `165600Z` con el resto en `170200Z`. En Lima se repiten los mismos cuatro distritos en cada corrida; en Cusco son otros y todos de una misma provincia. Con dos departamentos no se puede decir si hay un patrón común. Detalle en `bitacora-cusco-erm2026.md`.
- En distrital `validar` no puede detectarlo porque no hay total oficial con el que comparar.

### 4.7 URPAY (120612) y LUCMA (121102): 0% de actas — CONFIRMADO en URPAY contra la web oficial
Ambos devuelven 0.0% de actas y 0 votos en provincial, regional, consejero y distrital, con AVISO `suma_pct_validos=0.000`. Desde `fase4c` el poller los registra como `sin votos contabilizados (0 votos, actas 0.0%)` y analytics los lista tal cual (comprobado el 20-oct-2026 en La Libertad, corte `231600Z`). Dato añadido el 21-oct-2026 con `avance_actas.py`: en esos dos distritos **todas** las actas están enviadas al JEE (LUCMA 13 de 13 y URPAY 9 de 9, con 0 contabilizadas en consejero y en regional); es decir, el 0% de actas contabilizadas coincide con tener el 100% de sus actas en el JEE. Que ese sea el motivo de que no haya votos publicados es la lectura natural de los datos, pero la fuente no lo dice de forma explícita. URPAY se verificó en la web oficial de ONPE el 19-oct-2026; LUCMA tiene los mismos datos en la API y no se contrastó aparte.

### 4.8 Lima provincia no tiene consejero — CONFIRMADO a nivel distrito, PENDIENTE a nivel provincia
Los 43 distritos de 140100 responden 204. Si a nivel provincia (`ubigeo_nivel_02`) también es 204 no se consultó.

---

## 5. Pendientes

| # | Pendiente | Estado |
|---|---|---|
| 1 | Cruce de nombres de 120113 (ALTO TRUJILLO), 070916 (KUMPIRUSHIATO) y 070918 (MANITEA) con INEI | PENDIENTE |
| 2 | Distritos con 0% de actas: mostrarlos tal cual en lugar de un líder falso | HECHO (`fase4c`, 20-oct-2026); no se excluyen de los rankings por decisión del proyecto |
| 3 | Total distrital agregado en otro nivel de ONPE | PENDIENTE |
| 4 | Consejero de Lima provincia a nivel provincia | PENDIENTE |
| 5 | Ámbito extranjero | PENDIENTE |
| 6 | Segunda elección regional del 29-nov: vigilar menú de elecciones y proceso activo (ya lo hace `revisar_proceso`) | PENDIENTE |
| 7 | Entrada de bitácora de Cusco con las salidas completas | HECHO (20-oct-2026, `bitacora-cusco-erm2026.md`) |
| 8 | Nombre de partido cortado "PARTIDO POLÍTICO PRIN" (Huacho, Hualmay, Caleta de Carquín, San Mateo de Otao, Sumbilca): confirmar contra el campo oficial | HIPÓTESIS |

---

## Anexo A. Bitácora de las corridas del 20-oct-2026 (hora local)

### A.1 Pruebas con el parche `fase4b`
**Comando:** `python tests/test_offline.py`
- Una línea `OK test_...` por prueba. Al final: `33 pruebas pasaron` (29 previas + 4 nuevas).
- `[AVISO] emitidos_dentro_de_tolerancia: ... 999 difiere en -1 de totalVotosEmitidos=1000; los validos cuadran`: salida esperada de `test_poller_emitidos_fuera_por_poco_se_guarda_con_aviso_y_sin_reintentos` (datos sintéticos).
- Las líneas `[ERROR] suma_emitidos` y `suma_validos` con `1010 != 1000` y `910 != 900` son esperadas: pruebas de lectura partida real.

### A.2 Poller de Lima distrital con el parche (02:39:57 a 02:43:18)
**Comando:** `python -m erm2026.poller --departamento lima --cargos distrital --una-vez`
- `Departamento 140000 (LIMA): 10 provincias` y `171 distritos, cargos ['distrital']`: el ciclo prevé 171 consultas.
- `distrital X: sin datos (204)` (10 líneas): distritos capitales sin elección distrital; cuentan como vacío.
- `distrital X: PARTIDO N% | actas M% | archivo.json`: snapshot guardado; el sufijo `...Z` del archivo es el corte oficial (`073600Z`; desde VEINTISIETE DE NOVIEMBRE, `074025Z`).
- `MIRAFLORES -> [AVISO] emitidos_dentro_de_tolerancia: suma de todas las filas=95429 difiere en -1 de totalVotosEmitidos=95430`: el AVISO nuevo. Sin líneas `reintento` ni `cuarentena`.
- Rezagados tras el cambio de corte: PATIVILCA, SUPE, SUPE PUERTO y CAUJUL en `073600Z`.
- `Ciclo: guardados 161, sin_cambios 0, vacios 10, con_problemas 1, cuarentena 0`: 161 snapshots; el problema es el AVISO de MIRAFLORES.

### A.3 Validación de Lima distrital (02:43:18 a 02:43:29)
**Comando:** `python -m erm2026.validar --departamento lima --cargos distrital`
- `Validando distrital 140100 (42 distritos con snapshot)` … `141000 (5 distritos con snapshot)`: 10 grupos (provincias).
- `SIN_OFICIAL 10`: ONPE responde 204 a nivel provincia en distrital; solo se verifica que el grupo esté completo (`Lima 42/42`).
- `Detalle: data/validacion/validacion_20261020T074330Z.csv`.

### A.4 Corridas previas del 20-oct sin el parche (referencia)
Dos corridas del poller (02:20 y 02:30) reprodujeron la cuarentena de MIRAFLORES (`[ERROR] suma_emitidos ... 95429 != 95430`, 2 reintentos) con los cortes `071543Z` y `072600Z`. Resumen del ciclo en ambas: `guardados 160, vacios 10, con_problemas 0, cuarentena 1`. `validar` en ambas: 9 SIN_OFICIAL y 1 INCOMPLETO (Lima 41/42).

---

## Anexo B. Texto para pegar en `endpoints.md` (reemplaza el bullet de MIRAFLORES y amplía "Cortes")

> **MIRAFLORES (140115), distrital (actualizado el 20-oct-2026):** ERROR `suma_emitidos` en los cortes `051532Z` y `052031Z` (19-oct) y de nuevo, por el log del poller, en `071543Z` y `072600Z` (20-oct): suma de todas las filas 95,429 contra 95,430 en `totalVotosEmitidos`; `suma_validos` cuadra (89,461), blancos 3,169 y nulos 2,799. Los `porcentajeVotosEmitidos` de las filas se reproducen con denominador 95,429 (dos filas, códigos 94 y 123, excluyen 95,430). CONFIRMADO: el desfase de 1 voto está entre el agregado `totales` y las filas de participantes, y es estable en 5 cortes. HIPÓTESIS: inconsistencia interna de ONPE; no se sabe cuál de las dos cifras es la correcta. Con `fase4b` el poller lo guarda con AVISO `emitidos_dentro_de_tolerancia` (corte `073600Z`, actas 99.2%) y el grupo de Lima distrital queda 42/42.

> **Rezagados en distrital de Lima (20-oct-2026):** en las cuatro corridas observadas, PATIVILCA (140903), SUPE (140904), SUPE PUERTO (140905) y CAUJUL (141003) quedan un corte por detrás de sus vecinos después del cambio de corte; IHUARI, CHANCAY y PARAMONGA aparecen en algunas. Descartado: que sea por actas por debajo de 100% (PARAMONGA, con 100%, también) y que la fecha sea la del último cambio del distrito (la fecha avanza aunque las cifras no cambien). HIPÓTESIS sobre la causa: respuestas de esa zona servidas un corte tarde. `validar` los nombra en `rezagados` cuando hay total oficial.
