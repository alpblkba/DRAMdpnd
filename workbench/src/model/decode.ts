// The only way data becomes typed: every field is checked against the shape of docs/contracts/view-model.md and every problem is reported. The scientific invariants are checked where the page is made, not here.
import * as t from "./types.ts";

type Check<T> = (value: unknown, path: string, out: string[]) => value is T;
type Fields<T> = { readonly [K in keyof T]-?: Check<T[K]> };

export type Decoded = { ok: true; document: t.ViewModel } | { ok: false; found: string | null; problems: string[] };

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function scalar<T>(name: string, test: (value: unknown) => value is T): Check<T> {
  return (value, path, out): value is T => {
    if (test(value)) return true;
    out.push(`${path}: is not ${name}`);
    return false;
  };
}

const str = scalar("str", (v): v is string => typeof v === "string");
const bool = scalar("bool", (v): v is boolean => typeof v === "boolean");
const num = scalar("number", (v): v is number => typeof v === "number");
const int = scalar("int", (v): v is number => Number.isInteger(v));
const text = scalar("scalar", (v): v is string | number => typeof v === "string" || typeof v === "number");

function oneOf<T extends string>(name: string, values: readonly T[]): Check<T> {
  return (value, path, out): value is T => {
    if (values.some((item) => item === value)) return true;
    out.push(`${path}: ${JSON.stringify(value)} is not a known ${name}`);
    return false;
  };
}

function maybe<T>(check: Check<T>): Check<T | null> {
  return (value, path, out): value is T | null => value === null || check(value, path, out);
}

function list<T>(check: Check<T>): Check<T[]> {
  return (value, path, out): value is T[] => {
    if (!Array.isArray(value)) {
      out.push(`${path}: is not a list`);
      return false;
    }
    return value.map((item: unknown, index) => check(item, `${path}[${index}]`, out)).every(Boolean);
  };
}

function map<T>(check: Check<T>): Check<Record<string, T>> {
  return (value, path, out): value is Record<string, T> => {
    if (!isObject(value)) {
      out.push(`${path}: is not an object`);
      return false;
    }
    return Object.entries(value).map(([key, item]) => check(item, `${path}.${key}`, out)).every(Boolean);
  };
}

function object<T extends object>(fields: Fields<T>): Check<T> {
  return (value, path, out): value is T => {
    if (!isObject(value)) {
      out.push(`${path}: is not an object`);
      return false;
    }
    const before = out.length;
    for (const key in fields) {
      if (Object.hasOwn(value, key)) fields[key](value[key], `${path}.${key}`, out);
      else out.push(`${path}.${key}: is missing`);
    }
    for (const key of Object.keys(value)) if (!Object.hasOwn(fields, key)) out.push(`${path}.${key}: is not a field of this object`);
    return out.length === before;
  };
}

const status = oneOf("status", t.STATUS);
const basis = oneOf("basis", t.BASIS);
const assessment = oneOf("assessment", t.ASSESSMENT);
const origin = oneOf("origin", t.ORIGIN);
const contractField = oneOf("contract_field", t.CONTRACT_FIELD);
const claimLevel = oneOf("claim_level", t.CLAIM_LEVEL);
const parameterClass = oneOf("parameter_class", t.PARAMETER_CLASS);
const verification = oneOf("verification", t.VERIFICATION);
const documentation = oneOf("documentation", t.DOCUMENTATION);
const relation = oneOf("relation", t.RELATION);
const review = oneOf("review", t.REVIEW);
const scope = oneOf("scope", t.SCOPE);
const provenance = oneOf("provenance", t.PROVENANCE);
const evidenceClass = oneOf("evidence_class", t.EVIDENCE_CLASS);

const source = object<t.Source>({ file: str, key: str, run_id: maybe(str) });
const reason = maybe(object<t.Reason>({ reason_class: oneOf("reason_class", t.REASON_CLASS), text: str, engine_recorded: bool }));
const claim: Fields<t.Claim> = { claim_level: claimLevel, checked: list(contractField), declared: list(contractField), blocking: list(object<t.Blocking>({ field: contractField, basis, assessment })), other_reasons: list(str) };

