// Structural pieces shared by the screens: disclosures, tables, fact lists and claims.
import { element, link } from "../dom/element.ts";
import type { Child } from "../dom/element.ts";
import { href } from "../model/routes.ts";
import type { Claim, ContractField, ViewModel } from "../model/types.ts";
import { assessmentTag, claimTag, draftMark, small, word } from "./words.ts";

export function disclosure(summary: string, ...children: readonly Child[]): HTMLElement {
  return element("details", {}, element("summary", {}, summary), element("div", { class: "disclosed" }, ...children));
}

export function section(title: string, ...children: readonly Child[]): HTMLElement {
  return element("section", {}, element("h2", {}, title), ...children);
}

export function facts(rows: readonly (readonly [string, Child])[]): HTMLElement {
  return element("dl", { class: "facts" }, ...rows.map(([name, value]) => element("div", {}, element("dt", {}, name), element("dd", {}, value))));
}

/** A table whose first column names each row. The frame scrolls sideways on its own and can take the keyboard focus. */
export function table(caption: string, headers: readonly string[], rows: readonly (readonly Child[])[]): HTMLElement {
  return element("div", { class: "scroll", role: "region", tabindex: "0", "aria-label": caption },
    element("table", {},
      element("caption", {}, caption),
      element("thead", {}, element("tr", {}, ...headers.map((header) => element("th", { scope: "col" }, header)))),
      element("tbody", {}, ...rows.map((cells) => element("tr", {}, ...cells.map((cell, index) => (index === 0 ? element("th", { scope: "row" }, cell) : element("td", {}, cell))))))));
}

function names(document: ViewModel, fields: readonly ContractField[]): HTMLElement {
  return element("ul", {}, ...fields.map((field) => element("li", {}, word(document, "contract_field", field).plain)));
}

/** The conditions that keep a measure from a like-for-like comparison, or null when there is none. */
export function blocking(document: ViewModel, claim: Claim): HTMLElement | null {
  if (claim.blocking.length === 0 && claim.other_reasons.length === 0) return null;
  return element("ul", { class: "plain" },
    ...claim.blocking.map((item) => element("li", {}, `${word(document, "contract_field", item.field).plain}: `, assessmentTag(document, item.assessment), small(word(document, "basis", item.basis).plain))),
    ...claim.other_reasons.map((reason) => element("li", {}, reason)));
}

/** Conditions checked from the runs and conditions stated by the author, never in one list; an empty list is left out. */
export function conditions(document: ViewModel, claim: Claim): HTMLElement {
  return element("div", { class: "conditions" },
    claim.checked.length === 0 ? null : element("div", {}, element("p", { class: "label" }, "Checked by DRAMdpnd"), names(document, claim.checked)),
    claim.declared.length === 0 ? null : element("div", {}, element("p", { class: "label" }, "Declared by the author"), names(document, claim.declared)));
}

export function claimBlock(document: ViewModel, claim: Claim): HTMLElement {
  const blocked = blocking(document, claim);
  const entry = word(document, "claim_level", claim.claim_level);
  return element("div", { class: "claim" },
    element("p", {}, claimTag(document, claim.claim_level), " ", entry.explanation, " ", draftMark(entry.review)),
    blocked === null ? null : element("div", {}, element("p", { class: "label" }, "Not established or not met"), blocked),
    disclosure("Conditions this comparison meets", conditions(document, claim)));
}

export function terms(document: ViewModel, title: string, ids: readonly string[] | null): HTMLElement {
  const shown = document.glossary.filter((term) => ids === null || ids.includes(term.id));
  return disclosure(title, element("dl", { class: "terms" }, ...shown.map((term) => element("div", {},
    element("dt", {}, term.plain, " ", small(term.technical)),
    element("dd", {}, term.definition, " ", draftMark(term.review), ...term.rules.map((rule) => element("span", { class: "small block" }, `Rule ${rule.rule}: ${word(document, "verification", rule.verification).plain}`)))))));
}

export function pairLink(document: ViewModel, id: string, text: string): HTMLElement {
  return link(href(document, { view: "comparison", pair: id }), {}, text);
}

export function measureLink(document: ViewModel, key: string, text: string): HTMLElement {
  return link(href(document, { view: "measure", measure: key }), {}, text);
}

/** Pairs of configurations without a stored contract, stated in words. */
export function uncovered(document: ViewModel): HTMLElement | null {
  const missing = document.coverage.pairs.filter((pair) => pair.comparison === null);
  return missing.length === 0 ? null : element("ul", { class: "plain" }, ...missing.map((pair) => element("li", { class: "notice" }, pair.statement)));
}
