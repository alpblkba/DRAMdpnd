# View model contract

Version: 0.3 (draft). These definitions remain provisional pending technical review.

A view model is one JSON document that holds everything a page about one capsule shows. Python builds it from a sealed [capsule](capsules.md), and a renderer draws it. The document contains stored values, the validity a [comparison contract](comparison-contract.md) gave them, and labels. It adds no measure, and building it computes no difference, ratio or statistic. A few episodes are recomputed from native evidence, and they are marked as such.

`scripts/view_model.py` builds and validates the document, and `scripts/reconstruction.py` recomputes the episodes. `workbench/src/model/` holds the matching TypeScript types and a decoder.

## Evidence boundaries

A view model generated from a sealed capsule is not itself a sealed capsule. Every part of the document belongs to one of four origins, and `origin` names it where a reader could confuse them.

| `origin` | Content | Covered by the capsule seal |
| --- | --- | --- |
| `sealed_observation` | Run identities, stored outputs, pair contracts, limitations and the register identity in the manifest | Yes |
| `author_annotation` | `annotations.json`, which a person writes beside the seal and may change | No |
| `generation_check` | The result of `capsule check`, recorded once when the document was made | No |
| `presentation_content` | Vocabulary, glossary, the renderer and the current rule register | No |

The register at capsule time and the current register keep separate identities. `differs_from_capsule_time` compares their SHA-256 values, and a page shows a difference. The current register never replaces the recorded one.

The check is a record with a time and a platform (operating system and architecture only). A page cannot repeat it, because a browser does not read the files on disk.

## Document

| Field | Content |
| --- | --- |
| `view_model_version` | The version of this contract. A reader refuses any other version and names both |
| `generated_at` | Time of generation, ISO 8601 with a UTC offset |
| `generator` | DRAMdpnd revision and whether the working tree differed from it |
| `sources` | Capsule identity and manifest SHA-256, both register identities, the content files with version and SHA-256, and the renderer bundle's SHA-256 values and state (`null` before a page is assembled) |
| `check` | The recorded capsule check: status, native verification per run, documentation, time and platform |
| `annotations` | The author's notes, or their absence |
| `runs` | Identity of each run, its input files and the settings the pairs changed |
| `comparisons` | One object per stored pair |
| `coverage` | Every pair of runs in the document and the stored pair that covers it, or none |
| `measures` | The outputs shown in detail, with their values in every run |
| `charts` | What a chart draws, as references to quantities |
| `episodes` | A few episodes per run, recomputed from native evidence, or `null` for a capsule without the stored classification they are chosen by |
| `omitted` | The sections this document leaves out, each with its reason. An empty list means that nothing is left out |
| `outputs` | Every stored output of every run with its status and reason, shown in detail or not |
| `statements` | Sentences with a kind |
| `expectations` | The message and command shown while no evaluation is rendered |
| `handoff` | Existing commands that inspect the same evidence, and the relative path of the run-level page when it exists |
| `vocabulary`, `glossary` | The content package |

An object has exactly the fields its definition names. An unknown field is an error, so a document cannot carry a value that no reader checks.

### Omitted sections

`omitted` describes an omission and never permits one. Whoever validates a document names a validation profile, and the profile alone decides what may be missing:

| Profile | Used for | Sections that may be left out |
| --- | --- | --- |
| `page` | A generated page | None |
| `terminal_report` | A report in the terminal, which does not read native evidence | `episodes`, when `omitted` states it |

An omission that is not stated is an error in every profile, and so is a statement about a section that is present. `episodes` is `null` without an entry in `omitted` only for a capsule without the stored classification, because such a capsule has no episodes to leave out. The renderer draws no document whose `omitted` is not empty.

## Quantity

A quantity is one number with its meaning. Its composite key has these parts: capsule manifest SHA-256, scope (`run`, `pair` or `capsule`), run identities, output key, instance SHA-256, field path inside the output, population and display transform. Two runs that computed an output under the same definition instance share the instance hash, and the run identities keep their keys apart. `id` is a readable form of the key.

