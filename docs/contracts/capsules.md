# Capsules and expectation records

Version: 0.2 (draft)

A capsule is a sealed, versioned snapshot of existing run evidence and of the outputs computed from it. An expectation record states one expectation about such outputs, with the rules it rests on, the measures it reads and the conditions under which it applies. The runner evaluates one record against one capsule. `scripts/capsule.py` and `scripts/atlas.py` implement this contract, and `bin/dramdpnd capsule` and `bin/dramdpnd atlas` expose it.

## Capsule layout

A capsule lives under `runs/capsules/NAME/CAPSULE_ID/`. `NAME` alone refers to the newest capsule of that name. Every sealed file is canonical JSON, with sorted keys and no insignificant whitespace.

| File | Holds |
| --- | --- |
| `manifest.json` | The manifest, below |
| `outputs/RUN_ID.json` | Every stored output of one run, keyed by output name, each with the definition instance it was computed under |
| `configuration/RUN_ID.json` | The run's flattened configuration, from the same parser as the comparison contract |
| `pairs/RUN_A__RUN_B.json` | The comparison contract of one declared pair, with per-measure validity |
| `limitations.json` | The limitations each run's outputs and each pair's contract report |
| `annotations.json` | Not sealed: `intent` and `findings`, written by a person after the build |

### Manifest

| Field | Content |
| --- | --- |
| `format_version` | The capsule format, `0.2` |
| `capsule_id`, `name`, `created_at` | Identity and build time |
| `runs` | Per run: run identifier, artifact, `evidence_status`, SHA-256 of `metadata.json`, output manifest hash, simulator revision and executable hash, canonical configuration hash, stimulus hashes, experiment and configuration name, start time and any registration field |
| `pairs` | The declared pairs and their intervention paths |
| `analysis_parameters` | G and W as supplied to the build; G defaults to tREFI and W has none |
| `definitions` | Every measure definition with its version, role and hash; the component hashes of measurement equivalence; and every definition instance the stored outputs use |
| `register` | The rule register file's path, SHA-256, version, contract version and the version of every rule, at build time |
| `dramdpnd` | The repository revision and a flag set when the working tree differs from it |
| `files` | The SHA-256 of every sealed file |

Every field is required. The manifest records at least one run, and every run record carries every field listed. The file inventory lists the outputs and configuration of every run, the contract of every pair and `limitations.json`, with safe relative paths only. A pair joins two different runs and is recorded once. `definitions` holds non-empty measures, components and instances, every listed instance is complete and listed under its own hash, and every component hash is a SHA-256.

A definition instance is a definition together with the parameters that change its value: G and `G_basis`, W, the boundary pair, the scope, the stimulus and the input window. Its hash covers both. Two outputs computed under different parameters have different instance hashes and are not equivalent ([measures](measures.md)). Every stored output names its instance, and the manifest lists that same instance.

### Identity

`CAPSULE_ID` is the build time in UTC and the first 12 hexadecimal digits of the SHA-256 over every manifest field except `capsule_id`. Since `files` is one of those fields, the identity covers every sealed file. A change to the manifest or to any sealed file makes the capsule `INVALID`, because the recorded identity no longer equals the identity its content implies, or a file no longer matches its hash. The directory name must equal the recorded identity.

### Annotations

`annotations.json` holds `intent` and `findings` as strings. It lies outside the seal. Writing or changing it does not change the capsule identity, the manifest hash or the evidence status. Findings may therefore depend on evaluations of the capsule, and no sealed file is edited to record them. An evaluation records the annotation file's SHA-256, if it exists, so the annotation state an evaluation saw can be identified.

## Building

`dramdpnd capsule build NAME --runs RUN... [--pairs A:B...] [--intervention PATH]` assembles a capsule from runs that already exist. It never runs a simulation. Every run's native evidence is verified through the uncached path, and the build refuses a run whose `evidence_status` is not `VALID`. Mechanism outputs are computed with the derived event cache disabled.

The build accepts no warm-up declaration. Each pair contract is therefore stored with `observation_window` assessed from the run records alone, and where they declare no warm-up the field is `inconclusive`. `recovery_latency` and `alert_latency` depend on `observation_window`, so their stored pair validity is then `exploratory`, and a record that compares them across runs gives `inconclusive`. Measures counted over the whole run do not depend on `observation_window` and are not affected. No warm-up value is chosen here.

## Immutability

A capsule is written once. The builder writes into a staging directory, computes the identity and renames the directory into place, and it refuses a target that exists. No command modifies a capsule. A rebuild creates a new capsule identity beside the old one. Evaluation results are stored outside the capsule, under `runs/evaluations/RECORD_ID/`, and refer to the capsule by the SHA-256 of its manifest.

