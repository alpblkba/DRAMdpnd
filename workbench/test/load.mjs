// Builds the pure modules as ESM into a temporary directory with the bundler that makes the release bundle, and loads them.
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as esbuild from "esbuild";

export const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const fixture = (name) => JSON.parse(readFileSync(path.join(root, "../tests/fixtures/view-model", `${name}.json`), "utf8"));

export async function load(module) {
  const folder = mkdtempSync(path.join(tmpdir(), "workbench-test-"));
  try {
    const outfile = path.join(folder, "module.mjs");
    await esbuild.build({ absWorkingDir: root, entryPoints: [`src/${module}.ts`], bundle: true, format: "esm", target: "es2022", outfile, logLevel: "warning" });
    return await import(pathToFileURL(outfile).href);
  } finally {
    rmSync(folder, { recursive: true });
  }
}

/** The document with a list of edits applied, as tests/test_view_model.py applies them. */
export function edited(document, edits) {
  const copy = structuredClone(document);
  for (const { path: parts, set, remove } of edits) {
    const target = parts.slice(0, -1).reduce((value, part) => value[part], copy);
    const last = parts.at(-1);
    if (!remove) target[last] = structuredClone(set);
    else if (Array.isArray(target)) target.splice(last, 1);
    else delete target[last];
  }
  return copy;
}