const quantity = object<t.Quantity>({
  id: str,
  key: object<t.QuantityKey>({ capsule_manifest_sha256: str, scope, runs: list(str), output_key: str, instance_sha256: maybe(str), field: str, population: str, display: str }),
  kind: oneOf("kind", t.KIND),
  label: object<t.Quantity["label"]>({ name: str, plain: str, technical: str, terms: list(str) }),
  value: maybe(num),
  unit: maybe(str),
  denominator: maybe(num),
  display: object<t.Quantity["display"]>({ primary: maybe(str), secondary: maybe(str), conversion: maybe(object<t.Conversion>({ factor_ps: num, factor_source: str })), note: maybe(str) }),
  scope: object<t.Quantity["scope"]>({ population: str, window: str, resource: str, n: maybe(int), excluded: list(object<{ exclusion: string; count: number }>({ exclusion: str, count: int })) }),
  status,
  reason,
  provenance,
  evidence_class: maybe(evidenceClass),
  parameter_class: maybe(parameterClass),
  source,
});

const register: Fields<t.RegisterSource> = { origin, file: str, version: int, sha256: str };
const sources = object<t.Sources>({
  capsule: object<t.CapsuleSource>({ origin, name: str, capsule_id: str, format_version: str, manifest_sha256: str, created_at: str, directory: str }),
  register_at_capsule_time: object(register),
  register_current: object<t.CurrentRegister>({ ...register, differs_from_capsule_time: bool, rules: list(object<{ verification: t.Verification; count: number }>({ verification, count: int })) }),
  content: list(object<t.ContentSource>({ origin, file: str, version: str, sha256: str })),
  renderer: maybe(object<t.RendererSource>({ origin, sha256: str, css_sha256: str, state: oneOf("renderer_state", t.RENDERER_STATE) })),
});

const run = object<t.Run>({
  run_id: str, configuration: str, experiment: str, artifact: str, simulator_revision: str, evidence_status: oneOf("evidence_status", t.EVIDENCE_STATUS), started_at: str, directory: maybe(str),
  stimuli: list(object<{ file: string; sha256: string }>({ file: str, sha256: str })), settings: list(quantity),
});

const sides = object<t.Sides>({ equality: oneOf("equality", t.EQUALITY), meaning: str, rows: list(object<t.Sides["rows"][number]>({ name: str, a: maybe(text), b: maybe(text) })) });
const comparison = object<t.Comparison>({
  id: str, a: str, b: str, configuration_a: str, configuration_b: str, contract_version: str, source, intervention: list(str),
  fields: list(object<t.ContractRow>({ field: contractField, basis, assessment, note: str, evidence: list(object<{ label: string; values: string[] }>({ label: str, values: list(str) })) })),
  inputs: sides, completed_work: sides, accepted_requests: sides,
  validity: list(object<t.PairValidity>({ ...claim, measure: str, name: str, table: str, version: str, window: str, scope: maybe(str), relation: maybe(relation), depends_on: list(contractField) })),
  known_limitations: list(str),
});

const boundary = object<t.Boundary>({ name: str, boundary: str, relation, text: str, provisional: bool });
const measure = object<t.Measure>({
  output_key: str, family: str, plain: str, technical: str, explanation: str, terms: list(str),
  definition: object<t.Definition>({ name: str, version: str, instance_sha256: str, component_sha256: maybe(str), text: maybe(list(object<{ name: string; text: string }>({ name: str, text: str }))), note: maybe(str) }),
  parameters: list(object<t.Measure["parameters"][number]>({ name: str, value: maybe(text), parameter_class: maybe(parameterClass) })),
  boundaries: maybe(object<{ start: t.Boundary; end: t.Boundary }>({ start: boundary, end: boundary })),
  population: str, window: str,
  per_run: list(object<t.MeasureRun>({
    run_id: str, configuration: str, status, reason, quantities: list(quantity),
    records: maybe(object<t.Records>({ field: str, source, columns: list(object<{ name: string; unit: string }>({ name: str, unit: str })), rows: list(list(maybe(num))) })),
  })),
  validity: list(object<t.MeasureClaim>({ ...claim, comparison: str })),
});

