import { element } from "../dom/element.ts";
import { NATIVE_VERIFICATION } from "../model/types.ts";
import type { ViewModel } from "../model/types.ts";
import { disclosure, facts } from "./blocks.ts";
import { code, configuration, rendererTag, small, time, verificationTag, word } from "./words.ts";

/** What the page rests on. It separates the sealed part from what was added when the page was made, and it is a record of that moment. */
export function evidenceBar(document: ViewModel): HTMLElement {
  const { sources, check, generator } = document;
  const { capsule, register_at_capsule_time: sealed, register_current: current, renderer } = sources;
  const origin = (value: string): HTMLElement => element("h2", { class: "label" }, word(document, "origin", value).plain);
  return element("aside", { class: "evidence", "aria-label": "Evidence record" },
    element("div", { class: "evidence-groups" },
      element("div", { class: "sealed" }, origin(capsule.origin), facts([
        ["Capsule", element("span", {}, code(`${capsule.name}/${capsule.capsule_id}`), small(`format ${capsule.format_version}, sealed ${time(capsule.created_at)}`))],
        ["Rule register", `${sealed.file}, version ${sealed.version}`],
      ])),
      element("div", {}, origin(check.origin), facts([
        ["Capsule check", element("span", {}, word(document, "capsule_status", check.status).plain, small(`${time(check.checked_at)}, on ${check.platform}`))],
        ["Original outputs", element("ul", { class: "plain" }, ...NATIVE_VERIFICATION.flatMap((state) => {
          const runs = check.native_verification.filter((item) => item.state === state).map((item) => configuration(document, item.run_id));
          return runs.length === 0 ? [] : [element("li", {}, verificationTag(document, state), small(runs.join(", ")))];
        }))],
        ["Documentation", word(document, "documentation", check.documentation).plain],
      ])),
      element("div", {}, origin(current.origin), facts([
        ["Current rule register", element("span", {}, `version ${current.version}, `, current.differs_from_capsule_time ? element("strong", { class: "tag tag-note" }, "differs from the register at capsule time") : "same as at capsule time", small(current.rules.map((item) => `${item.count} ${word(document, "verification", item.verification).plain.toLowerCase()}`).join(", ")))],
        ["Page made by", element("span", {}, "DRAMdpnd ", code(generator.revision?.slice(0, 12) ?? "revision not recorded"), small(generator.working_tree_differs ? "with uncommitted changes" : "with no uncommitted changes"))],
      ]))),
    renderer?.state === "stale" ? element("p", { class: "notice" }, rendererTag(document, renderer.state), " ", word(document, "renderer_state", renderer.state).explanation) : null,
    ...check.limitations.map((text) => element("p", { class: "notice" }, text)),
    element("p", { class: "small" }, "This is a record. Nothing is checked again while the page is open."),
    disclosure("Hashes and versions", facts([
      ["Capsule manifest, SHA-256", code(capsule.manifest_sha256)],
      ["Rule register at capsule time, SHA-256", code(sealed.sha256)],
      ["Current rule register, SHA-256", code(current.sha256)],
      ...sources.content.map((item): [string, HTMLElement] => [`${item.file}, version ${item.version}, SHA-256`, code(item.sha256)]),
      ...(renderer === null ? [] : [["Renderer script, SHA-256", code(renderer.sha256)], ["Renderer styles, SHA-256", code(renderer.css_sha256)]] satisfies [string, HTMLElement][]),
      ["DRAMdpnd revision", code(generator.revision ?? "not recorded")],
      ["View model", `version ${document.view_model_version}, made ${time(document.generated_at)}`],
    ])));
}
