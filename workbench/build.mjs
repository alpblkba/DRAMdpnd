// Builds the renderer bundle and its provenance record. Usage: node build.mjs [OUTPUT_DIRECTORY]; the default is bundle/.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import * as esbuild from "esbuild";

const root = path.dirname(fileURLToPath(import.meta.url));
const output = path.resolve(process.argv[2] ?? path.join(root, "bundle"));
const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");
const installed = (name) => JSON.parse(readFileSync(path.join(root, "node_modules", name, "package.json"), "utf8")).version;

const shared = { absWorkingDir: root, bundle: true, minify: true, write: false, legalComments: "none", target: "es2022", charset: "ascii", logLevel: "warning" };
const script = await esbuild.build({ ...shared, entryPoints: ["src/main.ts"], format: "iife" });
const styles = await esbuild.build({ ...shared, entryPoints: ["src/styles/main.css"] });
const files = { "renderer.js": script.outputFiles[0].contents, "renderer.css": styles.outputFiles[0].contents };

const inputs = ["build.mjs", "tsconfig.json", "package.json", "package-lock.json", ".nvmrc", ...readdirSync(path.join(root, "src"), { recursive: true }).map((name) => `src/${name.split(path.sep).join("/")}`).filter((name) => /\.(ts|css)$/.test(name))].sort();
const provenance = {
  command: "npm ci --ignore-scripts && npm run build",
  tools: { node: process.versions.node, npm: execFileSync("npm", ["--version"], { cwd: root, encoding: "utf8" }).trim(), typescript: installed("typescript"), esbuild: installed("esbuild") },
  inputs: Object.fromEntries(inputs.map((name) => [name, sha256(readFileSync(path.join(root, name)))])),
  outputs: Object.fromEntries(Object.entries(files).map(([name, bytes]) => [name, sha256(bytes)])),
};

mkdirSync(output, { recursive: true });
for (const [name, bytes] of Object.entries(files)) writeFileSync(path.join(output, name), bytes);
writeFileSync(path.join(output, "provenance.json"), `${JSON.stringify(provenance, null, 2)}\n`);
for (const [name, bytes] of Object.entries(files)) console.log(`${name} ${bytes.length} bytes ${sha256(bytes)}`);