`value` holds the stored number and `unit` its unit. An observed quantity has a value, a unit, a population, a displayed form, a provenance and a source. A duration also has `n`, the size of its population. A result with any other status has the value `null` and a reason. `null` never stands for zero.

A run setting is a quantity of kind `setting`. The sealed configuration stores it as text; the quantity holds the whole number that text spells, and its instance hash is `null`. When the [rule register](rules.md) binds the setting for the run's source tree, experiment and configuration, the two values are compared and a disagreement stops generation.

### Statistic labels

`min` is "Shortest", `median` "Median", `mean` "Mean", `max` "Longest" and `count` "Episodes". A statistic never takes another's label, even where their values are equal.

### Display

Cycles are the primary form and nanoseconds the secondary one. The conversion multiplies the stored cycles by the `tCK_ps` of the same output. It uses decimal arithmetic and rounds half to even at one decimal. An output that stores no `tCK_ps` has no nanosecond form, and `display.note` says so. `conversion` records the factor and its source. A renderer prints the displayed form and converts nothing.

## Reasons

`reason` accompanies every status except `observed`. It holds the engine's text and a `reason_class`:

| `reason_class` | Meaning |
| --- | --- |
| `capability_absent` | The simulator or its reader does not expose the event |
| `parameter_missing` | An analysis parameter was not supplied. No new simulation is needed, but the native evidence must be available |
| `evidence_insufficient` | Events were recorded and do not decide the value |
| `data_unavailable` | The evidence exists and is not on the generating machine |
| `not_applicable` | The question has no meaning in this scope |
| `unclassified` | No class is assigned to the engine's text, which is shown verbatim |

The mapping is an explicit table in `scripts/view_model.py`, keyed by output, status and text. A text that is not in the table is `unclassified`. Where the engine recorded no text, `engine_recorded` is `false` and the reason says that none was recorded.

## Provenance and parameter class

`provenance` says where a view model took a value: `sealed_capsule`, `reconstructed_native` (recomputed from native evidence at generation time) or `schematic` (a teaching drawing without a measured number). Quantities are always `sealed_capsule`. The `episodes` section and every item in it are `reconstructed_native`, and no document of this version contains `schematic`. The kind of evidence behind a number stays on the separate `evidence_class` axis, which is `null` where it is not known. This axis is separate from the provenance classes that the rule register gives a parameter binding.

`parameter_class` separates what a change of a parameter costs. `P0` parameters (the storm gap G, the window W and the warm-up) change by analysing recorded evidence again. `P1` parameters (the operations per alert R and the workload) need new runs.

## Comparison

A comparison is one stored pair. It carries the contract fields with basis, assessment, note and a short summary of the stored evidence, the intervention path, the known limitations verbatim and the validity of each measure.

Validity belongs to a measure within a pair. Each row holds the stored claim level and splits the conditions the measure depends on into three lists: `checked`, `declared` (stated by the author) and `blocking` (not satisfied). Text built from a row names declared conditions apart from checked ones. No comparison or document has a claim level of its own.

`inputs` compares the SHA-256 values of the input programs. `completed_work` compares the instructions each core retired. `accepted_requests` compares the requests the memory system accepted. They are separate objects, because one can be identical while another differs, and no sentence merges them.

`coverage` lists every pair of runs, including those without a stored pair. A view over more than two configurations takes the weakest claim level of its pairs, shows the blocking conditions of each, draws no mark that joins an uncovered pair and says that no comparison contract exists for it.

## Definitions

A definition's text appears only when the current definition has the component hash that the capsule records in `definitions.components`. Otherwise the text is `null` and the note reads "definition text unavailable for this version". The boundaries of a latency measure follow the same rule for the `abo_recovery` episode definition. Each boundary carries its relation (`observed` or `derived`) and whether its mapping is provisional ([episodes](episodes.md)).

## Reconstructed episodes

