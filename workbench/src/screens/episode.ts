import { timeline } from "../charts/timeline.ts";
import { draw, element, link } from "../dom/element.ts";
import type { Child } from "../dom/element.ts";
import { href } from "../model/routes.ts";
import type { Command, Duration, Episode, EpisodeBoundary, EpisodeRun, Episodes, Overlap, ViewModel } from "../model/types.ts";
import { disclosure, facts, measureLink, section, table, terms } from "./blocks.ts";
import { code, draftMark, small, word } from "./words.ts";

function recomputed(document: ViewModel, item: { provenance: Episodes["provenance"] }): HTMLElement {
  return element("strong", { class: "tag tag-note" }, word(document, "provenance", item.provenance).plain);
}

function laneName(episode: Episode, id: string): string {
  return episode.lanes.find((lane) => lane.id === id)?.name ?? id;
}

function relationText(document: ViewModel, item: EpisodeBoundary): string {
  return `${word(document, "relation", item.relation).plain}${item.provisional ? ", provisional mapping" : ""}`;
}

function overlapText(document: ViewModel, item: Overlap): string {
  return `overlaps: ${word(document, "overlap", item.kind).plain}`;
}

function episodeLink(document: ViewModel, item: Episode): HTMLElement {
  return link(href(document, { view: "episode", episode: item.id }), {}, `Episode ${item.index}`);
}

function links(document: ViewModel, row: EpisodeRun, group: Episode["group"], current: string | null): Child {
  const found = row.episodes.filter((item) => item.group === group);
  return found.length === 0 ? "none" : element("span", { class: "sides" }, ...found.map((item) => (item.id === current ? element("strong", {}, `Episode ${item.index}`) : episodeLink(document, item))));
}

function choice(document: ViewModel, data: Episodes, current: string | null): HTMLElement {
  const [clean, other] = [word(document, "episode_group", "clean"), word(document, "episode_group", "not_clean")];
  return table("Episodes shown for each configuration", ["Configuration", "State", clean.plain, other.plain], data.runs.map((row) => {
    const state = word(document, "reconstruction", row.state);
    const shown = row.state === "available";
    return [element("span", {}, row.configuration, small(row.run_id)),
      element("span", {}, state.plain, small(state.explanation), row.differing_definitions.length === 0 ? null : element("span", { class: "small block" }, "Changed definitions: ", ...row.differing_definitions.flatMap((name, index) => [index === 0 ? "" : ", ", code(name)]))),
      shown ? links(document, row, "clean", current) : "not shown", shown ? links(document, row, "not_clean", current) : "not shown"];
  }));
}

function rule(document: ViewModel, data: Episodes): HTMLElement[] {
  const stored = document.outputs.find((item) => item.output_key === data.classification);
  return [element("p", {}, data.rule), element("p", {}, "Stored result behind the two groups: ", stored?.detail === true ? measureLink(document, data.classification, word(document, "output", data.classification).plain) : code(data.classification), ".")];
}

function index(document: ViewModel, data: Episodes): HTMLElement[] {
  const entry = word(document, "provenance", data.provenance);
  return [
    element("h1", {}, "Episodes"),
    element("p", { class: "lead" }, recomputed(document, data), " ", entry.explanation, " The capsule stores the results of all episodes and not the episodes themselves.", small(`${data.episode_type}, version ${data.version}`)),
    section("Choose an episode", choice(document, data, null)),
    section("How the episodes were chosen", ...rule(document, data)),
    section("Details", terms(document, "Terms used here", data.terms)),
  ];
}

/** How a duration was established: the value itself, the register's binding and the verification of its rule are stated apart. */
function established(document: ViewModel, part: Duration): HTMLElement {
  const { register_binding: bound, printed_by_run: printed, rule } = part;
  return element("ul", { class: "plain" },
    element("li", {}, "Derived from the configuration recorded with the run."),
    element("li", {}, printed === null ? "The run did not print this value." : `The run printed ${printed}, the same value.`),
    element("li", {}, bound === null ? part.note ?? "The register holds no binding." : `The register binds ${bound.value} ${bound.unit} for ${bound.tree}, the same value.`),
    rule === null ? null : element("li", {}, "The rule behind it, ", code(rule.rule), `, is a separate matter. Its verification: ${word(document, "verification", rule.verification).plain}.`));
}

