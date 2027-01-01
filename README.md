# ERM2026: del portal de ONPE a datos validados y comparables

![CI](https://github.com/DataBry00/erm2026-electoral/actions/workflows/ci.yml/badge.svg)

**[Ver la demo: primera elección](https://databry00.github.io/erm2026-electoral/)** · **[Segunda elección regional](https://databry00.github.io/erm2026-electoral/segunda-eleccion.html)**

![Página de la segunda elección regional: mapa y resultados del conteo](docs/img/segunda-eleccion.png)

> **Datos no oficiales.** Provienen del portal de ONPE y corresponden a cortes concretos. No sustituyen a las cifras de
> ONPE ni a las del JNE.

## En resumen

Proyecto personal de ingeniería y análisis de datos sobre las Elecciones Regionales y Municipales 2026 del Perú. Un
*pipeline* en Python descarga los resultados por distrito, los valida contra los totales oficiales y los convierte en
análisis y páginas interactivas.

## El caso

### Problema

El portal permite consultar el conteo, pero seguir **cómo cambia** exige guardar cada corte, comparar miles de unidades
y saber si las cifras cuadran. Además, ONPE puede cambiar de corte a mitad de una descarga, y los datos de la primera
elección dejaron de estar disponibles por el mismo endpoint cuando empezó la segunda.

### Objetivo

Responder con datos verificables:

- ¿Cómo avanza el recuento y cuántas actas siguen en el JEE?
- ¿Qué tan ajustados están los resultados?
- ¿Quién va primero en cada región y qué cambió en la segunda elección?

### Solución

`Portal de ONPE → poller → validación → cortes fechados → análisis → páginas web`

### Alcance

| Dimensión | Cobertura |
|---|---|
| Primera elección | 25 departamentos, 1892 distritos; cargos provincial, regional, consejero y distrital |
| Segunda elección regional | 15 regiones, 1180 distritos, 42 929 actas |

## Resultados destacados

- En **7 de las 15 regiones** de la segunda elección ganó quien no iba primero en la primera.
- Tumbes, Moquegua, Piura y Loreto se definieron por menos de 1 punto de los votos válidos.
- La segunda elección quedó cubierta hasta el corte del 17-dic-2026, sin actas en el JEE ni pendientes.

![Margen final y remontadas en la segunda elección regional](analisis/salidas/06_margen_y_remontadas.png)

Se reproduce con `python analisis/comparar_elecciones.py`, que necesita los datos descargados. Los porcentajes no dicen
de quién vinieron los votos.

**Primera elección: partido en primer lugar por región** (foto parcial del 31-oct-2026, 22:05 UTC)

![Partido en primer lugar por región](analisis/salidas/04_mapa_nacional.png)

**Primera elección: margen entre el primer y el segundo lugar** (foto parcial del 21-oct-2026, 23:40 UTC)

![Distribución del margen entre el primer y el segundo lugar](analisis/salidas/02_histograma_margenes.png)

Más tablas y gráficos en [`analisis/salidas/`](analisis/salidas).

## Retos técnicos y decisiones

| Reto | Decisión | Beneficio |
|---|---|---|
| ONPE cambia de corte entre dos peticiones | Reintentar y, si persiste, poner en cuarentena | No se guardan lecturas incoherentes como válidas |
| La hora del corte avanza sin que cambien los datos | Deduplicar por huella de contenido | Solo se guardan cambios reales |
| Saber si la descarga es correcta | Comparar sumas con los totales oficiales | Diferencias visibles y clasificadas |
| `/actas` responde con un desafío anti-bots | No eludirlo y trabajar con agregados por distrito | Respeto a los controles del portal, sin detalle por acta |
| La primera elección ya no se puede volver a descargar | Versionar un resumen por región | La comparación queda disponible en el repo |

## Instalación

Requiere Python 3.12.

```bash
git clone https://github.com/DataBry00/erm2026-electoral.git
cd erm2026-electoral
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q tests
```

`numpy` está fijado en 1.26.4: con numpy 2.x, Python se cerró con «Instrucción ilegal» en un equipo con un procesador
antiguo (la causa probable son instrucciones que ese procesador no tiene).

## Prueba rápida sin red

[`data/ejemplo/`](data/ejemplo) contiene una muestra de resultados reales de la provincia de Lima (cargos provincial y
distrital, capturas entre el 15 y el 22 de octubre de 2026, hora UTC). Con ella se ejecutan los análisis sin descargar nada:

```bash
python analisis/avance_actas.py --data-dir data/ejemplo --salida salidas_ejemplo
python analisis/margenes.py --data-dir data/ejemplo --salida salidas_ejemplo
python analisis/mapa_jee_lima.py --data-dir data/ejemplo --geojson data/geo/provincia_140100.geojson --salida salidas_ejemplo
python analisis/mapa_nacional.py --data-dir data/ejemplo --geojson data/geo/peru_base.geojson --salida salidas_ejemplo
python -m erm2026.analytics --data-dir data/ejemplo     # escribe consolidado_votos.csv y rupturas.csv en esa carpeta
```

Las tablas salen por pantalla; los CSV y gráficos, en `salidas_ejemplo/`. La muestra solo trae Lima Metropolitana, así
que en el mapa nacional el resto de las regiones queda en gris.

## Uso con datos reales

```bash
python -m erm2026.poller --departamento cusco --una-vez                          # una descarga
python -m erm2026.poller --departamento cajamarca --cargos consejero distrital --una-vez
python -m erm2026.poller --provincia 140100 --una-vez                            # provincia de Lima (por defecto)
python -m erm2026.poller --departamento cusco                                    # cada 300 s hasta Ctrl+C
python -m erm2026.validar --departamento cusco                                   # compara con los totales oficiales
python -m erm2026.analytics --cargo provincial                                   # consolida y resume un cargo
python -m erm2026.participacion                                                  # participación ciudadana por departamento y provincia (--solo-departamentos: más rápido)
python analisis/dashboard.py                                                     # página interactiva del conteo (escribe analisis/salidas/04_dashboard.html; --salida docs --nombre index.html la deja en docs/)
```

Los comandos también existen como `erm2026-poller`, `erm2026-validar`, `erm2026-analytics` y `erm2026-participacion`. Por defecto el poller
descarga los cargos provincial y regional (`--cargos consejero distrital` añade los otros dos); `--forzar` guarda siempre y `--refrescar-ubigeos` vuelve a leer los nombres de
distrito desde ONPE.

Todo se escribe en `data/`: `snapshots/` (un JSON por cargo, distrito y corte), `cuarentena/`, `estado.json`
(checkpoint), `ubigeos/` (caché de nombres), `validacion/`, `participacion/`, `logs/poller.log`, `consolidado_votos.csv` y `rupturas.csv`.
Esta carpeta está ignorada por git, salvo `data/ejemplo`, `data/geo` y el catálogo `data/ubigeos/v1.json`.

`validar` clasifica cada grupo como OK, DESFASE, ERROR, AVISO, INCOMPLETO, SIN_OFICIAL o FALLO y termina con código 0
(sin ERROR), 1 (con ERROR) o 2 (no se pudo completar).

## Cómo funciona

1. Pregunta a ONPE por la última transmisión (`/fecha/listarFecha`). Si no cambió y no quedan unidades pendientes, el
   ciclo termina sin descargar nada.
2. Para cada unidad (cargo × distrito) pide los totales; si el corte es nuevo, pide los votos por agrupación y valida las
   sumas.
3. Si las sumas no cuadran porque ONPE cambió de corte entre las dos peticiones (lectura partida), vuelve a pedir; si
   persiste, la lectura va a `data/cuarentena/` y la unidad queda pendiente para el siguiente ciclo.
4. Guarda `snapshots/{cargo}_{ubigeo}_{corte}.json`, con la hora del servidor en el nombre, solo si el contenido cambió
   (huella de contenido; ONPE avanza la hora del corte aunque los datos no cambien). `estado.json` permite reanudar.
5. `validar` suma el último snapshot de cada distrito de una provincia o departamento y lo compara con el total oficial.
6. `analytics` y los scripts de `analisis/` consolidan los snapshots, detectan rupturas (caídas de votos entre cortes) y
   generan CSV y gráficos.

## Respeto a ONPE

- Solo usa endpoints públicos del portal de resultados. **No usa** `/actas` ni `/actas/observadas`: responden con un
  desafío anti-bots (AWS WAF) y el proyecto **no intenta resolverlo ni eludirlo**; si recibe uno, se detiene y termina
  con código 2.
- Pausa mínima de 0,6 s entre peticiones; hasta 4 reintentos con espera exponencial (tope de 60 s) solo ante 429, errores
  5xx o de red; el ciclo se detiene tras 5 fallos seguidos.
- Las peticiones se hacen con `curl_cffi`, impersonando un navegador. El proyecto no resuelve ningún desafío.

## Estructura

```text
erm2026/            paquete: constantes, ubigeos, snapshots, cliente_onpe, validadores, geo, poller, validar, analytics, participacion
analisis/           scripts de análisis (avance_actas, margenes, mapa_jee_lima, mapa_nacional, construir_mapa_base, dashboard) y salidas/ con los resultados versionados
data/ejemplo/       muestra de datos reales (Lima provincia) para ejecutar los análisis sin red
data/geo/           GeoJSON de ONPE de la provincia de Lima y mapa base nacional (peru_base.geojson, 26 regiones; se regenera con analisis/construir_mapa_base.py)
tests/              pruebas sin red; tests/fixtures guarda respuestas reales de ONPE
docs/               documentos de cada fase y hallazgos sobre ubigeos, más index.html (la página del dashboard, generada)
```

## Pruebas y calidad

Las pruebas no usan red: reproducen respuestas reales de ONPE guardadas en `tests/fixtures`.

```bash
pytest -q tests
ruff check erm2026 analisis tests
ruff format --check erm2026 analisis tests
```

La integración continua (GitHub Actions) ejecuta esos tres comandos en cada *pull request* y en cada `push` a `main`,
incluida una prueba de humo de «Prueba rápida sin red». Un segundo trabajo prueba las dos páginas publicadas con jsdom
(`npm ci && npm run test:web`).

## Documentos

- [`docs/fase-4-cargos-consejero-y-distrital.md`](docs/fase-4-cargos-consejero-y-distrital.md): incorporación de los cargos de consejero y distrital.
- [`docs/endpoints-fase4-erm2026.md`](docs/endpoints-fase4-erm2026.md): endpoints de esos cargos.
- [`docs/ubigeos-hallazgos-erm2026.md`](docs/ubigeos-hallazgos-erm2026.md): hallazgos sobre códigos y nombres de distritos.
- [`docs/bitacora-cusco-erm2026.md`](docs/bitacora-cusco-erm2026.md): bitácora de la captura de Cusco.
- [`docs/cierre-mejoras-erm2026.md`](docs/cierre-mejoras-erm2026.md): cierre de mejoras.
- [`docs/segunda-eleccion-regional-erm2026.md`](docs/segunda-eleccion-regional-erm2026.md): descarga y página de la segunda elección regional, con su bitácora de comandos.
- [`docs/dashboard.md`](docs/dashboard.md): cómo regenerar y publicar las páginas.

## Limitaciones

- La primera elección es una foto parcial: las salidas 01 a 03 llegan hasta el 21 de octubre de 2026, la 04 hasta el
  31 de octubre y su página hasta el 23 de noviembre.
- Hay dos mapas: el de actas enviadas al JEE por distrito, solo para la provincia de Lima, y el nacional del primer
  lugar por región. Este último se construyó uniendo las provincias que publica ONPE por departamento (Lima se
  separa en región y Lima Metropolitana) y simplificando unos 550 m: sirve para figuras nacionales, no para medir
  superficies.
- El cruce de nombres con INEI no está hecho; los códigos de ONPE no coinciden con los de INEI.
- Los regidores no se incluyen porque ONPE no publica su información.

## Licencia

El código se publica con licencia [MIT](LICENSE). Los datos de ONPE son información pública de ONPE y no están cubiertos
por esa licencia.
