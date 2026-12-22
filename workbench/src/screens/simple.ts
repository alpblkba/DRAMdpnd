import { element, link } from "../dom/element.ts";
import { href } from "../model/routes.ts";
import type { ViewModel } from "../model/types.ts";
import { code } from "./words.ts";

export function expectations(document: ViewModel): HTMLElement[] {
  return [element("h1", {}, "Expectations"), element("p", {}, document.expectations.message), element("p", {}, "This command evaluates a record against the capsule:"), element("p", {}, code(document.expectations.command))];
}

/** Says that the address names nothing here, without repeating it. */
export function notFound(document: ViewModel): HTMLElement[] {
  return [element("h1", {}, "Not found"), element("p", {}, "The address names no view of this capsule."), element("p", {}, link(href(document, { view: "overview" }), {}, "Go to the overview"))];
}