function figure(document: ViewModel, data: Episodes, row: EpisodeRun, item: Episode, drawing: SVGElement, title: string): HTMLElement {
  const describe = (part: EpisodeBoundary): HTMLElement => element("span", {}, relationText(document, part), small(part.text));
  return element("figure", { class: "frame frame-none" },
    element("div", { class: "scroll", role: "region", tabindex: "0", "aria-label": title }, drawing),
    element("figcaption", {},
      element("p", {}, element("strong", {}, title), ". ", recomputed(document, item)),
      element("p", { class: "small" }, "Each number marks one boundary at its cycle. Boundaries at almost the same cycle are drawn below each other. A band is an interval that overlaps the episode in time and states no direction of influence. A band that reaches the edge can continue beyond it."),
      disclosure("View as table",
        table(`${title}: boundaries`, ["Number", "Boundary", "Cycle", "Lane", "How it is known"], item.boundaries.map((part, at) => [String(at + 1), element("span", {}, word(document, "boundary", part.boundary).plain, small(part.boundary)), String(part.cycle), laneName(item, part.lane), describe(part)])),
        item.overlaps.length === 0 ? element("p", {}, "No interval overlaps this episode.") : table(`${title}: overlapping intervals`, ["Interval", "From cycle", "To cycle", "Lane", "How it is known"], item.overlaps.map((part) => [overlapText(document, part), String(part.start), String(part.end), laneName(item, part.lane), word(document, "relation", part.relation).explanation])),
        table(`Durations used for ${row.configuration}`, ["Name", "Controller cycles", "Kind of evidence", "How it was established", "Source"], row.durations.map((part) => [code(part.name), String(part.cycles), word(document, "evidence_class", part.evidence_class).plain, established(document, part), part.source])),
        element("p", { class: "small" }, `Episode definition: ${data.episode_type}, version ${data.version}.`))));
}

function commandTable(document: ViewModel, data: Episodes, item: Episode): HTMLElement {
  const joined = (command: Command): HTMLElement => element("ul", { class: "plain" },
    ...item.boundaries.flatMap((part, at) => (part.command === command.id ? [element("li", {}, `${at + 1}, ${word(document, "boundary", part.boundary).plain}`, small(relationText(document, part)))] : [])),
    ...item.overlaps.filter((part) => part.command === command.id).map((part) => element("li", {}, overlapText(document, part))));
  const address = (command: Command): string => data.address_levels.flatMap((level, at) => (command.address[at] === undefined || command.address[at] === "all" ? [] : [`${level} ${command.address[at]}`])).join(", ");
  const { total, rows } = item.commands;
  return table(`${rows.length === total ? `All ${total}` : `${rows.length} of ${total}`} commands from cycle ${item.start} to ${item.end}. ${word(document, "provenance", item.provenance).plain}`, ["Cycle", "Command", "Address", "Linked boundary or interval", "Line of the trace"],
    rows.map((command) => [String(command.cycle), code(command.command), address(command), joined(command), element("span", {}, String(command.source_line), small(command.source_file))]));
}

