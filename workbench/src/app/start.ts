// Reads the document once and draws the view the address names.
import { element, link } from "../dom/element.ts";
import { decode } from "../model/decode.ts";
import type { Decoded } from "../model/decode.ts";
import { href, parse } from "../model/routes.ts";
import type { Route } from "../model/routes.ts";
import { assertNever } from "../model/types.ts";
import type { ViewModel } from "../model/types.ts";
import { comparison } from "../screens/comparison.ts";
import { episode } from "../screens/episode.ts";
import { evidence } from "../screens/evidence.ts";
import { evidenceBar } from "../screens/evidence_bar.ts";
import { measure } from "../screens/measure.ts";
import { overview } from "../screens/overview.ts";
import { refusal } from "../screens/refusal.ts";
import { expectations, notFound } from "../screens/simple.ts";

function read(page: Document): Decoded {
  try {
    const value: unknown = JSON.parse(page.getElementById("view-model")?.textContent ?? "");
    return decode(value);
  } catch {
    return { ok: false, found: null, problems: ["the page holds no readable view model"] };
  }
}

function screen(model: ViewModel, route: Route): HTMLElement[] {
  switch (route.view) {
    case "overview": return overview(model);
    case "comparison": return comparison(model, route.pair);
    case "measure": return measure(model, route.measure);
    case "episode": return episode(model, route.episode);
    case "evidence": return evidence(model);
    case "expectations": return expectations(model);
    case "not_found": return notFound(model);
    default: return assertNever(route);
  }
}

const VIEWS: readonly (readonly [string, Route])[] = [
  ["Overview", { view: "overview" }], ["Comparisons", { view: "comparison", pair: null }], ["Measures", { view: "measure", measure: null }], ["Episodes", { view: "episode", episode: null }], ["Evidence", { view: "evidence" }], ["Expectations", { view: "expectations" }],
];

function navigation(model: ViewModel, route: Route): HTMLElement {
  return element("nav", { "aria-label": "Views" }, element("ul", {}, ...VIEWS.map(([name, target]) => element("li", {}, link(href(model, target), target.view === route.view ? { "aria-current": "page" } : {}, name)))));
}

export function start(page: Document): void {
  const root = page.getElementById("app");
  const decoded = read(page);
  if (root === null) return;
  if (!decoded.ok) {
    root.replaceChildren(refusal(decoded.found, decoded.problems));
    return;
  }
  const model = decoded.document;
  const main = element("main", { class: "page", id: "content", tabindex: "-1" });
  const skip = element("button", { class: "skip" }, "Skip to content");
  skip.addEventListener("click", () => main.focus());
  const top = element("header", {});
  root.replaceChildren(skip, top, main);
  const show = (): void => {
    const route = parse(model, page.location.hash);
    top.replaceChildren(navigation(model, route), evidenceBar(model));
    main.replaceChildren(...screen(model, route));
    page.title = `${main.querySelector("h1")?.textContent ?? ""} - DRAMdpnd`;
  };
  show();
  page.defaultView?.addEventListener("hashchange", () => {
    show();
    page.defaultView?.scrollTo(0, 0);
    main.focus({ preventScroll: true });
  });
}
