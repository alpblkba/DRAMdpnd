import assert from "node:assert/strict";
import { test } from "node:test";
import { load } from "./load.mjs";

const { centres, summary, ticks } = await load("charts/summary");
const point = (value) => ({ value, text: `${value} units` });
const group = (name, setting, statistics) => ({ name, setting, detail: "n", statistics: statistics && { min: point(statistics[0]), median: point(statistics[1]), mean: point(statistics[2]), max: point(statistics[3]) }, absent: "no result" });
const chart = (groups, settingLabel = "setting") => summary({ id: "t", title: "Title", valueLabel: "units", settingLabel, labels: { min: "Shortest", median: "Median", mean: "Mean", max: "Longest" }, groups });
const flat = (mark) => [mark, ...(mark.children ?? []).flatMap(flat)];

test("ticks start at zero, cover the largest value and are round", () => {
  assert.deepEqual(ticks(3246), [0, 1000, 2000, 3000, 4000]);
  assert.deepEqual(ticks(0.3), [0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3]);
  assert.deepEqual(ticks(0), [0, 1]);
  for (const largest of [1, 7, 99, 1000, 12345, 3e9]) assert.ok(ticks(largest).at(-1) >= largest && ticks(largest).length <= 7, String(largest));
});

test("panels follow the setting on a linear scale and never overlap", () => {
  const [a, b, c] = centres([1, 2, 4], 200);
  assert.ok(Math.abs((c - b) / (b - a) - 2) < 1e-9 && b - a >= 200);
  const four = centres([40, 10, 90, 25], 100);
  assert.ok(Math.abs((four[2] - four[0]) / (four[3] - four[1]) - 50 / 15) < 1e-9);
  const plain = centres([1, null, 4], 100);
  assert.equal(plain[1] - plain[0], plain[2] - plain[1]);
  assert.equal(new Set(centres([3, 3, 4], 100)).size, 3);
});

test("marks sit at their values and no line joins two panels", () => {
  const marks = flat(chart([group("a", 1, [100, 200, 250, 400]), group("b", 2, [100, 100, 150, 800])]));
  const circles = marks.filter((mark) => mark.tag === "circle" && mark.attributes.cy > 40);
  assert.equal(circles.length, 2);
  const [low, high] = [circles[1].attributes.cy, circles[0].attributes.cy];
  assert.ok(Math.abs((372 - high) / (372 - low) - 2) < 1e-6);
  for (const mark of marks.filter((item) => item.attributes.class === "range")) assert.equal(mark.attributes.x1, mark.attributes.x2);
});

test("a run without a value shows its status and no mark", () => {
  const marks = flat(chart([group("a", 1, null)]));
  assert.ok(marks.some((mark) => mark.text === "no result"));
  assert.equal(marks.filter((mark) => mark.attributes.class === "range").length, 0);
  assert.ok(!marks.some((mark) => Object.values(mark.attributes).some((value) => Number.isNaN(value) || value === Infinity)));
});

test("equal statistics keep their own names", () => {
  const title = chart([group("a", 1, [5, 5, 6, 9])]).children[0].text;
  assert.match(title, /Longest 9 units, Mean 6 units, Median 5 units, Shortest 5 units/);
});