/** Boundaries as buttons beside the command table. Selecting one marks it in the drawing and marks its command. */
function linked(document: ViewModel, data: Episodes, item: Episode, drawing: SVGElement): HTMLElement {
  const commands = commandTable(document, data, item);
  commands.classList.add("window");
  const rows = [...commands.querySelectorAll<HTMLElement>("tbody tr")];
  const message = element("p", { class: "notice", "aria-live": "polite" }, "Select a boundary to mark its command.");
  const buttons = item.boundaries.map((part, at) => element("button", { class: "choice", "aria-pressed": "false" }, `${at + 1}. ${word(document, "boundary", part.boundary).plain}`, small(`Cycle ${part.cycle}, ${laneName(item, part.lane)}`), small(relationText(document, part))));
  const marked = (kind: string): (Element | null)[] => item.boundaries.map((part) => drawing.querySelector(`[id="${CSS.escape(`${kind}-${part.id}`)}"]`));
  const [glyphs, guides] = [marked("glyph"), marked("guide")];
  const select = (chosen: number): void => {
    const part = item.boundaries[chosen];
    if (part === undefined) return;
    buttons.forEach((button, at) => { button.ariaPressed = String(at === chosen); });
    for (const marks of [glyphs, guides]) marks.forEach((mark, at) => mark?.classList.toggle("selected", at === chosen));
    const at = item.commands.rows.findIndex((command) => command.id === part.command);
    rows.forEach((row, position) => row.classList.toggle("selected", position === at));
    const command = item.commands.rows[at];
    const entry = part.command_link === null ? null : word(document, "command_link", part.command_link);
    message.replaceChildren(element("strong", {}, `${chosen + 1}. ${word(document, "boundary", part.boundary).plain}, cycle ${part.cycle}`), `. ${relationText(document, part)}. `,
      ...(command === undefined || entry === null ? ["No command in the trace is linked to this boundary."] : [`${entry.plain}: `, code(command.command), ` at cycle ${command.cycle}, ${laneName(item, command.lane)}. ${entry.explanation}`]));
    const row = rows[at];
    if (row !== undefined) commands.scrollTop = row.offsetTop - commands.clientHeight / 2;
  };
  buttons.forEach((button, at) => button.addEventListener("click", () => select(at)));
  glyphs.forEach((glyph, at) => glyph?.addEventListener("click", () => select(at)));
  return element("div", {}, message, element("div", { class: "linked" }, element("ul", { class: "plain" }, ...buttons.map((button) => element("li", {}, button))), commands));
}

export function episode(document: ViewModel, id: string | null): HTMLElement[] {
  const data = document.episodes;
  if (data === null) return [element("h1", {}, "Episodes"), element("p", {}, "This capsule stores no classification of episodes, so none was recomputed.")];
  const row = data.runs.find((entry) => entry.episodes.some((item) => item.id === id));
  const item = row?.episodes.find((entry) => entry.id === id);
  if (row === undefined || item === undefined) return index(document, data);
  const group = word(document, "episode_group", item.group);
  const title = `Episode ${item.index} of ${row.configuration}`;
  const drawing = draw(timeline({
    id: "timeline-title", title, valueLabel: word(document, "unit", "cycle").plain, start: item.start, end: item.end, lanes: item.lanes,
    labels: { observed: word(document, "relation", "observed").plain, derived: word(document, "relation", "derived").plain, associated: word(document, "relation", "associated").plain, provisional: `${word(document, "relation", "observed").plain}, provisional mapping` },
    events: item.boundaries.map((part) => ({ id: part.id, lane: part.lane, cycle: part.cycle, relation: part.relation, provisional: part.provisional, text: `${word(document, "boundary", part.boundary).plain}, cycle ${part.cycle}, ${relationText(document, part)}` })),
    bands: item.overlaps.map((part) => ({ lane: part.lane, start: part.start, end: part.end, label: overlapText(document, part) })),
  }));
  return [
    element("h1", {}, title),
    element("p", { class: "lead" }, recomputed(document, item), " ", word(document, "provenance", item.provenance).explanation, " Episodes are numbered from 0 in the order of the run."),
    element("p", {}, element("strong", {}, group.plain), `. ${group.explanation} `, draftMark(group.review)),
    figure(document, data, row, item, drawing, title),
    section("Boundaries and their commands", linked(document, data, item, drawing)),
    section("Other episodes", choice(document, data, item.id)),
    section("Details",
      disclosure("How the episodes were chosen", ...rule(document, data)),
      disclosure("Source of the commands", facts([["Run", code(row.run_id)], ["Run directory", code(document.runs.find((run) => run.run_id === row.run_id)?.directory ?? "not on the machine that made this page")]])),
      terms(document, "Terms used here", data.terms)),
  ];
}
