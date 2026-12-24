// The view model, version 0.3, written by hand from docs/contracts/view-model.md. null means "no value" and is never replaced by another value.

export const SUPPORTED_VERSION = "0.3";

export const CAPSULE_STATUS = ["VALID"] as const;
export const EVIDENCE_STATUS = ["VALID", "UNVERIFIED", "INVALID", "INCOMPLETE", "UNSUPPORTED"] as const;
export const NATIVE_VERIFICATION = ["verified", "unavailable"] as const;
export const DOCUMENTATION = ["complete", "incomplete", "malformed"] as const;
export const BASIS = ["checked", "declared", "unknown"] as const;
export const ASSESSMENT = ["satisfied", "violated", "inconclusive", "not_applicable"] as const;
export const STATUS = ["observed", "not_observed", "inconclusive", "not_modeled"] as const;
export const REASON_CLASS = ["capability_absent", "parameter_missing", "evidence_insufficient", "data_unavailable", "not_applicable", "unclassified"] as const;
export const PROVENANCE = ["sealed_capsule", "reconstructed_native", "schematic"] as const;
export const EVIDENCE_CLASS = ["simulation", "fault_injection", "analytic", "cited_reference", "config_derived", "assumption"] as const;
export const PARAMETER_CLASS = ["P0", "P1"] as const;
export const CLAIM_LEVEL = ["exploratory", "controlled"] as const;
export const VERIFICATION = ["verified", "derived", "pending", "not_in_source", "conflicting"] as const;
export const STATEMENT_KIND = ["background", "observation", "derived", "interpretation", "limitation"] as const;
export const ORIGIN = ["sealed_observation", "author_annotation", "generation_check", "presentation_content"] as const;
export const RELATION = ["observed", "derived", "associated"] as const;
export const RENDERER_STATE = ["current", "stale"] as const;
export const EQUALITY = ["identical", "different", "not_recorded"] as const;
export const STATISTIC = ["min", "median", "mean", "max", "count"] as const;
export const CONTRACT_FIELD = ["intervention", "controlled_variables", "workload_equivalence", "observation_window", "observation_equivalence", "measurement_equivalence", "termination_condition", "known_limitations"] as const;
export const RECONSTRUCTION = ["available", "data_unavailable", "definition_mismatch"] as const;
export const EPISODE_GROUP = ["clean", "not_clean"] as const;
export const COMMAND_LINK = ["issue", "computed_from", "same_cycle"] as const;
export const KIND = ["duration", "count", "setting", "ratio"] as const;
export const SCOPE = ["run", "pair", "capsule"] as const;
export const REVIEW = ["draft", "reviewed"] as const;

export type CapsuleStatus = (typeof CAPSULE_STATUS)[number];
export type EvidenceStatus = (typeof EVIDENCE_STATUS)[number];
export type NativeVerification = (typeof NATIVE_VERIFICATION)[number];
export type Documentation = (typeof DOCUMENTATION)[number];
export type Basis = (typeof BASIS)[number];
export type Assessment = (typeof ASSESSMENT)[number];
export type Status = (typeof STATUS)[number];
export type ReasonClass = (typeof REASON_CLASS)[number];
export type Provenance = (typeof PROVENANCE)[number];
export type EvidenceClass = (typeof EVIDENCE_CLASS)[number];
export type ParameterClass = (typeof PARAMETER_CLASS)[number];
export type ClaimLevel = (typeof CLAIM_LEVEL)[number];
export type Verification = (typeof VERIFICATION)[number];
export type StatementKind = (typeof STATEMENT_KIND)[number];
export type Origin = (typeof ORIGIN)[number];
export type Relation = (typeof RELATION)[number];
export type RendererState = (typeof RENDERER_STATE)[number];
export type Equality = (typeof EQUALITY)[number];
export type Statistic = (typeof STATISTIC)[number];
export type ContractField = (typeof CONTRACT_FIELD)[number];
export type Reconstruction = (typeof RECONSTRUCTION)[number];
export type EpisodeGroup = (typeof EPISODE_GROUP)[number];
export type CommandLink = (typeof COMMAND_LINK)[number];
export type Kind = (typeof KIND)[number];
export type Scope = (typeof SCOPE)[number];
export type Review = (typeof REVIEW)[number];

