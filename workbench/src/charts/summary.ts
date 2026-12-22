// Draws stored summary values, one panel per configuration on a shared value axis. It computes positions only.
import type { Mark } from "../model/mark.ts";

export interface Point { value: number; text: string }
export interface Statistics { min: Point; median: Point; mean: Point; max: Point }
export interface Group { name: string; setting: number | null; detail: string; statistics: Statistics | null; absent: string }
export interface Summary { id: string; title: string; valueLabel: string; settingLabel: string | null; labels: Readonly<Record<keyof Statistics, string>>; groups: readonly Group[] }

const TOP = 72;
const PLOT = 300;
const LEFT = 72;
const PANEL = 144;
const TARGET = 960;
const LETTER = 7.2;

/** Round values from zero that cover the largest one, at most seven of them. */
export function ticks(largest: number): number[] {
  if (!(largest > 0)) return [0, 1];
  const power = 10 ** Math.floor(Math.log10(largest / 5));
  const step = [1, 2, 5, 10].map((factor) => factor * power).find((candidate) => largest / candidate <= 6) ?? 10 * power;
  return Array.from({ length: Math.ceil(largest / step) + 1 }, (_, index) => Number((index * step).toPrecision(12)));
}

/** Horizontal centres of the panels. They follow the setting on a linear scale when every group has one, and no two panels overlap. */
export function centres(settings: readonly (number | null)[], panel: number): number[] {
  const known = settings.filter((value): value is number => value !== null);
  const sorted = [...new Set(known)].sort((a, b) => a - b);
  if (known.length !== settings.length || sorted.length !== settings.length || sorted.length < 2) return settings.map((_, index) => LEFT + panel * (index + 0.5));
  const gaps = sorted.slice(1).map((value, index) => value - (sorted[index] ?? value));
  const scale = Math.max((panel + 8) / Math.min(...gaps), (TARGET - LEFT - panel) / ((sorted.at(-1) ?? 0) - (sorted[0] ?? 0)));
  return known.map((value) => LEFT + panel / 2 + (value - Math.min(...known)) * scale);
}

function symbol(name: keyof Statistics, x: number, y: number): Mark {
  switch (name) {
    case "min": return { tag: "path", attributes: { class: "mark-line", d: `M${x - 12} ${y}H${x + 12}M${x - 12} ${y}v-5M${x + 12} ${y}v-5` } };
    case "max": return { tag: "path", attributes: { class: "mark-line", d: `M${x - 12} ${y}H${x + 12}M${x - 12} ${y}v5M${x + 12} ${y}v5` } };
    case "median": return { tag: "circle", attributes: { class: "mark-solid", cx: x, cy: y, r: 5 } };
    case "mean": return { tag: "path", attributes: { class: "mark-open", d: `M${x} ${y - 6}l6 6l-6 6l-6 -6Z` } };
  }
}

const text = (x: number, y: number, content: string, style: string, anchor = "middle"): Mark => ({ tag: "text", attributes: { x, y, class: style, "text-anchor": anchor }, text: content });

export function summary(chart: Summary): Mark {
  const names: readonly (keyof Statistics)[] = ["max", "mean", "median", "min"];
  const panel = Math.min(320, Math.max(PANEL, ...chart.groups.map((group) => Math.max(group.name.length, group.detail.length) * LETTER + 16)));
  const positions = centres(chart.groups.map((group) => group.setting), panel);
  const scale = ticks(Math.max(0, ...chart.groups.map((group) => group.statistics?.max.value ?? 0)));
  const largest = scale.at(-1) ?? 1;
  const bottom = TOP + PLOT;
  const right = Math.max(...positions) + panel / 2;
  const width = Math.max(right + 16, 560);
  const y = (value: number): number => Number((bottom - (value / largest) * PLOT).toFixed(2));
  const onScale = chart.settingLabel !== null && chart.groups.every((group) => group.setting !== null);

  const groups = chart.groups.map((group, index): Mark => {
    const x = Number((positions[index] ?? LEFT).toFixed(2));
    const { statistics } = group;
    const children: Mark[] = [
      { tag: "rect", attributes: { class: "panel", x: x - panel / 2 + 4, y: TOP, width: panel - 8, height: PLOT } },
      ...scale.map((value): Mark => ({ tag: "line", attributes: { class: value === 0 ? "axis" : "grid", x1: x - panel / 2 + 4, x2: x + panel / 2 - 4, y1: y(value), y2: y(value) } })),
      ...(onScale ? [{ tag: "line", attributes: { class: "axis", x1: x, x2: x, y1: bottom, y2: bottom + 6 } } satisfies Mark, text(x, bottom + 22, String(group.setting), "tick")] : []),
      text(x, bottom + 42, group.name, "name"),
      text(x, bottom + 60, group.detail, "tick"),
    ];
    if (statistics === null) return { tag: "g", attributes: {}, children: [...children, text(x, TOP + PLOT / 2, group.absent, "name")] };
    const close = Math.abs(y(statistics.median.value) - y(statistics.max.value)) < 16;
    return { tag: "g", attributes: {}, children: [
      { tag: "title", attributes: {}, text: `${group.name}: ${names.map((name) => `${chart.labels[name]} ${statistics[name].text}`).join(", ")}` },
      ...children,
      { tag: "line", attributes: { class: "range", x1: x, x2: x, y1: y(statistics.max.value), y2: y(statistics.min.value) } },
      ...names.map((name) => symbol(name, x, y(statistics[name].value))),
      text(x, y(statistics.max.value) - 8, statistics.max.text, "tick"),
      ...(close ? [] : [text(x + 18, y(statistics.median.value) + 4, statistics.median.text, "tick", "start")]),
    ] };
  });

  let offset = LEFT;
  const legend = names.flatMap((name): Mark[] => {
    const x = offset + 12;
    offset += chart.labels[name].length * LETTER + 56;
    return [symbol(name, x, 26), text(x + 20, 30, chart.labels[name], "tick", "start")];
  });
  return { tag: "svg", attributes: { class: "chart", role: "img", "aria-labelledby": chart.id, viewBox: `0 0 ${width} ${bottom + 92}`, width, height: bottom + 92 }, children: [
    { tag: "title", attributes: { id: chart.id }, text: `${chart.title}. ${chart.groups.map((group) => `${group.name}: ${group.statistics === null ? group.absent : names.map((name) => `${chart.labels[name]} ${group.statistics?.[name].text ?? ""}`).join(", ")}`).join(". ")}` },
    ...legend,
    text(4, TOP - 14, chart.valueLabel, "tick", "start"),
    ...scale.map((value) => text(LEFT - 10, y(value) + 4, String(value), "tick", "end")),
    ...(onScale ? [{ tag: "line", attributes: { class: "axis", x1: LEFT + 4, x2: right - 4, y1: bottom, y2: bottom } } satisfies Mark, text((LEFT + right) / 2, bottom + 82, chart.settingLabel ?? "", "tick")] : []),
    ...groups,
  ] };
}
