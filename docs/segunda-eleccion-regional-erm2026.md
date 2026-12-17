# Segunda elección regional (6-dic-2026)

Documento de la fase que añade la segunda elección regional al proyecto. Convención: **CONFIRMADO** (visto en una corrida real), **HIPÓTESIS** (explicación probable sin comprobar) y **PENDIENTE**. El corte de cada versión de la página se lee en la propia página ("Datos al ..." y la fecha de la participación). Las cifras de resultados no se copian aquí porque cambian mientras el JEE resuelve actas.

## Qué cubre

- CONFIRMADO: solo se eligió gobernador regional (cargo `regional`) en 15 regiones: Amazonas, Áncash, Arequipa, Cajamarca, Junín, La Libertad, Lambayeque, Lima (provincias, sin Lima Metropolitana), Loreto, Moquegua, Pasco, Piura, Puno, Tacna y Tumbes. Son 1 180 distritos y 42 929 actas.
- CONFIRMADO: no hay alcaldes ni consejeros en esta elección, por eso la página no tiene tarjetas provinciales ni distritales.
- Los porcentajes de actas de esta página y de la primera elección no son comparables: son elecciones distintas con universos distintos.

## Qué pasó con la primera elección

- CONFIRMADO: desde el 1-dic ONPE mostró una página "Próximamente" de la segunda elección y el poller dejó de funcionar. Se hizo una copia local de los datos de la primera elección (11 973 snapshots) para no mezclarlos con los nuevos.
- CONFIRMADO: el 9-dic una prueba del poller en una carpeta temporal (alcalde provincial, los 13 distritos de Tumbes) respondió "sin datos (204)" en todos. Con el cliente actual la primera elección ya no se puede refrescar, y su página queda con el último corte descargado (23/11/2026 19:00 UTC). Por eso `docs/index.html` se genera con `--nota`.
- CONFIRMADO: el cargo regional usa `idEleccion: 1` en `erm2026/cliente_onpe.py` y ONPE sirve ahora ahí la segunda elección. **No ejecutes el poller regional sobre `data/`**: se mezclarían las dos elecciones.
- PENDIENTE (HIPÓTESIS): ONPE podría conservar los resultados finales de la primera elección en otra ruta del portal. No se comprobó; habría que mirar las peticiones del portal con las herramientas de red del navegador.

## Descarga

Los datos van aparte, en `data_ser2026/`, que está en `.gitignore`.

    python -m erm2026.poller --data-dir data_ser2026 --departamento amazonas ancash arequipa cajamarca junin "la libertad" lambayeque lima loreto moquegua pasco piura puno tacna tumbes --cargos regional --una-vez

- CONFIRMADO: los nombres con espacio van entre comillas. Con `lalibertad` el poller falla y su mensaje lista los nombres válidos.
- CONFIRMADO: una corrida completa tarda de 15 a 25 minutos. Una vez tardó 82 por un corte de red; los reintentos del poller funcionaron y no quedaron datos dañados.
- CONFIRMADO: repetir una región no duplica snapshots. El poller solo guarda cuando cambia el contenido; si no cambió, lo cuenta como `iguales`. Un refresco sin novedades da `guardados: 0`.
- Se descargó por tandas de tres regiones y se validó entre una y otra con un resumen por región (votos, actas y errores de suma). Ese resumen es un script local que no forma parte del repositorio.

## Mapas

El generador busca los mapas en `<data-dir>/geo`. Para no copiarlos se usa un enlace:

    ln -sfn "$(pwd)/data/geo" data_ser2026/geo

- CONFIRMADO: sin `-n`, si el enlace ya existía `ln -s` crea otro dentro de `data/geo` (`data/geo/geo`, que se apunta a sí mismo) y ensucia el repositorio. Si pasa, se borra con `rm data/geo/geo`, **sin barra final**, para no vaciar la carpeta a la que apunta.

## Participación

    python -m erm2026.participacion --data-dir data_ser2026 --solo-departamentos --departamentos-esperados 15

- CONFIRMADO: con `--solo-departamentos` el módulo pedía siempre la provincia de Lima (140100) y abortaba sin guardar nada, porque Lima Metropolitana no votó y ONPE no devuelve esa provincia.
- CONFIRMADO: ahora esa provincia es opcional en ese modo. Si falta, se deja un aviso y Lima (región) se toma tal como la publica ONPE. Una prueba nueva lo fija (`tests/test_participacion_lima.py`).
- CONFIRMADO: `--departamentos-esperados` evita el aviso de "se esperaban 25 departamentos" cuando son 15.
- HIPÓTESIS: ONPE actualiza la participación con otro ritmo que los resultados. Dos capturas con 27 minutos de diferencia dieron exactamente las mismas cifras, aunque entre ambas cambiaron los resultados de 8 distritos.

## Página

    python analisis/dashboard.py --data-dir data_ser2026 --salida docs --nombre segunda-eleccion.html --historial analisis/datos/primera_eleccion_regional.json --eyebrow "Especial electoral · Segunda Elección Regional 2026" --titulo "Mapa nacional y resultados del conteo de la segunda elección regional" --nota "Solo hubo segunda elección para gobernador regional en 15 regiones; el resto del mapa aparece sin datos." --enlace-texto "Ver la primera elección" --enlace-url index.html

- `--eyebrow`, `--titulo` y `--nota` cambian los textos de la cabecera (se escapan como texto, no como HTML). Sin ellos la página sale con los de la primera elección.
- `--historial` activa el modo de segunda elección (marca `modo: "segunda"` en los datos): agrega a cada región el resumen de la primera elección, deja solo las pestañas de los cargos con datos, apaga las regiones sin segunda elección y oculta lo del umbral del 30 %. Cada tarjeta lleva la etiqueta "Segunda elección" y debajo, atenuado, el bloque "Primera elección" con su corte y una nota de si el primer lugar se mantiene o cambió.
- CONFIRMADO: aplicado a la primera elección, el umbral del 30 % señala exactamente las 15 regiones que tienen datos en `data_ser2026`.
- `analisis/datos/primera_eleccion_regional.json` se genera una sola vez con `python analisis/resumen_primera_eleccion.py` y se versiona: los datos crudos no se versionan y la primera elección ya no se puede volver a descargar. El script se niega a escribir si encuentra cortes posteriores al 1-dic-2026 (datos de la segunda elección mezclados).
- Las dos páginas se enlazan entre sí con `--enlace-texto` y `--enlace-url` (ruta relativa; van juntas). La primera lleva `--enlace-texto "Ver la segunda elección regional" --enlace-url segunda-eleccion.html`. El texto se escapa y se rechazan las direcciones que empiezan por `javascript:`, `data:` o `vbscript:`.
- CONFIRMADO: al principio ONPE publicó cinco distritos con todos los votos en cero, mientras llegaban sus actas. Al 12-dic-2026 ya no queda ninguno.

## Pendiente

- PENDIENTE: repetir la descarga cuando ONPE resuelva las actas del JEE (al 15-dic-2026, solo Loreto sigue con actas en el JEE y es la más ajustada; las otras 14 regiones ya cerraron al 100 % de actas), con el mismo comando del poller y luego la participación y la página.
- PENDIENTE: llevar al repositorio el resumen por región que hoy es un script local.