export interface Source { file: string; key: string; run_id: string | null }
export interface Reason { reason_class: ReasonClass; text: string; engine_recorded: boolean }
export interface Blocking { field: ContractField; basis: Basis; assessment: Assessment }

export interface QuantityKey { capsule_manifest_sha256: string; scope: Scope; runs: string[]; output_key: string; instance_sha256: string | null; field: string; population: string; display: string }
export interface Conversion { factor_ps: number; factor_source: string }
export interface Quantity {
  id: string;
  key: QuantityKey;
  kind: Kind;
  label: { name: string; plain: string; technical: string; terms: string[] };
  value: number | null;
  unit: string | null;
  denominator: number | null;
  display: { primary: string | null; secondary: string | null; conversion: Conversion | null; note: string | null };
  scope: { population: string; window: string; resource: string; n: number | null; excluded: { exclusion: string; count: number }[] };
  status: Status;
  reason: Reason | null;
  provenance: Provenance;
  evidence_class: EvidenceClass | null;
  parameter_class: ParameterClass | null;
  source: Source;
}

export interface CapsuleSource { origin: Origin; name: string; capsule_id: string; format_version: string; manifest_sha256: string; created_at: string; directory: string }
export interface RegisterSource { origin: Origin; file: string; version: number; sha256: string }
export interface CurrentRegister extends RegisterSource { differs_from_capsule_time: boolean; rules: { verification: Verification; count: number }[] }
export interface ContentSource { origin: Origin; file: string; version: string; sha256: string }
export interface RendererSource { origin: Origin; sha256: string; css_sha256: string; state: RendererState }
export interface Sources { capsule: CapsuleSource; register_at_capsule_time: RegisterSource; register_current: CurrentRegister; content: ContentSource[]; renderer: RendererSource | null }

export interface Check { origin: Origin; status: CapsuleStatus; documentation: Documentation; native_verification: { run_id: string; state: NativeVerification }[]; limitations: string[]; checked_at: string; platform: string }
export interface Annotations { origin: Origin; present: boolean; documentation: Documentation; sha256: string | null; intent: string | null; findings: string | null }

export interface Run { run_id: string; configuration: string; experiment: string; artifact: string; simulator_revision: string; evidence_status: EvidenceStatus; started_at: string; directory: string | null; stimuli: { file: string; sha256: string }[]; settings: Quantity[] }

export interface Sides { equality: Equality; meaning: string; rows: { name: string; a: string | number | null; b: string | number | null }[] }
export interface ContractRow { field: ContractField; basis: Basis; assessment: Assessment; note: string; evidence: { label: string; values: string[] }[] }
export interface Claim { claim_level: ClaimLevel; checked: ContractField[]; declared: ContractField[]; blocking: Blocking[]; other_reasons: string[] }
export interface PairValidity extends Claim { measure: string; name: string; table: string; version: string; window: string; scope: string | null; relation: Relation | null; depends_on: ContractField[] }
export interface Comparison { id: string; a: string; b: string; configuration_a: string; configuration_b: string; contract_version: string; source: Source; intervention: string[]; fields: ContractRow[]; inputs: Sides; completed_work: Sides; accepted_requests: Sides; validity: PairValidity[]; known_limitations: string[] }
export interface Coverage { runs: string[]; pairs: { a: string; b: string; comparison: string | null; statement: string }[] }

