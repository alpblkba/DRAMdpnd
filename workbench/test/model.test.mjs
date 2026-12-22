import assert from "node:assert/strict";
import { test } from "node:test";
import { edited, fixture, load } from "./load.mjs";

const { decode } = await load("model/decode");
const { href, parse } = await load("model/routes");
const synthetic = fixture("synthetic");

test("the synthetic document decodes unchanged", () => {
  assert.deepEqual(decode(structuredClone(synthetic)), { ok: true, document: synthetic });
});

for (const item of fixture("structural").cases) {
  test(`structural case: ${item.name}`, () => {
    const result = decode(edited(synthetic, item.edits));
    assert.equal(result.ok, item.valid, JSON.stringify(result.problems?.slice(0, 3)));
    if (!item.valid) assert.ok(result.problems.some((problem) => problem.includes(item.expect)), result.problems.slice(0, 3).join("; "));
  });
}

test("scientific cases pass the decoder, since only the generator judges them", () => {
  for (const item of fixture("scientific").cases) assert.equal(decode(edited(synthetic, item.edits)).ok, true, item.name);
});

test("adversarial documents and their twins decode", () => {
  for (const item of fixture("adversarial").cases) for (const side of ["hostile", "benign"]) assert.equal(decode(edited(synthetic, item[side])).ok, true, item.name);
});

test("a refusal names the version it found", () => {
  assert.equal(decode({ view_model_version: "9.9" }).found, "9.9");
  for (const value of [null, [], "text", 3]) assert.equal(decode(value).ok, false);
});

test("every route of the document parses back to itself", () => {
  const routes = [{ view: "overview" }, { view: "evidence" }, { view: "expectations" }, { view: "comparison", pair: null }, { view: "measure", measure: null }, { view: "episode", episode: null }, ...synthetic.episodes.runs.flatMap((row) => row.episodes.map((item) => ({ view: "episode", episode: item.id }))), ...synthetic.comparisons.map((item) => ({ view: "comparison", pair: item.id })), ...synthetic.measures.map((item) => ({ view: "measure", measure: item.output_key }))];
  for (const route of routes) assert.deepEqual(parse(synthetic, href(synthetic, route)), route);
  for (const hash of ["", "#", "#/", "#/capsule/synthetic-fixture/synthetic-capsule"]) assert.deepEqual(parse(synthetic, hash), { view: "overview" });
});

test("an address that names nothing in the document is not found", () => {
  const base = "#/capsule/synthetic-fixture/synthetic-capsule";
  for (const hash of ["#content", "#/capsule", `${base}/nothing`, `${base}/comparison/none`, `${base}/measure/none`, `${base}/measure/constructor`, `${base}/measure/..`, `${base}/../synthetic-capsule/overview`, `${base}/measure/%3Cimg%20src=x%3E`, `${base}/measure/%E0%A4%A`, `${base}/overview/more`, `${base}/episode/synthetic-run-w:9`, `${base}/episode/synthetic-run-w`, `${base}/episode/synthetic-run-w/0`, `${base}/measure/${"x".repeat(100000)}`, `${base}/measure%2Fsynthetic_alpha.first`, "#/capsule/other/synthetic-capsule/overview"]) {
    assert.deepEqual(parse(synthetic, hash), { view: "not_found" }, hash.slice(0, 90));
  }
});