const episode = object<t.Episode>({
  id: str, index: int, group: oneOf("episode_group", t.EPISODE_GROUP), start: int, end: int, lanes: list(object<t.Lane>({ id: str, name: str })),
  boundaries: list(object<t.EpisodeBoundary>({ id: str, boundary: str, relation, provisional: bool, text: str, lane: str, cycle: int, command: maybe(str), command_link: maybe(oneOf("command_link", t.COMMAND_LINK)), provenance })),
  overlaps: list(object<t.Overlap>({ id: str, kind: str, relation, lane: str, start: int, end: int, command: maybe(str), provenance })),
  commands: object<t.Episode["commands"]>({ total: int, rows: list(object<t.Command>({ id: str, cycle: int, command: str, lane: str, address: list(str), source_file: str, source_line: int, provenance })) }),
  provenance,
});
const rule = object<{ rule: string; verification: t.Verification }>({ rule: str, verification });
const duration = object<t.Duration>({
  name: str, cycles: int, evidence_class: evidenceClass, source: str, printed_by_run: maybe(int),
  register_binding: maybe(object<{ value: number; unit: string; tree: string }>({ value: int, unit: str, tree: str })), rule: maybe(rule), note: maybe(str),
});
const episodes = object<t.Episodes>({
  episode_type: str, version: str, classification: str, rule: str, per_group: int, address_levels: list(str), terms: list(str),
  runs: list(object<t.EpisodeRun>({
    run_id: str, configuration: str, state: oneOf("reconstruction", t.RECONSTRUCTION), differing_definitions: list(str),
    durations: list(duration), episodes: list(episode),
  })),
  provenance,
});

const viewModel = object<t.ViewModel>({
  view_model_version: str, generated_at: str,
  generator: object<t.ViewModel["generator"]>({ revision: maybe(str), working_tree_differs: bool }),
  sources,
  check: object<t.Check>({ origin, status: oneOf("capsule_status", t.CAPSULE_STATUS), documentation, native_verification: list(object<{ run_id: string; state: t.NativeVerification }>({ run_id: str, state: oneOf("native_verification", t.NATIVE_VERIFICATION) })), limitations: list(str), checked_at: str, platform: str }),
  annotations: object<t.Annotations>({ origin, present: bool, documentation, sha256: maybe(str), intent: maybe(str), findings: maybe(str) }),
  runs: list(run), comparisons: list(comparison),
  coverage: object<t.Coverage>({ runs: list(str), pairs: list(object<t.Coverage["pairs"][number]>({ a: str, b: str, comparison: maybe(str), statement: str })) }),
  measures: list(measure),
  charts: list(object<t.Chart>({
    id: str, measure: str, title: str, setting_label: maybe(str), unit: str,
    series: list(object<t.Series>({ run_id: str, configuration: str, setting: maybe(str), statistics: list(object<{ statistic: t.Statistic; quantity: string }>({ statistic: oneOf("statistic", t.STATISTIC), quantity: str })) })),
    claim_level: maybe(claimLevel), comparisons: list(str), caption: list(str),
  })),
  episodes: maybe(episodes), omitted: list(object<t.ViewModel["omitted"][number]>({ section: str, reason: str })),
  outputs: list(object<t.Output>({ run_id: str, output_key: str, definition: str, version: str, instance_sha256: str, status, reason, detail: bool, source })),
  statements: list(object<t.Statement>({ kind: oneOf("statement_kind", t.STATEMENT_KIND), text: str, scope, runs: list(str), source })),
  expectations: object<t.ViewModel["expectations"]>({ message: str, command: str }),
  handoff: object<t.ViewModel["handoff"]>({ commands: list(object<t.ViewModel["handoff"]["commands"][number]>({ command: str, purpose: str, run_id: maybe(str) })), legacy_page: maybe(str) }),
  vocabulary: map(map(object<t.Entry>({ technical: str, plain: str, explanation: str, review }))),
  glossary: list(object<t.Term>({ id: str, technical: str, plain: str, definition: str, rules: list(rule), review })),
});

/** Every quantity the document holds, settings included. */
export function allQuantities(document: t.ViewModel): t.Quantity[] {
  return [...document.runs.flatMap((item) => item.settings), ...document.measures.flatMap((item) => item.per_run.flatMap((row) => row.quantities))];
}

/** Every reconstructed episode of the document. */
export function allEpisodes(document: t.ViewModel): t.Episode[] {
  return document.episodes?.runs.flatMap((row) => row.episodes) ?? [];
}

