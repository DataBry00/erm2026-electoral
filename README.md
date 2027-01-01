# ERM2026 — seguimiento del conteo de ONPE

![CI](https://github.com/DataBry00/erm2026-electoral/actions/workflows/ci.yml/badge.svg)

Herramientas en Python para **descargar, validar y analizar** los resultados que ONPE publica por distrito durante el
conteo de las **Elecciones Regionales y Municipales 2026** (Perú): un *poller* que guarda cortes fechados con la hora
del servidor, un validador que los compara con los totales oficiales y análisis del avance del recuento.

> **Resultados parciales, no oficiales.** Los datos son los que ONPE publica en su portal mientras el recuento sigue
> en curso. Las cifras de este repositorio corresponden a un corte concreto y no sustituyen a las de ONPE ni a las del JNE.

Proyecto personal de portafolio (ingeniería y análisis de datos). Las capturas cubren los 25 departamentos (1892
distritos, incluido el Callao) y los cargos provincial, regional, consejero y distrital.

![Página de la segunda elección regional: mapa y resultados del conteo](docs/img/segunda-eleccion.png)

*Página generada por el proyecto para la segunda elección regional (corte del 17-dic-2026).*

## Qué responde

- **¿Cómo avanza el recuento?** Actas contabilizadas, enviadas al JEE y pendientes, por cargo y departamento, y cómo
  cambian entre cortes.
- **¿Qué tan ajustados están los resultados?** Margen entre el primer y el segundo lugar, estabilidad del orden entre
  cortes y una prueba de sensibilidad bajo un supuesto deliberadamente extremo sobre las actas en el JEE (no es una
  predicción).
- **¿Dónde se concentran las actas en el JEE?** Mapa por distrito de la provincia de Lima.
- **¿Quién va primero en cada región?** Mapa nacional del partido en primer lugar por departamento (gobernador
  regional) y en Lima Metropolitana (alcalde), con los resultados más ajustados y las regiones donde el primer lugar
  no llega al 30 % de los votos válidos.
- **¿Los datos son coherentes?** Sumas de votos por distrito y comparación con los totales oficiales agregados de ONPE.

## Ejemplos de resultados

> Las salidas 01 a 04 son fotos de la primera elección con el conteo en curso, no resultados finales.

Salidas versionadas en [`analisis/salidas/`](analisis/salidas) (resultados parciales). Las salidas 01 a 03 se
calcularon con las capturas de Lima, Cajamarca, La Libertad y Cusco, verificadas hasta el
**21 de octubre de 2026, 23:40 UTC**; la salida 04 usa los 25 departamentos, con el último corte de ONPE registrado
el **31 de octubre de 2026, 22:05 UTC**.

**Partido en primer lugar por región (25 departamentos y Lima Metropolitana)**

![Partido en primer lugar por región](analisis/salidas/04_mapa_nacional.png)

El color es el partido que va primero en votos válidos; el rayado marca márgenes menores a un punto y el asterisco,
las regiones donde el primer lugar no llega al 30 % (para gobernador pasarían a una segunda elección regional; la
lista oficial la define el JNE). Los votos se suman por distrito y se validan contra los totales oficiales de ONPE.

**Actas enviadas al JEE por departamento y cargo**

![Actas enviadas al JEE por departamento y cargo](analisis/salidas/01_pct_en_jee.png)

**Evolución de las actas enviadas al JEE**

![Evolución de las actas enviadas al JEE](analisis/salidas/01_serie_actas_jee.png)

**Margen entre el primer y el segundo lugar**

![Distribución del margen entre el primer y el segundo lugar](analisis/salidas/02_histograma_margenes.png)

**Actas enviadas al JEE por distrito de Lima (cargo distrital)**

![Mapa de actas enviadas al JEE por distrito de Lima](analisis/salidas/03_mapa_jee_lima_distrital.png)

**Primera y segunda elección regional**

De las 15 regiones con segunda elección, en 7 ganó quien no iba primero. Tumbes, Moquegua, Piura y Loreto se
definieron por menos de 1 punto. Los porcentajes son sobre votos válidos y no dicen de quién vinieron los votos.
Se reproduce con `python analisis/comparar_elecciones.py`. Usa el corte del 17-dic-2026 de la segunda elección.

![Margen final y remontadas en la segunda elección regional](analisis/salidas/06_margen_y_remontadas.png)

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

## Dashboard

Página interactiva con el avance de actas, la participación, un mapa por región y provincia, hallazgos y una tarjeta por circunscripción. Para regenerarla con datos al día:

```bash
python -m erm2026.poller --departamento cusco --cargos provincial regional consejero distrital --una-vez   # repetir por departamento (acepta varios)
python -m erm2026.participacion                      # participación (unos 2,5 min; incluye provincias)
python analisis/dashboard.py --salida docs --nombre index.html
```

La página usa los cuatro cargos, y el poller por defecto solo baja dos: si se omiten `consejero` y `distrital`, esas tarjetas quedan con un corte anterior.

**Segunda elección regional (6-dic-2026).** Solo hubo gobernador regional, en 15 regiones. Sus datos van aparte, en `data_ser2026/` (también fuera de git), para no mezclarlos con los de la primera elección:

    python -m erm2026.poller --data-dir data_ser2026 --departamento amazonas ancash arequipa cajamarca junin "la libertad" lambayeque lima loreto moquegua pasco piura puno tacna tumbes --cargos regional --una-vez
    ln -sfn "$(pwd)/data/geo" data_ser2026/geo    # mapas por región; -n evita crear el enlace dentro de data/geo si ya existe
    python -m erm2026.participacion --data-dir data_ser2026 --solo-departamentos --departamentos-esperados 15
    python analisis/dashboard.py --data-dir data_ser2026 --salida docs --nombre segunda-eleccion.html --historial analisis/datos/primera_eleccion_regional.json --eyebrow "Especial electoral · Segunda Elección Regional 2026" --titulo "Mapa nacional y resultados del conteo de la segunda elección regional" --nota "Solo hubo segunda elección para gobernador regional en 15 regiones; el resto del mapa aparece sin datos." --enlace-texto "Ver la primera elección" --enlace-url index.html

- `--eyebrow`, `--titulo` y `--nota` cambian los textos de la cabecera; sin ellos la página sale con los de la primera elección.
- `--historial` activa el modo de segunda elección: agrega a cada región el resumen de la primera elección (`analisis/datos/primera_eleccion_regional.json`), muestra solo el cargo que tiene datos, apaga las regiones sin segunda elección y marca en cada tarjeta si cambió el primer lugar. Ese archivo se genera una vez con `python analisis/resumen_primera_eleccion.py` a partir de `data/snapshots` y sí se versiona, porque los datos crudos no y la primera elección ya no se puede volver a descargar.
- Las dos páginas se enlazan entre sí con `--enlace-texto` y `--enlace-url` (ruta relativa; van juntas): la primera lleva `--enlace-texto "Ver la segunda elección regional" --enlace-url segunda-eleccion.html` y la segunda, `--enlace-texto "Ver la primera elección" --enlace-url index.html`.
- Lima Metropolitana no votó en la segunda elección: la participación de Lima se toma del departamento completo.
- **La primera elección ya no se puede refrescar:** ONPE dejó de servir sus datos por el mismo endpoint (responde 204, sin datos), así que `docs/index.html` se genera con `--nota` indicando el corte del 23/11/2026 19:00 UTC. No ejecutes el poller regional sobre `data/`: ONPE sirve ahí la segunda elección y se mezclarían.

El conteo sale del último snapshot de cada distrito en `data/snapshots/` (se actualiza con el poller). Los datos crudos no se versionan (`.gitignore`), así que para regenerar la página hay que volver a descargarlos.

- **Registros nulos:** a veces ONPE publica un cargo de un distrito con todos los votos como nulos y ningún voto válido. Esos registros se excluyen de los totales de blancos y nulos y de la participación, y se listan en un aviso de la página, generado desde los datos. Las tarjetas de región y provincia indican cuántos distritos se excluyeron.
- **Empates:** si las dos primeras listas tienen los mismos votos, el hallazgo lo dice como empate exacto.
- **Límites:** son resultados parciales y no oficiales. El mapa por distrito existe solo para Lima Metropolitana; el resto llega hasta provincias. Los distritos con registro nulo no tienen tarjeta distrital.
- **Publicar la página:** `docs/index.html`, `docs/segunda-eleccion.html` y `docs/.nojekyll` están pensados para GitHub Pages (rama `main`, carpeta `/docs`), que exige un repositorio público en cuentas gratuitas.

## Pruebas y calidad

Las pruebas no usan red: reproducen respuestas reales de ONPE guardadas en `tests/fixtures`.

```bash
pytest -q tests
ruff check erm2026 analisis tests
ruff format --check erm2026 analisis tests
```

La integración continua (GitHub Actions) ejecuta los tres comandos en cada `push` y `pull request`, además de una
prueba de humo que corre los comandos de «Prueba rápida sin red» sobre la muestra.

## Documentos

- [`docs/fase-4-cargos-consejero-y-distrital.md`](docs/fase-4-cargos-consejero-y-distrital.md): incorporación de los cargos de consejero y distrital.
- [`docs/endpoints-fase4-erm2026.md`](docs/endpoints-fase4-erm2026.md): endpoints de esos cargos.
- [`docs/ubigeos-hallazgos-erm2026.md`](docs/ubigeos-hallazgos-erm2026.md): hallazgos sobre códigos y nombres de distritos.
- [`docs/bitacora-cusco-erm2026.md`](docs/bitacora-cusco-erm2026.md): bitácora de la captura de Cusco.
- [`docs/cierre-mejoras-erm2026.md`](docs/cierre-mejoras-erm2026.md): cierre de mejoras.
- [`docs/segunda-eleccion-regional-erm2026.md`](docs/segunda-eleccion-regional-erm2026.md): descarga y página de la segunda elección regional, con su bitácora de comandos.

## Limitaciones

- Los resultados son parciales y cambian con cada corte; las salidas 01 a 03 llegan hasta el 21 de octubre de 2026 y
  la 04, hasta el 31 de octubre de 2026.
- Hay dos mapas: el de actas enviadas al JEE por distrito, solo para la provincia de Lima, y el nacional del primer
  lugar por región. Este último se construyó uniendo las provincias que publica ONPE por departamento (Lima se
  separa en región y Lima Metropolitana) y simplificando unos 550 m: sirve para figuras nacionales, no para medir
  superficies.
- El cruce de nombres con INEI no está hecho; los códigos de ONPE no coinciden con los de INEI.
- Los regidores no se incluyen porque ONPE no publica su información.

## Licencia

El código se publica con licencia [MIT](LICENSE). Los datos de ONPE son información pública de ONPE y no están cubiertos
por esa licencia.