export interface Boundary { name: string; boundary: string; relation: Relation; text: string; provisional: boolean }
export interface Records { field: string; source: Source; columns: { name: string; unit: string }[]; rows: (number | null)[][] }
export interface MeasureRun { run_id: string; configuration: string; status: Status; reason: Reason | null; quantities: Quantity[]; records: Records | null }
export interface MeasureClaim extends Claim { comparison: string }
export interface Definition { name: string; version: string; instance_sha256: string; component_sha256: string | null; text: { name: string; text: string }[] | null; note: string | null }
export interface Measure {
  output_key: string;
  family: string;
  plain: string;
  technical: string;
  explanation: string;
  terms: string[];
  definition: Definition;
  parameters: { name: string; value: string | number | null; parameter_class: ParameterClass | null }[];
  boundaries: { start: Boundary; end: Boundary } | null;
  population: string;
  window: string;
  per_run: MeasureRun[];
  validity: MeasureClaim[];
}

export interface Series { run_id: string; configuration: string; setting: string | null; statistics: { statistic: Statistic; quantity: string }[] }
export interface Chart { id: string; measure: string; title: string; setting_label: string | null; unit: string; series: Series[]; claim_level: ClaimLevel | null; comparisons: string[]; caption: string[] }
/** Everything below was recomputed when the page was made and carries that provenance. Cycles are positions in the native trace. */
export interface Lane { id: string; name: string }
export interface EpisodeBoundary { id: string; boundary: string; relation: Relation; provisional: boolean; text: string; lane: string; cycle: number; command: string | null; command_link: CommandLink | null; provenance: Provenance }
export interface Overlap { id: string; kind: string; relation: Relation; lane: string; start: number; end: number; command: string | null; provenance: Provenance }
export interface Command { id: string; cycle: number; command: string; lane: string; address: string[]; source_file: string; source_line: number; provenance: Provenance }
export interface Episode { id: string; index: number; group: EpisodeGroup; start: number; end: number; lanes: Lane[]; boundaries: EpisodeBoundary[]; overlaps: Overlap[]; commands: { total: number; rows: Command[] }; provenance: Provenance }
/** A timing parameter's value from the run's configuration, the register's binding of it and the verification of its rule, which are three separate statements. */
export interface Duration { name: string; cycles: number; evidence_class: EvidenceClass; source: string; printed_by_run: number | null; register_binding: { value: number; unit: string; tree: string } | null; rule: { rule: string; verification: Verification } | null; note: string | null }
export interface EpisodeRun { run_id: string; configuration: string; state: Reconstruction; differing_definitions: string[]; durations: Duration[]; episodes: Episode[] }
export interface Episodes { episode_type: string; version: string; classification: string; rule: string; per_group: number; address_levels: string[]; terms: string[]; runs: EpisodeRun[]; provenance: Provenance }
export interface Output { run_id: string; output_key: string; definition: string; version: string; instance_sha256: string; status: Status; reason: Reason | null; detail: boolean; source: Source }
export interface Statement { kind: StatementKind; text: string; scope: Scope; runs: string[]; source: Source }
export interface Entry { technical: string; plain: string; explanation: string; review: Review }
export interface Term { id: string; technical: string; plain: string; definition: string; rules: { rule: string; verification: Verification }[]; review: Review }

export interface ViewModel {
  view_model_version: string;
  generated_at: string;
  generator: { revision: string | null; working_tree_differs: boolean };
  sources: Sources;
  check: Check;
  annotations: Annotations;
  runs: Run[];
  comparisons: Comparison[];
  coverage: Coverage;
  measures: Measure[];
  charts: Chart[];
  episodes: Episodes | null;
  omitted: { section: string; reason: string }[];
  outputs: Output[];
  statements: Statement[];
  expectations: { message: string; command: string };
  handoff: { commands: { command: string; purpose: string; run_id: string | null }[]; legacy_page: string | null };
  vocabulary: Record<string, Record<string, Entry>>;
  glossary: Term[];
}

/** Reached only when a union gains a member that a switch does not handle, which the compiler reports. */
export function assertNever(value: never): never {
  throw new Error(`unhandled value ${JSON.stringify(value)}`);
}
