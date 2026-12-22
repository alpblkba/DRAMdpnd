import { summary } from "../charts/summary.ts";
import type { Group, Statistics } from "../charts/summary.ts";
import { draw, element } from "../dom/element.ts";
import { allQuantities } from "../model/decode.ts";
import type { Chart, Measure, MeasureRun, Quantity, ViewModel } from "../model/types.ts";
import { blocking, claimBlock, disclosure, facts, measureLink, pairLink, section, table, terms, uncovered } from "./blocks.ts";
import { claimTag, code, configuration, draftMark, reasonText, small, statusTag, value, word } from "./words.ts";

function pairName(document: ViewModel, id: string): string {
  const item = document.comparisons.find((entry) => entry.id === id);
  return item === undefined ? id : `${item.configuration_a} and ${item.configuration_b}`;
}

function values(document: ViewModel, measure: Measure, caption: string): HTMLElement {
  const columns = measure.per_run[0]?.quantities.map((item) => item.label.plain) ?? [];
  return table(caption, ["Configuration", ...columns], measure.per_run.map((row) => [row.configuration, ...row.quantities.map((item) => value(document, item))]));
}

function figure(document: ViewModel, chart: Chart, measure: Measure): HTMLElement {
  const quantities = new Map(allQuantities(document).map((item) => [item.id, item]));
  const labels: Partial<Record<keyof Statistics, string>> = {};
  const groups = chart.series.map((series): Group => {
    const found: Partial<Record<string, Quantity>> = {};
    for (const item of series.statistics) found[item.statistic] = quantities.get(item.quantity);
    const { min, median, mean, max, count } = found;
    for (const [name, item] of [["min", min], ["median", median], ["mean", mean], ["max", max]] as const) if (item !== undefined) labels[name] = item.label.plain;
    const point = (item: Quantity | undefined): { value: number; text: string } | null => (item === undefined || item.value === null || item.display.primary === null ? null : { value: item.value, text: item.display.primary });
    const [low, middle, average, high] = [point(min), point(median), point(mean), point(max)];
    return {
      name: series.configuration,
      setting: series.setting === null ? null : quantities.get(series.setting)?.value ?? null,
      detail: count === undefined || count.display.primary === null ? "" : `${count.label.plain}: ${count.display.primary}`,
      statistics: low === null || middle === null || average === null || high === null ? null : { min: low, median: middle, mean: average, max: high },
      absent: min === undefined ? "No value" : word(document, "status", min.status).plain,
    };
  });
  const drawing = summary({ id: "chart-title", title: chart.title, valueLabel: word(document, "unit", chart.unit).plain, settingLabel: chart.setting_label, labels: { min: labels.min ?? "", median: labels.median ?? "", mean: labels.mean ?? "", max: labels.max ?? "" }, groups });
  return element("figure", { class: `frame frame-${chart.claim_level ?? "none"}` },
    element("div", { class: "scroll", role: "region", tabindex: "0", "aria-label": chart.title }, draw(drawing)),
    element("figcaption", {},
      element("p", {}, element("strong", {}, chart.title), ". ", chart.claim_level === null ? "No comparison contract covers these runs." : claimTag(document, chart.claim_level)),
      ...measure.validity.map((claim) => {
        const blocked = blocking(document, claim);
        return blocked === null ? null : element("div", { class: "sides" }, element("span", {}, `${pairName(document, claim.comparison)}: `), blocked);
      }),
      ...chart.caption.map((text) => element("p", { class: "small" }, text)),
      disclosure("View as table", values(document, measure, chart.title))));
}

function scope(document: ViewModel, measure: Measure): HTMLElement {
  const population = word(document, "population", measure.population);
  const excluded = (row: MeasureRun): HTMLElement => {
    const items = row.quantities[0]?.scope.excluded ?? [];
    return items.length === 0 ? element("span", {}, "none recorded") : element("ul", { class: "plain" }, ...items.map((item) => element("li", {}, `${word(document, "exclusion", item.exclusion).plain}: ${item.count}`)));
  };
  return disclosure("Population and exclusions",
    facts([["Population", element("span", {}, population.plain, small(population.explanation))], ["Window", element("span", {}, word(document, "window", measure.window).plain, small(measure.window))]]),
    table("Left out of the population", ["Configuration", "Left out"], measure.per_run.map((row) => [row.configuration, excluded(row)])));
}

function definition(document: ViewModel, measure: Measure): HTMLElement {
  const { boundaries, definition: data } = measure;
  const boundary = (side: "start" | "end"): [string, HTMLElement][] => {
    if (boundaries === null) return [];
    const item = boundaries[side];
    const entry = word(document, "boundary", item.boundary);
    return [[side === "start" ? "Starts at" : "Ends at", element("span", {}, entry.plain, small(`${item.name}, ${word(document, "relation", item.relation).plain.toLowerCase()}${item.provisional ? ", provisional mapping" : ""}`), small(item.text))]];
  };
  return disclosure("Definition",
    facts([...boundary("start"), ...boundary("end"), ["Definition", `${data.name}, version ${data.version}`], ["Definition instance, SHA-256", code(data.instance_sha256)]]),
    data.note === null ? null : element("p", { class: "notice" }, data.note),
    data.text === null ? null : facts(data.text.map((row): [string, string] => [row.name, row.text])));
}

