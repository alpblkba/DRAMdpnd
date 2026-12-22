# Episodes

Version: 0.3 (draft)

An episode is a unit of architectural behavior with a start condition, an end condition, a resource scope and member events. Episodes sit between raw events and distributions. They keep comparison possible after two command streams diverge. An episode is a derived table computed from the behavior model, not a separate subsystem.

## Episode definition

Each episode type is a versioned definition with these fields:

| Field | Content |
| --- | --- |
| `type`, `version` | Name and definition version |
| `start` | The event or timing rule that opens an episode, with its rule source |
| `end` | The event or timing rule that closes it, with its rule source |
| `scope` | Rank, bank or row, plus how the scope is read from the start event |
| `members` | Event kinds that belong to an open episode, with the relation kind of membership |
| `measures` | Duration, affected requests, commands in scope |
| `observation` | The capability declarations the definition requires |

Both sides of a comparison use the same definition version, or measurement equivalence is violated. Episode definitions are where hidden assumptions enter. Each one is an explicit, versioned record.

## Episode records

An episode record carries its type and version, scope, start event ID and time, end event ID or rule and time, censoring state and member event IDs. Episodes of different types may overlap, and two episodes of the same type may overlap when their scopes differ.

An episode belongs to the observation window in which it starts. Episodes that start during warm-up are excluded and counted.

## Censoring

| Censoring | Meaning |
| --- | --- |
| `none` | Start and end were observed |
| `right` | The run ended before the end condition held |
| `left` | The episode started before observation began |
| `both` | Neither boundary was observed |

A censored episode's duration is not computed as if it were complete. Its count is reported separately. If a duration distribution must include censored episodes, it uses a censoring-aware estimator such as Kaplan-Meier and says so.

In Ramulator, observation starts at cycle 0 of the simulated system, so left censoring arises only when an episode overlaps the start of a declared observation window.

## Phase 1 episode types

| Type | Start | End | Scope | Requires |
| --- | --- | --- | --- | --- |
| `refresh` | `REFab` issue | Issue plus tRFC from the timing table | Rank | Commands, timing |
| `abo_recovery` | Alert | The boundaries below | Declared by the mechanism | Commands, mechanism events |
| `abo_delay` | `backoff_end` | `delay_end` | Declared by the mechanism | Commands, mechanism events |
| `periodic_rfm` | `RFMab` issue under TB-RFM | Issue plus tRFM | Rank | Commands, timing |
| `row_conflict` | A request to a row other than the open row | The new row's `ACT` | Bank | Commands, request link |
| `queue_saturation` | Buffer occupancy crosses a threshold | Occupancy falls below it | Controller | Queue observer; conditional in phase 1 |

`refresh`, `abo_recovery` and `periodic_rfm` are required for the seminar slice. `row_conflict` serves the Atlas. `queue_saturation` exists only if a queue observer passes its transparency test.

### Boundaries of `abo_recovery`

Issuing a mitigation command, the device finishing it and the mechanism changing state are different instants. `abo_recovery` (version 0.4 in `scripts/episodes.py`) records each boundary with its source and relation kind.

| Boundary | Source | Relation kind |
| --- | --- | --- |
| `alert` | Debug log | observed |
| `recovery_start` | Transition from `PRE_RECOVERY` to `RECOVERY`, at the plugin clock (`rule:pracleak.recovery_prea_lead`) | observed |
| `backoff_start` | First `PREA` command of the episode; the mapping is provisional ([mechanism module](mechanism-module.md)) | observed |
| RFM issue | Command trace | observed |
| `derived_end`, per channel | The channel's last recovery `RFMab` plus nRFM | derived |
| `derived_end_rank`, per rank | The rank's last recovery `RFMab` plus nRFM | derived |
| `backoff_end` | Transition from `RECOVERY` to `DELAY` | observed |
| `delay_end` | Transition from `DELAY` to `NORMAL` | observed |

Derived completion is computed from the timing table and is never presented as an observed completion. Every duration measure names its pair of boundaries and its scope, rank or channel ([measures](measures.md)).

In PRACLeak (`c4809a8`) one ABO state machine serves the whole controller, and recovery enqueues `PREA` and `RFMab` for every rank of the channel. Its `abo_recovery` scope is therefore the channel. Each mechanism module declares the scope for its own tree.

#### Migration from `recovery_end`

