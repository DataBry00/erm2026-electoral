# Dashboard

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
