// Draws one episode on a cycle axis: a lane per resource, a numbered glyph per boundary and a band per overlapping interval. It computes positions only.
import type { Mark } from "../model/mark.ts";
import { assertNever } from "../model/types.ts";
import type { Relation } from "../model/types.ts";
import { ticks } from "./summary.ts";

export interface Event { id: string; lane: string; cycle: number; relation: Relation; provisional: boolean; text: string }
export interface Band { lane: string; start: number; end: number; label: string }
export interface Timeline { id: string; title: string; valueLabel: string; start: number; end: number; labels: Readonly<Record<Relation | "provisional", string>>; lanes: readonly { id: string; name: string }[]; events: readonly Event[]; bands: readonly Band[] }

const LEFT = 116;
const PLOT = 960;
const WIDTH = LEFT + PLOT + 32;
const TOP = 60;
const RADIUS = 11;
const ROW = 28;
const LETTER = 7;

/** The first row for each span in which it touches no earlier span, so that marks at almost the same cycle stay apart. */
export function stack(spans: readonly (readonly [number, number])[]): number[] {
  const rows: (readonly [number, number])[][] = [];
  return spans.map(([from, to]) => {
    const free = rows.findIndex((row) => row.every(([start, end]) => to < start || from > end));
    const at = free === -1 ? rows.length : free;
    (rows[at] ??= []).push([from, to]);
    return at;
  });
}

/** Round cycles inside the episode. */
export function cycleTicks(start: number, end: number): number[] {
  const step = Math.max(1, ticks(end - start)[1] ?? 1);
  const first = Math.ceil(start / step);
  return Array.from({ length: Math.floor(end / step) - first + 1 }, (_, index) => (first + index) * step);
}

const text = (x: number, y: number, content: string, style: string, anchor = "middle"): Mark => ({ tag: "text", attributes: { x, y, class: style, "text-anchor": anchor }, text: content });
const line = (style: string, x1: number, y1: number, x2: number, y2: number): Mark => ({ tag: "line", attributes: { class: style, x1, y1, x2, y2 } });

function shape(relation: Relation, provisional: boolean, x: number, y: number): Mark {
  const style = provisional ? "shape shape-provisional" : "shape";
  switch (relation) {
    case "observed": return { tag: "circle", attributes: { class: style, cx: x, cy: y, r: RADIUS } };
    case "derived": return { tag: "path", attributes: { class: style, d: `M${x} ${y - RADIUS - 2}l${RADIUS + 2} ${RADIUS + 2}l${-RADIUS - 2} ${RADIUS + 2}l${-RADIUS - 2} ${-RADIUS - 2}Z` } };
    case "associated": return { tag: "rect", attributes: { class: "band", x: x - RADIUS, y: y - RADIUS + 2, width: 2 * RADIUS, height: 2 * RADIUS - 4 } };
    default: return assertNever(relation);
  }
}

export function timeline(chart: Timeline): Mark {
  const x = (cycle: number): number => Number((LEFT + ((Math.min(Math.max(cycle, chart.start), chart.end) - chart.start) / Math.max(1, chart.end - chart.start)) * PLOT).toFixed(2));
  const under: Mark[] = [];
  const glyphs: Mark[] = [];
  let bottom = TOP;
  const placed = chart.lanes.map((lane) => {
    const bands = chart.bands.filter((band) => band.lane === lane.id).map((band) => {
      const from = x(band.start);
      const length = band.label.length * LETTER;
      return { band, from, to: x(band.end), label: Math.max(LEFT, Math.min(from + 4, LEFT + PLOT - length)), length };
    });
    const events = chart.events.flatMap((event, index) => (event.lane === lane.id ? [{ event, number: String(index + 1), at: x(event.cycle) }] : []));
    const labelRows = stack(bands.map((item) => [item.label, item.label + item.length]));
    const eventRows = stack(events.map((item) => [item.at - RADIUS - 3, item.at + RADIUS + 3]));
    const top = bottom;
    const labelled = top + 6 + 18 * (Math.max(-1, ...labelRows) + 1);
    bottom = labelled + ROW * Math.max(1, Math.max(-1, ...eventRows) + 1) + 6;
    return { lane, bands, events, labelRows, eventRows, top, labelled, bottom };
  });
  for (const { lane, bands, events, labelRows, eventRows, top, labelled, bottom: end } of placed) {
    under.push(...bands.map(({ from, to }): Mark => ({ tag: "rect", attributes: { class: "band", x: from, y: top + 1, width: Math.max(1, Number((to - from).toFixed(2))), height: end - top - 2 } })));
    under.push(...events.map(({ at }) => line("stem", at, top, at, end)), line("axis", LEFT, end, LEFT + PLOT, end), text(8, top + 24, lane.name, "name", "start"));
    under.push(...bands.map(({ band, label }, index) => text(label, top + 19 + 18 * (labelRows[index] ?? 0), band.label, "band-label", "start")));
    glyphs.push(...events.map(({ event, number, at }, index): Mark => {
      const y = labelled + ROW * ((eventRows[index] ?? 0) + 0.5);
      return { tag: "g", attributes: { class: "glyph", id: `glyph-${event.id}` }, children: [{ tag: "title", attributes: {}, text: event.text }, shape(event.relation, event.provisional, at, y), text(at, y + 4, number, "number")] };
    }));
  }
  // The line that marks a selected boundary across the lanes lies under every glyph, so that it hides no number.
  const guides = placed.flatMap(({ events }) => events.map(({ event, at }): Mark => ({ tag: "line", attributes: { class: "guide", id: `guide-${event.id}`, x1: at, x2: at, y1: TOP, y2: bottom } })));
  let offset = LEFT;
  const kinds: (readonly [Relation, boolean, string])[] = [["observed", false, chart.labels.observed], ["observed", true, chart.labels.provisional], ["derived", false, chart.labels.derived], ["associated", false, chart.labels.associated]];
  const legend = kinds.flatMap(([relation, provisional, label]): Mark[] => {
    const at = offset + RADIUS;
    offset += label.length * LETTER + 56;
    return [shape(relation, provisional, at, 20), text(at + 20, 24, label, "tick", "start")];
  });
  const scale = cycleTicks(chart.start, chart.end);
  return { tag: "svg", attributes: { class: "chart", role: "img", "aria-labelledby": chart.id, viewBox: `0 0 ${WIDTH} ${bottom + 52}`, width: WIDTH, height: bottom + 52 }, children: [
    { tag: "title", attributes: { id: chart.id }, text: `${chart.title}. ${[...chart.events.map((event, index) => `${index + 1}: ${event.text}`), ...chart.bands.map((band) => band.label)].join(". ")}` },
    ...legend,
    line("axis", LEFT, TOP, LEFT + PLOT, TOP),
    ...scale.flatMap((cycle) => [line("axis", x(cycle), bottom, x(cycle), bottom + 6), text(x(cycle), bottom + 22, String(cycle), "tick")]),
    text(LEFT + PLOT / 2, bottom + 42, chart.valueLabel, "tick"),
    ...under,
    ...guides,
    ...glyphs,
  ] };
}
