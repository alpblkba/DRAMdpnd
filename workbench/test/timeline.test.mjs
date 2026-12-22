import assert from "node:assert/strict";
import { test } from "node:test";
import { load } from "./load.mjs";

const { cycleTicks, stack, timeline } = await load("charts/timeline");
const event = (id, lane, cycle, relation = "observed", provisional = false) => ({ id, lane, cycle, relation, provisional, text: `${id} text` });
const chart = (extra = {}) => timeline({ id: "t", title: "Title", valueLabel: "units", start: 1000, end: 2000, labels: { observed: "seen", derived: "computed", associated: "overlaps", provisional: "provisional" }, lanes: [{ id: "a", name: "Lane a" }, { id: "b", name: "Lane b" }], events: [event("e1", "a", 1000), event("e2", "b", 1500), event("e3", "b", 1501, "derived"), event("e4", "a", 2000, "observed", true)], bands: [], ...extra });
const flat = (mark) => [mark, ...(mark.children ?? []).flatMap(flat)];
const glyph = (drawing, id) => flat(drawing).find((mark) => mark.attributes.id === `glyph-${id}`);
const place = (drawing, id) => { const label = glyph(drawing, id).children.find((mark) => mark.attributes.class === "number"); return [label.attributes.x, label.attributes.y]; };

test("spans that touch go to different rows and later ones reuse free rows", () => {
  assert.deepEqual(stack([[0, 10], [5, 15], [11, 20], [16, 30]]), [0, 1, 0, 1]);
  assert.deepEqual(stack([[0, 10], [0, 10], [0, 10]]), [0, 1, 2]);
  assert.deepEqual(stack([]), []);
});

test("ticks are round cycles inside the episode", () => {
  assert.deepEqual(cycleTicks(243333, 244183), [243400, 243600, 243800, 244000]);
  for (const [start, end] of [[0, 1], [5, 5], [999, 1001], [740370, 743899]]) for (const tick of cycleTicks(start, end)) assert.ok(tick >= start && tick <= end && Number.isInteger(tick));
});

test("glyphs sit at their cycles, in their lanes, and never cover each other", () => {
  const drawing = chart();
  const [first, second, third, last] = ["e1", "e2", "e3", "e4"].map((id) => place(drawing, id));
  assert.equal((first[0] + last[0]) / 2, second[0]);
  assert.ok(third[0] - second[0] < 2 && Math.abs(third[1] - second[1]) >= 24);
  assert.ok(first[1] < second[1]);
});

test("the shape follows the relation and a provisional mapping has its own outline", () => {
  const drawing = chart();
  const shape = (id) => glyph(drawing, id).children.find((mark) => String(mark.attributes.class).startsWith("shape"));
  assert.deepEqual(["e1", "e3", "e4"].map((id) => [shape(id).tag, shape(id).attributes.class]), [["circle", "shape"], ["path", "shape"], ["circle", "shape shape-provisional"]]);
});

test("a band is clipped to the episode, keeps its label inside and has no arrow", () => {
  const drawing = chart({ bands: [{ lane: "a", start: 500, end: 1500, label: "overlaps: one" }, { lane: "a", start: 1990, end: 2500, label: "overlaps: a longer label" }] });
  const marks = flat(drawing);
  const bands = marks.filter((mark) => mark.tag === "rect" && mark.attributes.y > 40);
  const [left, right] = [place(drawing, "e1")[0], place(drawing, "e4")[0]];
  assert.equal(bands.length, 2);
  for (const band of bands) assert.ok(band.attributes.x >= left && band.attributes.x + band.attributes.width <= right + 1);
  for (const label of marks.filter((mark) => mark.attributes.class === "band-label")) assert.ok(label.attributes.x >= left && label.attributes.x + label.text.length * 7 <= right + 1);
  assert.equal(marks.some((mark) => ["marker", "polygon"].includes(mark.tag) || "marker-end" in mark.attributes), false);
});

test("the name of the drawing lists every boundary and band", () => {
  const title = chart({ bands: [{ lane: "a", start: 1200, end: 1500, label: "overlaps: one" }] }).children[0].text;
  for (const part of ["1: e1 text", "4: e4 text", "overlaps: one"]) assert.ok(title.includes(part), part);
});
