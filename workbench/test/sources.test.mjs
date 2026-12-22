import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { root } from "./load.mjs";

const names = readdirSync(path.join(root, "src"), { recursive: true }).filter((name) => /\.(ts|css)$/.test(name));
const sources = names.map((name) => [name, readFileSync(path.join(root, "src", name), "utf8")]);
const bundle = ["renderer.js", "renderer.css"].map((name) => [name, readFileSync(path.join(root, "bundle", name), "utf8")]);
const uncommented = (text) => text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|\s)\/\/.*$/gm, "$1");

const SINKS = /innerHTML|outerHTML|insertAdjacentHTML|setHTMLUnsafe|createContextualFragment|DOMParser|srcdoc|document\.write|\beval\b|\bnew Function\b|\bFunction\(|\bfetch\(|XMLHttpRequest|WebSocket|EventSource|sendBeacon|\bimport\(|localStorage|sessionStorage|document\.cookie|window\.open|\.style\b|cssText|setAttribute\(["']on/;

test("no source or bundle uses a markup, script, network or storage sink", () => {
  for (const [name, text] of [...sources, ...bundle]) assert.doesNotMatch(text, SINKS, name);
});

test("elements are created only by the DOM helper", () => {
  for (const [name, text] of sources) if (name !== path.join("dom", "element.ts")) assert.doesNotMatch(text, /createElement|setAttribute|toggleAttribute|\.(?:href|src)\s*=[^=]/, name);
});

test("no source or bundle names a mechanism", () => {
  for (const [name, text] of [...sources.map(([file, body]) => [file, uncommented(body)]), ...bundle]) assert.doesNotMatch(text, /PRAC|\bABO\b|RFM|Chronus/i, name);
});

const ESCAPES = /\bany\b|(?<!\* )\bas (?!const\b)[A-Za-z{[(]|[\w)\]]!(?=[.;,)\]\[])|toLocale|\bIntl\b|\bclass\s+\w+\s*(?:extends\s+\w+\s*)?\{/;
const code = (text) => uncommented(text).replace(/"(?:[^"\\\n]|\\.)*"/g, '""');

test("no source escapes the type checker or formats by locale", () => {
  for (const sample of ["const a: any = 1;", "x as Item", "x as unknown as Item", "x as { a: 1 }", "item!.name", "list[0]!;", "n.toLocaleString()", "class Item {"]) assert.match(code(sample), ESCAPES, sample);
  for (const [name, text] of sources) {
    if (name.endsWith(".ts")) assert.doesNotMatch(code(text), ESCAPES, name);
    assert.doesNotMatch(text, /@ts-ignore|@ts-expect-error|@ts-nocheck/, name);
  }
});

test("sources are one directory deep and dependencies point one way", () => {
  const allowed = { model: ["model"], dom: ["dom", "model"], charts: ["charts", "model"], screens: ["screens", "charts", "dom", "model"], app: ["app", "screens", "charts", "dom", "model"], styles: ["styles"] };
  for (const [name, text] of sources) {
    const parts = name.split(path.sep);
    assert.ok(parts.length === 2 || name === "main.ts", name);
    for (const [, target] of text.matchAll(/from "([^"]+)"/g)) {
      const [folder] = path.relative(path.join(root, "src"), path.resolve(root, "src", path.dirname(name), target)).split(path.sep);
      if (name === "main.ts") assert.equal(folder, "app");
      else assert.ok(allowed[parts[0]].includes(folder), `${name} imports ${target}`);
    }
  }
});

test("colours are named only in the tokens file", () => {
  for (const [name, text] of sources) if (name.endsWith(".css") && !name.endsWith("tokens.css")) assert.doesNotMatch(text, /#[0-9a-f]{3,8}\b|\brgba?\(|\bhsla?\(/i, name);
});
