import { element } from "../dom/element.ts";
import { SUPPORTED_VERSION } from "../model/types.ts";

/** Shown in place of every screen when the document cannot be read. */
export function refusal(found: string | null, problems: readonly string[]): HTMLElement {
  return element("main", { class: "page", id: "content", tabindex: "-1" },
    element("h1", {}, "This page cannot be shown"),
    element("p", {}, "Its view model does not have the form this renderer reads, so nothing from it is displayed."),
    element("p", {}, `View model version in the page: ${found ?? "not stated"}. Version this renderer reads: ${SUPPORTED_VERSION}.`),
    element("h2", {}, "Problems found"),
    element("ul", {}, ...problems.slice(0, 50).map((problem) => element("li", {}, problem))),
    problems.length > 50 ? element("p", {}, `${problems.length - 50} further problems are not listed.`) : null);
}