function references(document: t.ViewModel): string[] {
  const out: string[] = [];
  const runs = new Set(document.runs.map((item) => item.run_id));
  const comparisons = new Set(document.comparisons.map((item) => item.id));
  const measures = new Set(document.measures.map((item) => item.output_key));
  const quantities = new Set(allQuantities(document).map((item) => item.id));
  const unique = (what: string, values: string[]): void => {
    for (const value of new Set(values.filter((item, index) => values.indexOf(item) !== index))) out.push(`${what} ${value} appears twice`);
  };
  const known = (where: string, what: string, set: Set<string>, value: string): void => {
    if (!set.has(value)) out.push(`${where} names an unknown ${what} ${value}`);
  };
  unique("run", document.runs.map((item) => item.run_id));
  unique("comparison", document.comparisons.map((item) => item.id));
  unique("measure", document.measures.map((item) => item.output_key));
  unique("quantity", allQuantities(document).map((item) => item.id));
  unique("glossary term", document.glossary.map((item) => item.id));
  if (runs.size === 0) out.push("the document has no run");
  for (const item of document.comparisons) for (const side of [item.a, item.b]) known(`comparison ${item.id}`, "run", runs, side);
  for (const item of document.coverage.pairs) {
    for (const side of [item.a, item.b]) known("coverage", "run", runs, side);
    if (item.comparison !== null) known("coverage", "comparison", comparisons, item.comparison);
  }
  for (const item of document.measures) {
    for (const row of item.per_run) {
      known(`measure ${item.output_key}`, "run", runs, row.run_id);
      const records = row.records;
      if (records !== null) for (const cells of records.rows) if (cells.length !== records.columns.length) out.push(`measure ${item.output_key}: a record has ${cells.length} values for ${records.columns.length} columns`);
    }
    for (const row of item.validity) known(`measure ${item.output_key}`, "comparison", comparisons, row.comparison);
  }
  for (const item of document.charts) {
    known(`chart ${item.id}`, "measure", measures, item.measure);
    for (const name of item.comparisons) known(`chart ${item.id}`, "comparison", comparisons, name);
    for (const row of item.series) for (const name of [row.setting, ...row.statistics.map((entry) => entry.quantity)]) if (name !== null) known(`chart ${item.id}`, "quantity", quantities, name);
  }
  for (const row of document.episodes?.runs ?? []) for (const item of row.episodes) known(`episode ${item.id}`, "run", runs, row.run_id);
  for (const item of allEpisodes(document)) {
    const where = `episode ${item.id}`;
    const lanes = new Set(item.lanes.map((lane) => lane.id));
    const commands = new Set(item.commands.rows.map((command) => command.id));
    unique(`${where}:`, [...item.lanes, ...item.commands.rows, ...item.boundaries, ...item.overlaps].map((part) => part.id));
    for (const part of [...item.boundaries, ...item.overlaps, ...item.commands.rows]) known(`${where}: ${part.id}`, "lane", lanes, part.lane);
    for (const part of [...item.boundaries, ...item.overlaps]) if (part.command !== null) known(`${where}: ${part.id}`, "command", commands, part.command);
    for (const command of item.commands.rows) if (command.address.length !== document.episodes?.address_levels.length) out.push(`${where}: ${command.id} has ${command.address.length} address parts for ${document.episodes?.address_levels.length} levels`);
  }
  unique("episode", allEpisodes(document).map((item) => item.id));
  return out;
}

export function decode(value: unknown): Decoded {
  if (!isObject(value)) return { ok: false, found: null, problems: ["the document is not an object"] };
  const found = value["view_model_version"];
  if (found !== t.SUPPORTED_VERSION) return { ok: false, found: typeof found === "string" ? found : null, problems: [`view model version ${JSON.stringify(found) ?? "missing"} is not the expected ${t.SUPPORTED_VERSION}`] };
  const problems: string[] = [];
  if (!viewModel(value, "document", problems)) return { ok: false, found, problems };
  const left = value.omitted.map((item) => `the document leaves out ${item.section}, which a page does not allow. Stated reason: ${item.reason}`);
  const unresolved = [...left, ...references(value)];
  return unresolved.length > 0 ? { ok: false, found, problems: unresolved } : { ok: true, document: value };
}