## Checking

`dramdpnd capsule check NAME` reports three things apart:

| Report | Values | Decided by |
| --- | --- | --- |
| `status` | `VALID`, `INVALID` | Manifest structure and identity, every sealed file against its hash, every stored output's instance, and every run's native evidence where it is present |
| `native_verification`, per run | `verified`, `unavailable`, `failed` | Whether the run's native evidence on this machine was found and matches the recorded identity |
| `documentation` | `complete`, `incomplete`, `malformed` | `annotations.json` |

A malformed or structurally incomplete manifest gives `INVALID` with a diagnostic, never an exception. The same holds for the nested content readers use: a stored output's instance must have a string definition, version and role, a parameter object and a SHA-256 hash; a sealed configuration must be a JSON object; a pair contract must be an object whose fields and measure tables are objects; and a run's registration field is absent or an object. A run whose native evidence is absent from the machine leaves the capsule `VALID`, with `unavailable` for that run and a stated limitation. A run whose native evidence is present but differs, or is no longer `VALID`, makes the capsule `INVALID`.

## Reading stored outputs

A reader names the definition version and instance hash it expects. The stored output is returned only when both match. Otherwise the read is refused with both versions named. An output computed under an older name or version is never reinterpreted under the current one. This applies to the renames recorded in [episodes](episodes.md): no stored output exists under the old names, and a capsule refuses one.

## Expectation records

Expectation records and their predicate code live under `atlas/` at the repository root. A record is one TOML file. Its predicate module is a Python file in the same directory, named by the record's `predicate`. Registration writes `RECORD.vVERSION.snapshot.json` beside the record.

| Field | Content |
| --- | --- |
| `id`, `version`, `statement` | Identity and the expectation in words |
| `diagnostic` | `true` for a diagnostic hypothesis, which produces a residual and never a verdict |
| `registration`, `registered_at` | `retrospective` or `prospective`, and an offset-aware time |
| `experiment`, `configurations` | The experiment and the configurations whose runs the record reads |
| `rests_on` | At least one entry; per entry, a registered rule, the answer the record assumes and its basis |
| `parameter` | Per entry: a registered parameter name, either a `value` or `binding = true`, and a justification |
| `analysis` | G and W, each with a value or, for G only, `basis = "default_tREFI"`, and a justification |
| `measure` | Per entry: a local `key`, the definition name, its version and its instance parameters other than G and W |
| `applicability` | Conditions, below |
| `predicate` | `module:function`; for a diagnostic record, a residual function |
| `tolerance` | A kind and a justification, passed to the predicate |
| `failure_interpretation` | What a violation would mean |
| `pairs` | `configurations`, the pairs the record compares, and optionally `depends_on`, further comparison contract fields |

A record that uses a storm-dependent definition declares G, and one that uses refresh collision declares W. The runner adds them to the instance parameters, so a record cannot name a G that differs from its declaration. A record over more than one configuration declares pairs, and every configuration appears in at least one pair. A pair names two different configurations, and no pair is declared twice.

The basis of each `rests_on` entry must fit the register:

| Basis | Requires |
| --- | --- |
| `verified` | The rule's verification is `verified` |
| `derived` | The rule's verification is `derived`, so the register records the derivation |
| `implementation` | A registered simulator tree with an implementation record of that rule; at evaluation, that tree is a tree of the capsule's runs |
| `secondary` | A secondary source of that rule |

A pending rule therefore enters a record only through a secondary source, an implementation record or a derived rule that depends on it.

A predicate is a pure function `f(values, parameters, analysis, tolerance)`. `values` maps each configuration name to the stored values of the record's measures by key, and `parameters` maps each configuration name to the resolved parameter values. A predicate returns `True` or `False`. A residual function returns a mapping with `residual` and `status`.

### Applicability conditions

A condition reads one of two kinds of evidence: an input measure of the tested mechanism, or declared configuration. For the PRAC family the inputs are the stimulus through the address mapping, address mapping support, ACT-row containment and ordered ACT input to a bank. A condition never reads a mechanism output: alerts, crossings, targets, recoveries, episodes, storms or anything derived from them. Workload-level bank exclusivity is reported as a fact and is never an applicability condition.

Each condition declares its observation scope: a resource and an interval (`whole_run`, `stimulus` or `[start, end)` in controller cycles). The record loader rejects a condition that reads a measure whose role is `output`, one that reads bank exclusivity, and one whose resource is named through a mechanism output. It also rejects one whose interval differs from the window of the measure it reads. The resource check is a match against output definition names and output vocabulary; a scope written to evade it is not detected. A condition evaluates to `true`, `false` or `unknown`. A read field that is absent, or an input whose status is `inconclusive`, is never taken as `true`.

