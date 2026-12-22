import { element, link } from "../dom/element.ts";
import type { Child } from "../dom/element.ts";
import { href } from "../model/routes.ts";
import type { ClaimLevel, Comparison, ContractRow, PairValidity, Sides, ViewModel } from "../model/types.ts";
import { blocking, conditions, disclosure, measureLink, pairLink, section, table, uncovered } from "./blocks.ts";
import { assessmentTag, claimTag, code, draftMark, small, word } from "./words.ts";

function evidence(row: ContractRow): HTMLElement {
  const rows = row.evidence.filter((item) => item.values.length > 0);
  if (rows.length === 0 && row.note === "") return element("span", {}, "none stored");
  return disclosure("Stored evidence", row.note === "" ? null : element("p", {}, row.note), ...rows.map((item) => element("div", {}, element("p", { class: "label" }, item.label), element("ul", {}, ...item.values.map((value) => element("li", {}, code(value)))))));
}

function sides(document: ViewModel, item: Comparison, title: string, data: Sides): HTMLElement {
  const entry = word(document, "equality", data.equality);
  const cell = (value: string | number | null): HTMLElement => (value === null ? element("span", {}, word(document, "equality", "not_recorded").plain) : code(String(value)));
  return element("div", {},
    element("h3", {}, `${title}: ${entry.plain.toLowerCase()}`),
    element("p", {}, data.meaning === "" ? entry.explanation : `Compared by ${data.meaning}.`),
    data.rows.length === 0 ? null : disclosure(`Values for ${title.toLowerCase()}`, table(title, ["Name", item.configuration_a, item.configuration_b], data.rows.map((row) => [code(row.name), cell(row.a), cell(row.b)]))));
}

function validity(document: ViewModel, level: ClaimLevel, rows: readonly PairValidity[]): HTMLElement | null {
  if (rows.length === 0) return null;
  const entry = word(document, "claim_level", level);
  const blocked = rows.some((row) => blocking(document, row) !== null);
  const label = (row: PairValidity): HTMLElement => {
    const detail = document.measures.find((item) => item.family === row.name);
    const plain = word(document, "measure", row.measure).plain;
    return element("span", {}, detail === undefined ? plain : measureLink(document, detail.output_key, plain), small(row.name), row.relation === "associated" ? small(word(document, "relation", row.relation).plain) : null);
  };
  return element("div", {},
    element("h3", {}, claimTag(document, level)),
    element("p", {}, entry.explanation, " ", draftMark(entry.review)),
    table(entry.plain, ["Measure", ...(blocked ? ["Not established or not met"] : []), "Conditions met"], rows.map((row): readonly Child[] => blocked ? [label(row), blocking(document, row), disclosure("Show conditions", conditions(document, row))] : [label(row), disclosure("Show conditions", conditions(document, row))])));
}

export function comparison(document: ViewModel, id: string | null): HTMLElement[] {
  const item = document.comparisons.find((entry) => entry.id === id);
  if (item === undefined) {
    return [element("h1", {}, "Comparisons"), element("p", {}, "A comparison covers one pair of runs that the capsule stores with a contract."),
      element("ul", {}, ...document.comparisons.map((entry) => element("li", {}, pairLink(document, entry.id, `${entry.configuration_a} and ${entry.configuration_b}`)))), uncovered(document) ?? element("p", {}, "Every pair of configurations has a stored contract.")];
  }
  const others = document.comparisons.filter((entry) => entry.id !== item.id);
  return [
    element("h1", {}, `${item.configuration_a} and ${item.configuration_b}`),
    others.length === 0 ? element("p", {}, "The only stored pair.") : element("p", {}, "Other stored pairs: ", ...others.flatMap((entry, index) => [index === 0 ? "" : ", ", pairLink(document, entry.id, `${entry.configuration_a} and ${entry.configuration_b}`)]), ". ", link(href(document, { view: "comparison", pair: null }), {}, "All pairs")),
    section("Conditions of the comparison", table(`Comparison contract, version ${item.contract_version}`, ["Condition", "Result", "How it is known", "Evidence"], item.fields.map((row) => [
      element("span", {}, word(document, "contract_field", row.field).plain, small(row.field)), assessmentTag(document, row.assessment), word(document, "basis", row.basis).plain, evidence(row)]))),
    section("Inputs and completed work", element("p", {}, "The programs given to the runs and the work the runs finished are compared separately."), sides(document, item, "Input programs", item.inputs), sides(document, item, "Completed work", item.completed_work), sides(document, item, "Accepted requests", item.accepted_requests)),
    section("What each measure supports", validity(document, "controlled", item.validity.filter((row) => row.claim_level === "controlled")), validity(document, "exploratory", item.validity.filter((row) => row.claim_level === "exploratory"))),
    section("Known limitations", element("ul", {}, ...item.known_limitations.map((text) => element("li", {}, text)))),
  ];
}