function parameters(document: ViewModel, measure: Measure): HTMLElement | null {
  if (measure.parameters.length === 0) return null;
  return disclosure("Parameters", table("Parameters of this definition", ["Parameter", "Value", "What a change needs"], measure.parameters.map((row) => {
    const entry = word(document, "parameter", row.name);
    return [element("span", {}, entry.plain, small(row.name)), row.value === null ? "not supplied" : code(String(row.value)), row.parameter_class === null ? "part of the definition" : word(document, "parameter_class", row.parameter_class).plain];
  })));
}

function records(document: ViewModel, measure: Measure): HTMLElement | null {
  const rows = measure.per_run.flatMap((row) => (row.records === null ? [] : [{ configuration: row.configuration, records: row.records }]));
  if (rows.length === 0) return null;
  return section("Records", ...rows.map(({ configuration: name, records: data }) => disclosure(`${name}: ${data.rows.length} records`,
    table(`${measure.plain}, ${name}`, ["Record", ...data.columns.map((column) => word(document, "column", column.name).plain)], data.rows.map((cells, index) => [String(index + 1), ...cells.map((cell) => (cell === null ? "no value" : String(cell)))])))));
}

function sources(document: ViewModel, measure: Measure): HTMLElement {
  return disclosure("Source of every value", ...measure.per_run.flatMap((row) => [facts([
    ["Run", code(row.run_id)],
    ["Run directory", code(document.runs.find((run) => run.run_id === row.run_id)?.directory ?? "not on the machine that made this page")],
    ["Definition instance, SHA-256", code(measure.definition.instance_sha256)],
  ]), table(`Sources for ${row.configuration}`, ["Value", "File in the capsule", "Key and field", "Kind of evidence"],
    row.quantities.map((item) => [item.label.plain, code(item.source.file), code(`${item.source.key} ${item.key.field}`), `${word(document, "provenance", item.provenance).plain}${item.evidence_class === null ? "" : `, ${word(document, "evidence_class", item.evidence_class).plain.toLowerCase()}`}`]))]));
}

/** A contract can permit a comparison that has nothing to compare, because one run holds no value. */
function withoutValue(document: ViewModel, measure: Measure, id: string): HTMLElement | null {
  const pair = document.comparisons.find((entry) => entry.id === id);
  const missing = measure.per_run.filter((row) => row.status !== "observed" && (row.run_id === pair?.a || row.run_id === pair?.b)).map((row) => row.configuration);
  return missing.length === 0 ? null : element("p", { class: "notice" }, `No value to compare: ${missing.join(" and ")} has no result for this measure. The statement above is about the conditions of the two runs only.`);
}

function index(document: ViewModel): HTMLElement[] {
  const others = document.outputs.filter((item) => !item.detail);
  return [
    element("h1", {}, "Measures"),
    table("Measures shown in detail", ["Measure", "Meaning"], document.measures.map((item) => [element("span", {}, measureLink(document, item.output_key, item.plain), small(item.technical)), item.explanation])),
    disclosure("Other stored results", table("Results stored in the capsule without a detailed view", ["Result", "Configuration", "Status", "Reason"], others.map((item) => [
      element("span", {}, word(document, "output", item.output_key).plain, small(item.output_key)), configuration(document, item.run_id), statusTag(document, item.status), item.reason === null ? "" : reasonText(document, item.reason)]))),
  ];
}

export function measure(document: ViewModel, key: string | null): HTMLElement[] {
  const item = document.measures.find((entry) => entry.output_key === key);
  if (item === undefined) return index(document);
  const entry = word(document, "output", item.output_key);
  const absent = item.per_run.flatMap((row) => (row.reason === null ? [] : [element("li", { class: "notice" }, `${row.configuration}: `, statusTag(document, row.status), " ", reasonText(document, row.reason))]));
  return [
    element("h1", {}, item.plain),
    element("p", { class: "lead" }, item.explanation, " ", draftMark(entry.review), small(item.technical)),
    ...document.charts.filter((chart) => chart.measure === item.output_key).map((chart) => figure(document, chart, item)),
    section("Values per configuration", values(document, item, `${item.plain} per configuration`), absent.length === 0 ? null : element("ul", { class: "plain" }, ...absent)),
    records(document, item) ?? element("div", {}),
    section("Comparing configurations", ...item.validity.map((claim) => element("div", { class: "card" }, element("h3", {}, pairLink(document, claim.comparison, pairName(document, claim.comparison))), claimBlock(document, claim), withoutValue(document, item, claim.comparison))), uncovered(document)),
    section("Details", scope(document, item), definition(document, item), parameters(document, item), sources(document, item), terms(document, "Terms used here", item.terms)),
  ];
}