## Parameter resolution

A parameter name must be a registered parameter. A binding resolves to the one register binding whose tree, experiment and configuration match the run. No binding, or more than one, is an error and never a fallback.

## Evaluation order

`dramdpnd atlas check RECORD --capsule NAME` evaluates in this order. The first step that fails decides the result.

1. Capsule and evidence, before any other input is read. An `INVALID` capsule gives `not_supported`, reason `capsule_invalid`. Documentation status does not stop an evaluation and is reported. A configuration with no run in the capsule gives `run_absent`. The evaluation selects exactly one run per experiment and configuration; more than one gives `run_ambiguous`, since repeated runs are not aggregated. An implementation basis whose tree is not a tree of the capsule's runs gives `source_mismatch`. All three are `not_supported`.
2. Registration. A `prospective` record is checked against its stored snapshot, below, and any failure demotes it to `retrospective` with the reasons. A `retrospective` record is evaluated from the stored evidence and definition identities. Its snapshot is recomputed only to report changes since registration, and an input that cannot be read, such as a removed executable, is reported and does not stop the evaluation.
3. Definitions. For each measure, the component hashes its comparison definition uses (parsers, timing rule, episode and measure definitions) must equal, in the capsule's `definitions.components`, the hashes the current definitions give; this applies to single-run and cross-run records alike, and a measure with no comparison definition cannot be checked. For each measure and run, the capsule must hold exactly one output of that definition with the record's instance parameters, and its version and hash must equal those the current definition gives. A difference gives `not_supported`, reason `definition_mismatch`.
4. Capability. A required measure that is `not_modeled` gives `not_supported`, reason `capability_absent`.
5. Pairs. Each declared pair is looked up by the identities of the runs selected in step 1. A capsule pair that joins other runs does not count, and a missing one gives `not_supported`, reason `pair_absent`. For each measure the record reads, the pair's stored per-measure validity is required. Its version hash, component hashes and measurement equivalence hash must equal the current comparison definitions, otherwise the result is `definition_mismatch`; a measure with no comparison definition gives `comparison_unavailable`. A measure whose stored claim level is not `controlled` gives `inconclusive`, reason `pair_measure_not_controlled`, with the fields that blocked it. A stored `controlled` level counts only if every field in the measure's `depends_on` is `satisfied` in the stored contract; `observation_equivalence` is read from the measure's own stored assessment over the event kinds it observes. A contradiction gives the same result. The comparison fields required are therefore those the selected measures depend on ([measures](measures.md)), whatever the record declares; a field no selected measure depends on does not block. A field the record adds in `pairs.depends_on` that is not `satisfied` gives `inconclusive`, reason `pair_field_not_satisfied`.
6. Applicability. `false` gives `not_supported`, reason `applicability_false`. `unknown` or an `inconclusive` input gives `inconclusive`.
7. Parameters. A record that uses G under the tREFI default is marked `exploratory`.
8. Predicate. A required measure that is `inconclusive` gives `inconclusive`, reason `measure_inconclusive`. Otherwise a non-diagnostic record gives `satisfied_in_scope` or `violated_in_run`. A diagnostic record gives a residual and its status, and no verdict.
9. Classification, computed in step 1 from the register at evaluation time.

The output records:

- the verdict or residual and its reason;
- `expectation_class` with its reasons, the assumed answers with their bases, and every `jedec` rule in the closure with its verification;
- `registration` and its notes, the `exploratory` flag, the claim level and `confirmatory`;
- the stated limitations;
- the snapshot hashes at registration and at evaluation, the capsule manifest hash, the documentation status and the annotation hash;
- the register at capsule time and at evaluation time, and the rules whose versions changed between them.

The claim level is `exploratory` when the evaluation is exploratory or any run's native evidence was unavailable, and `controlled` otherwise. The runner never assigns `candidate_finding`, which requires the candidate-finding gate of the [comparison contract](comparison-contract.md). An evaluation is `confirmatory` only when it is prospective after verification, controlled, and gives `satisfied_in_scope` or `violated_in_run`. Summaries count verdicts separately within four tiers (confirmatory, retrospective, exploratory and diagnostic), and `inconclusive` and `not_supported` are never counted with `satisfied_in_scope`.

## Expectation classes

`expectation_class` takes one of three values. `diagnostic` is declared by the record. The runner computes the other two from the register at evaluation time, so a later register change takes effect without a code change.

