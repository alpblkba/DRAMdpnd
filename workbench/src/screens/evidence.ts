import { element, link } from "../dom/element.ts";
import type { ViewModel } from "../model/types.ts";
import { disclosure, section, table } from "./blocks.ts";
import { code, configuration, reasonText, small, statusTag, word } from "./words.ts";

/** Where every value comes from and the existing commands that inspect it. */
export function evidence(document: ViewModel): HTMLElement[] {
  const { handoff, runs, outputs, sources } = document;
  return [
    element("h1", {}, "Evidence"),
    element("p", {}, "Paths are relative to the repository root, and files inside the capsule are relative to its directory ", code(sources.capsule.directory), "."),
    section("Inspect the evidence", table("Commands", ["Command", "Purpose"], handoff.commands.map((item) => [code(item.command), element("span", {}, item.purpose, item.run_id === null ? null : small(configuration(document, item.run_id)))])),
      handoff.legacy_page === null ? null : element("p", {}, link(handoff.legacy_page, {}, "Open the page of all runs"))),
    section("Runs", table("Run directories", ["Configuration", "Run", "Directory", "Input programs"], runs.map((run) => [
      run.configuration, code(run.run_id), run.directory === null ? "not on the machine that made this page" : code(run.directory),
      disclosure("SHA-256 of the inputs", element("ul", { class: "plain" }, ...run.stimuli.map((item) => element("li", {}, code(item.file), " ", code(item.sha256)))))]))),
    section("Stored results", ...runs.map((run) => disclosure(run.configuration, table(`Results stored for ${run.configuration}`, ["Result", "Status", "File and key in the capsule", "Definition instance, SHA-256"],
      outputs.filter((item) => item.run_id === run.run_id).map((item) => [
        element("span", {}, word(document, "output", item.output_key).plain, small(`${item.definition}, version ${item.version}`)),
        element("span", {}, statusTag(document, item.status), item.reason === null ? null : element("span", { class: "small block" }, reasonText(document, item.reason))),
        element("span", {}, code(item.source.file), " ", code(item.source.key)), code(item.instance_sha256)]))))),
    section("Settings", table("Source of each setting", ["Setting", "Configuration", "File in the capsule", "Key"], runs.flatMap((run) => run.settings.map((item) => [item.label.plain, run.configuration, code(item.source.file), code(item.source.key)])))),
  ];
}