Up to `abo_recovery` 0.2, the boundary `recovery_end` was the mechanism's own end of recovery. In PRACLeak it was the transition from `DELAY` to `NORMAL`, and outputs reported it as `mechanism_end`. That boundary included the `DELAY` phase, whose length depends on the workload's ACTs. Version 0.3 deprecates `recovery_end`. New outputs emit `backoff_end` and `delay_end`, and `recovery_end` is not an alias of either. Outputs computed under 0.2 keep their definition version and are not reinterpreted. Measurement equivalence compares definition hashes, so a comparison between a 0.2 and a 0.3 result is not equivalent.

#### Renames before stored outputs

These renames have no aliases. No output computed under the old names is stored. A capsule refuses a stored output whose definition version it does not expect, so an output under an old name or version is refused, never reinterpreted.

| Old | New | Version |
| --- | --- | --- |
| Measure `alert_to_recovery_end`, values keyed `derived_end` and `delay_end` | Measure `alert_latency`, values keyed `alert_to_derived_end` and `alert_to_delay_end` | 0.3 to 0.4 |
| `abo_recovery` boundary table without `recovery_start` | `recovery_start` added as a named boundary | 0.3 to 0.4 |
| Function `recovery_ends` in `scripts/episodes.py` | `recovery_latency_ends` | not a versioned definition |
| Refresh class keys `alert_to_recovery_end.<end>` in `scripts/abo_analysis.py` | `alert_latency.alert_to_<end>` | not a versioned definition |

### `abo_delay`

`abo_delay` covers the mechanism's post-recovery delay. It starts at `backoff_end` and ends at `delay_end`. Its scope in PRACLeak is the channel, and its members are the `ACT` commands issued after `backoff_end` up to and including `delay_end`, to any rank or bank (`rule:pracleak.delay_counting`). Its measures are the ACT count and the elapsed cycles. An `abo_recovery` episode without both boundaries gives a right-censored `abo_delay` episode.

## Storms

A storm is an analysis definition, `abo_storm` version 1 (`rule:analysis.abo_storm`). It is neither a mechanism concept nor a normative one. A storm is a maximal run of consecutive `abo_recovery` episodes whose alert gaps are below a declared threshold G, in controller cycles. A caller may supply G. Otherwise G is tREFI, an exploratory default, and the output records which of the two applies (`G_basis`: `explicit` or `default_tREFI`). Fixing G before a run is registered is the expectation layer's task, not this definition's. The refresh periodicity analysis groups episodes by this same segmentation, with the same G, so the project has one storm grouping.

The output reports the range of G over which the segmentation stays unchanged: from the largest within-storm gap plus one to the smallest between-storm gap. The gap distribution is separated when the segmentation has both within-storm and between-storm gaps and the smallest between-storm gap is at least four times the lower end of that range. Otherwise storm-based results are `inconclusive`. The output also lists every range of G that would give a separated segmentation, and that list is empty when no G separates the gaps. The factor of four is a provisional analysis heuristic, so that G can move by a factor of two in either direction without changing the segmentation.

A storm that contains a censored episode, or whose last alert lies less than G before the run's end cycle, is right-censored. A further alert could still join it. Right-censored storms are excluded from per-storm measures and counted.

## Matching episodes across runs

Command streams are not aligned after their first divergence, but episodes remain comparable by type: count, duration and affected-request distributions.

Semantic matching pairs two episodes of the same type whose start was triggered by the same row in the same scope. It is the default and makes no causal claim. The same row may have a different history and mechanism state in the two runs.

Causal attribution says that an episode in one run corresponds to an episode in the other because of a common cause. Equal ACT prefixes and equal counter state up to the start are supporting evidence for it, not proof. Queues, timing state and refresh counters are part of the state, and those two observations do not cover them. A causal claim states the evidence it rests on and stays at `claim_level: exploratory` unless that evidence is accepted in review.

## Invariants

- A non-censored episode's end time is not earlier than its start time.
- Every member event lies within the episode's interval and scope.
- No episode record exists without its definition version.

## Test obligations

- One fixture per phase 1 type with hand-computed start, end and members, including `abo_delay`.
- Storm fixtures for a gap equal to G, a right-censored storm and an inseparable gap distribution.
- Fixtures for right censoring and for an episode that starts during warm-up.
- A check that a comparison refuses episode tables computed under different definition versions.

## Open questions

- Whether `abo_recovery` should start at the alert or at the back-off start in mechanisms where the two differ. Open decision per mechanism. Recommendation: alert, with back-off start kept as a member event. The PRACLeak implementation adopts the recommendation provisionally.
- The separation factor of four in the storm definition.
- The `queue_saturation` threshold and whether it is a fraction or an absolute size.