Let T be the set of registered simulator trees whose runs the capsule contains, matched by revision. For each `rests_on` entry, the closure is the cited rule and every rule it reaches over `depends_on`. The record is `implementation_consistency` if any of these holds:

- an entry's basis is `implementation` and names a tree in T;
- a rule in a closure is a `controller_policy` verified against, or with a primary source in, a tree in T;
- a bound parameter's binding comes from a tree in T with provenance `pinned_source` or `run_output`;
- an entry's basis is `secondary` and that secondary source's `independent_of` relation does not establish independence of every tree in T;
- a run's simulator revision matches no registered tree, so independence from it cannot be established.

The runner reads `independent_of` by its first word. `independent: ...` establishes independence only of the trees it names. `dependent: ...` establishes dependence. Any other value, an empty one or an absent one is unknown. Dependence and an unknown relation both give `implementation_consistency`, each with its own reason.

Otherwise the record is `independent`, which is an analytical expectation whose bases do not rest on the tested trees. The reasons that decided the class are reported with it. An `experiment` rule verified against a tree in T does not change the class and is reported as the qualifier `input_established_through`. A rule's `verification` and its independence from T are different properties, and neither is inferred from the other.

`independent` is not a normative conformance assertion. For a `pending` rule, the output presents the assumed answer as assumed and pending, never as a fact.

## Registration

The registration snapshot is a SHA-256 over these elements:

- the record's canonical serialization, and its identity and version;
- the predicate module's source file;
- the canonical flattened configuration of each named experiment configuration;
- the stimulus hashes;
- the simulator revision and executable hash;
- the instance hash of every measure the record uses;
- per measure, the comparison measure, its specification hash and the component hashes it uses;
- the declared analysis parameters G and W;
- the register file's hash and version, and the version of every rule in the closures.

`dramdpnd atlas register RECORD` writes the snapshot beside the record and refuses to overwrite an existing one. `dramdpnd ARTIFACT --experiment EXPERIMENT/CONFIGURATION --registration SNAPSHOT` writes the snapshot's hash, record identity and record version into the run's metadata when the run starts.

A prospective record declares G; the tREFI default is exploratory and is never registered. A `prospective` record stays prospective only if each of these holds:

- the stored snapshot exists, matches its own SHA-256 and belongs to this record and version;
- the snapshot recomputed now equals the stored one;
- each run's metadata names that snapshot, record and version;
- each run's simulator revision, executable, configuration and stimuli match the snapshot;
- each run started after `registered_at`;
- no recorded run with the same canonical configuration and stimulus hashes started before `registered_at`.

Missing or unreadable registration evidence demotes the record. An evaluation that stops before the registration check reports the record as `retrospective`, since its registration was not verified.

### Trust boundary

The canonical configuration hash compares flattened text. It does not show that two configurations are semantically equivalent, and it does not show that a configuration was unseen before registration. Git commits, pushes, `registered_at` and run metadata are registration evidence written by the record's author. They catch accidental edits made after registration. They are not tamper-proof against an author who rewrites them.

## Test obligations

Synthetic capsules and records cover:

- a manifest with only identity and annotation fields, a malformed manifest, and each structural omission;
- a changed manifest, a moved capsule, a tampered, added or missing file, an unlisted instance, a changed run identity and an unknown format;
- annotations that complete the documentation without changing identity or evidence, and malformed annotations;
- absent native evidence as a limitation;
- a stored output read under an unexpected version or instance;
- a definition mismatch, a `not_modeled` input and an inconclusive pair field;
- a second run of one configuration, a pair that joins runs other than the selected ones, a self-comparison and a repeated pair;
- stale capsule-time components for a single-run and a cross-run record, and a component change after registration;
- a stored `controlled` level that contradicts a violated dependency;
- an instance hash or parameters of the wrong type, a configuration array, a registration list and a pair contract array;
- a secondary source with an established dependence, an unknown or empty relation, and an independence that does not name a tree in T;
- a record over several configurations without pairs, a partial pair declaration over a measure that is not controlled, a violated field no selected measure depends on, and stale stored pair validity;
- applicability that is `false`, `unknown` or `inconclusive`, and a condition that reads an output;
- the tREFI default for G, which is exploratory and never prospective, and a diagnostic record without a verdict;
- each classification route, the qualifier, a run on an unregistered tree, and each basis that does not fit the register;
- a snapshot change for each bound element;
- the prospective cases, including a missing, altered or foreign snapshot and a stopped evaluation;
- retrospective evaluation without the executable, and an invalid capsule reported before any snapshot input is read;
- the register at capsule time and at evaluation time;
- an unknown parameter and an ambiguous binding.
