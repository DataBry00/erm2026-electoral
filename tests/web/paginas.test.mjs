// Prueba de humo de las páginas publicadas en docs/: node --test tests/web/paginas.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM, VirtualConsole } from "jsdom";

const PAGINAS = [
  { archivo: "index.html", enlace: "segunda-eleccion.html" },
  { archivo: "segunda-eleccion.html", enlace: "index.html" },
];

function cargar(archivo) {
  const errores = [];
  const consola = new VirtualConsole();
  consola.on("jsdomError", (e) => errores.push(e.message));
  consola.on("error", (...args) => errores.push(args.join(" ")));
  const html = readFileSync(new URL(`../../docs/${archivo}`, import.meta.url), "utf-8");
  const dom = new JSDOM(html, {
    runScripts: "dangerously",
    url: "https://ejemplo.test/",
    virtualConsole: consola,
    // jsdom no implementa el desplazamiento de pantalla
    beforeParse(window) { window.Element.prototype.scrollIntoView = () => {}; },
  });
  return { window: dom.window, doc: dom.window.document, errores };
}

for (const { archivo, enlace } of PAGINAS) {
  test(archivo, async (t) => {
    const { window, doc, errores } = cargar(archivo);
    t.after(() => window.close());
    const tarjetas = () => doc.querySelectorAll("#tarjetas > *").length;

    await t.test("carga sin errores", () => assert.deepEqual(errores, []));
    await t.test("dibuja las tarjetas", () => assert.ok(tarjetas() > 0));
    await t.test("dibuja el mapa", () => assert.ok(doc.querySelectorAll("#escenario svg path").length > 0));
    await t.test("enlaza con la otra elección", () => assert.ok(doc.querySelector(`a[href="${enlace}"]`)));
    await t.test("el botón Mostrar más añade tarjetas", () => {
      const antes = tarjetas();
      const boton = [...doc.querySelectorAll("#paginacion button")].find((b) => b.textContent.startsWith("Mostrar"));
      assert.ok(boton, "no hay botón Mostrar");
      boton.click();
      assert.ok(tarjetas() > antes);
      assert.deepEqual(errores, []);
    });
  });
}