A capsule seals the results computed over all episodes and not the episodes themselves. The `episodes` section shows a few of them. `episodes.run_abo_recovery` recomputes them from the run's native evidence when the document is made, so they lie outside the capsule seal. The section and each episode, boundary, overlap and command carry `provenance = reconstructed_native`, and a page labels them "Recomputed, not sealed".

### Conditions

Each run has one state:

| `state` | Meaning |
| --- | --- |
| `available` | The capsule check verified the run's native evidence, and every current definition has the component hash that the capsule records in `definitions.components` |
| `data_unavailable` | The native evidence is not on the generating machine |
| `definition_mismatch` | At least one definition hash differs. `differing_definitions` names each one |

A run in one of the last two states shows no episode. One differing definition is enough, whether or not the episode definition depends on it. The recomputed classification must also equal the sealed one, episode by episode. A difference stops generation, because it would mean that the native evidence and the capsule disagree.

### Choice of episodes

The choice reads one sealed result, `recovery_classification.derived_end`, and no latency. For each run it takes the first three episodes by index that the result lists as clean, and the first three by index that it covers and does not list as clean. The classification covers complete episodes with an unambiguous back-off start. `rule` holds this text, and a page shows it. The chosen episodes are examples and no sample of the run.

The classification looks at the interval from `backoff_start` to `derived_end`. An episode is shown from its alert to the later of `derived_end` and `delay_end`, so a clean episode can also show an overlap outside the classified interval.

Validation checks both groups, their order and their number against this rule. The clean group follows from the sealed list. No sealed output states which episodes the classification covers, so that set comes from the recomputation. Generating a document recomputes each run once, and the check uses the result of that recomputation and no value of the document.

### Durations

Each duration behind a derived boundary or a busy interval is listed per run in `durations`. `name` is the identity of its parameter in the rule register. Three statements about it stay apart:

| Fields | Statement |
| --- | --- |
| `cycles`, `evidence_class`, `source`, `printed_by_run` | The value derived from the configuration recorded with the run. The sealed configuration must give the same value. `printed_by_run` holds the value the run printed, or `null` when it printed none. A printed value that differs stops generation |
| `register_binding` | The register's binding of the parameter, with its value, unit and source tree, or `null`. `note` then says that the register holds none |
| `rule` | The rule that the register gives for the parameter and the verification of that rule |

A binding is found by parameter, source tree, experiment, configuration and unit. A binding that differs from the derived value is an error. A matching binding says that the register and the configuration agree. It does not say that the value was checked against the DDR5 standard, which only `rule` reports.

