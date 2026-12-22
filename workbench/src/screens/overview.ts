import { element } from "../dom/element.ts";
import type { Comparison, ViewModel } from "../model/types.ts";
import { disclosure, facts, measureLink, pairLink, section, table, terms, uncovered } from "./blocks.ts";
import { assessmentTag, code, configuration, setting, small, word } from "./words.ts";

function notes(document: ViewModel): HTMLElement {
  const { annotations } = document;
  const source = small(`${word(document, "origin", annotations.origin).plain}. ${word(document, "origin", annotations.origin).explanation}`);
  if (!annotations.present) return section("Author's notes", element("p", {}, "Author's notes: not yet written"), source);
  if (annotations.intent === null && annotations.findings === null) return section("Author's notes", element("p", {}, `Author's notes: ${word(document, "documentation", annotations.documentation).plain.toLowerCase()}`), source);
  return section("Author's notes", facts([["Intent", annotations.intent ?? "not written"], ["Findings", annotations.findings ?? "not written"]]), source);
}

function pair(document: ViewModel, item: Comparison): HTMLElement {
  const side = (runId: string, path: string): HTMLElement => {
    const found = document.runs.find((run) => run.run_id === runId)?.settings.find((quantity) => quantity.label.technical === path);
    return element("span", {}, `${configuration(document, runId)}: `, found === undefined ? "not recorded" : found.display.primary);
  };
  const label = (path: string): string => document.runs.flatMap((run) => run.settings).find((quantity) => quantity.label.technical === path)?.label.plain ?? path;
  const conditions = item.fields.filter((row) => row.field === "intervention" || row.field === "controlled_variables");
  return element("li", { class: "card" },
    element("h3", {}, pairLink(document, item.id, `${item.configuration_a} and ${item.configuration_b}`)),
    facts([
      ...item.intervention.map((path): [string, HTMLElement] => [`Changed: ${label(path)}`, element("span", { class: "sides" }, side(item.a, path), side(item.b, path))]),
      ...conditions.map((row): [string, HTMLElement] => [word(document, "contract_field", row.field).plain, element("span", {}, assessmentTag(document, row.assessment), small(word(document, "basis", row.basis).plain))]),
    ]),
    disclosure("Changed path in the configuration", ...item.intervention.map((path) => element("p", {}, code(path)))));
}

export function overview(document: ViewModel): HTMLElement[] {
  const settings = document.runs[0]?.settings ?? [];
  return [
    element("h1", {}, document.sources.capsule.name),
    notes(document),
    section("Runs", table("Runs in this capsule", ["Configuration", ...settings.map((item) => item.label.plain), "Source of the setting", "Simulator revision", "Evidence"],
      document.runs.map((run) => [
        element("span", {}, run.configuration, small(run.run_id)),
        ...run.settings.map((item) => setting(document, item)),
        element("span", {}, ...run.settings.map((item) => (item.evidence_class === null ? "not recorded" : word(document, "evidence_class", item.evidence_class).plain))),
        element("span", {}, code(run.simulator_revision.slice(0, 12)), small(run.artifact)),
        word(document, "evidence_status", run.evidence_status).plain,
      ]))),
    section("What was changed and what was held constant", element("ul", { class: "cards" }, ...document.comparisons.map((item) => pair(document, item))), uncovered(document)),
    section("Measures shown in detail", element("ul", {}, ...document.measures.map((item) => element("li", {}, measureLink(document, item.output_key, item.plain), small(item.technical))))),
    section("More",
      disclosure("Recorded limitations", ...limitations(document)),
      terms(document, "Terms", null)),
  ];
}

function limitations(document: ViewModel): HTMLElement[] {
  const scopes = new Map<string, string[]>();
  for (const item of document.statements) {
    const title = item.runs.map((run) => configuration(document, run)).join(" and ");
    scopes.set(title, [...(scopes.get(title) ?? []), item.text]);
  }
  return [...scopes].map(([title, texts]) => element("div", {}, element("p", { class: "label" }, title), element("ul", {}, ...texts.map((text) => element("li", {}, text)))));
}