The register states these parameters in `nCK` and an episode counts controller cycles. The measures already convert controller cycles with the tCK of the timing preset ([clock domains](../measurements.md#clock-domains)), which treats the two as the same clock for the source trees named there. This contract relies on that equivalence and adds no other conversion. A parameter in another unit counts as not bound.

### Boundaries

Boundary names, relations and wording come from the `abo_recovery` definition ([episodes](episodes.md#boundaries-of-abo_recovery)). A boundary has a lane: its rank, or the whole channel for a boundary of the channel. `cycle` is a position in the native trace and not a duration, so it has no nanosecond form.

`command` names a row of the episode's command table, and `command_link` says how the two belong together:

| `command_link` | Meaning | Boundaries |
| --- | --- | --- |
| `issue` | The boundary is placed at the issue of the command | `backoff_start` (provisional mapping), `rfm_issue` |
| `same_cycle` | The boundary is a recorded state transition, and the trace holds the command at the same cycle | `backoff_end`, `delay_end` |
| `computed_from` | The boundary is the cycle of an `RFMab` plus `tRFM` | `derived_end`, `derived_end_rank` |

`alert` and `recovery_start` are mechanism events without a command, so both fields are `null`.

### Overlaps

An overlap is a busy interval that intersects the episode: `REFab` from its issue for tRFC, or an `RFMab` that does not belong to the episode from its issue for tRFM. Intervals are half-open. The relation is always `associated`. It says that two things overlap in time and states no direction of influence, so a page draws a band labelled "overlaps" and no arrow. An interval can start before the episode or end after it; `command` is `null` when its command lies before the alert.

### Commands

`commands.rows` holds the trace records from the first to the last cycle of the episode, each with its trace file and line. The table holds at most 100 rows and never leaves out a linked command. `total` counts all records in the interval. The value `all` in an address stands for a level that the command does not name.

## Statements

`kind` is `background`, `observation`, `derived`, `interpretation` or `limitation`. This version emits only `limitation`, with the capsule's text verbatim and the runs it limits.

## Content package

`content/vocabulary.toml` holds one entry per axis and value: technical label, plain label and explanation. `content/glossary.toml` holds the terms. Both carry a version, and every entry has a `review` state, `draft` or `reviewed`. A page marks a draft.

A glossary term that describes DDR5 behaviour names its register rules. Their verification is read from the current register at generation time. For a `pending` rule the definition says that it comes from published descriptions and has not been checked against the DDR5 standard.

## Validation

Validation has two layers. Both report every problem they find, and an invalid document is not written.

Document validation checks what the document shows on its own: structure, references between its parts and the invariants below. Capsule binding checks the document against the capsule it cites: every sealed value, status, reason and exclusion, the pair contracts, the limitations, the register at capsule time and every source reference. A generated page passes both. A document that cites no capsule on disk, such as a test fixture, can pass only the first. No field turns binding off. The binding layer receives the capsule check, the recomputation and the profile from its caller and takes none of them from the document.

The TypeScript decoder checks structure and references, not the scientific invariants. Shared fixtures in `tests/fixtures/view-model/` hold both sides to the same decision.

| Invariant | Layer |
| --- | --- |
| The version is this contract's version | Document, decoder |
| Every object has exactly its fields, with known values on every axis | Document, decoder |
| References inside the document resolve and identities are unique | Document, decoder |
| An observed quantity is complete; any other status has a `null` value and a reason | Document |
| A quantity's `id` follows from its composite key | Document |
| A ratio carries its denominator | Document |
| A schematic item carries no measured number | Document |
| Every label term is in the glossary, and every emitted value is in the vocabulary | Document |
| A measure or chart states exactly the validity of its stored pairs, and the weakest where it covers several | Document |
| Checked, declared and blocking conditions partition the dependencies, and a declared condition is never listed as checked | Document |
| A document leaves out only what its profile allows, and `omitted` states it | Document |
| Coverage lists every pair of runs, and an uncovered pair is stated | Document |
| Input programs and completed work are never merged into one statement | Document |
| Every reconstructed item is marked `reconstructed_native`; a run shows episodes exactly when its state is `available` | Document |
| A linked command fits its boundary: the same cycle, or a stated duration earlier for a derived boundary | Document |
| A duration equals its register binding and the printed value, and a missing binding is stated | Document |
| An overlap is `associated`, has a stated duration and intersects its episode | Document |
| Origins are correct, and a register difference is stated | Document |
| An `associated` relation is not worded as a cause | Document |
| No field is named score, rating, grade or health | Document |
| No string holds an absolute path, a home directory, a user or host name, or private records | Document |
| Sealed values, statuses, reasons, pair contracts and limitations equal the capsule | Binding |
| Every source reference resolves | Binding |
| The state of each run follows from the native verification and the definition hashes, and the chosen episodes follow from the sealed classification | Binding |
| The recorded check and the current register are the ones used to make the document | Binding |
| Each duration agrees in the recomputation, the register and the document | Binding |
| A derived end lies `tRFM` after its `RFMab`, a refresh interval lasts `tRFC` and another `RFMab` interval lasts `tRFM` | Binding |
| Every reconstructed episode equals the recomputed one | Binding |
| Every command row equals the native trace line it cites | Binding |

## Versioning

A change that adds, removes or reinterprets a field increments the version, and a renderer supports exactly one version. Pages are generated files. A page made under an older version is made again from its capsule and not converted.
