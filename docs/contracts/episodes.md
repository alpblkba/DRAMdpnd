# Episodes

Version: 0.1 (draft)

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
| `abo_recovery` | Alert or back-off start | Last mitigation issue plus tRFM; `recovery_end` recorded separately if the mechanism emits it | Declared by the mechanism | Commands, mechanism events |
| `periodic_rfm` | `RFMab` issue under TB-RFM | Issue plus tRFM | Rank | Commands, timing |
| `row_conflict` | A request to a row other than the open row | The new row's `ACT` | Bank | Commands, request link |
| `queue_saturation` | Buffer occupancy crosses a threshold | Occupancy falls below it | Controller | Queue observer; conditional in phase 1 |

`refresh`, `abo_recovery` and `periodic_rfm` are required for the seminar slice. `row_conflict` serves the Atlas. `queue_saturation` exists only if a queue observer passes its transparency test.

### Two recovery ends

Issuing the last mitigation command and the device finishing it are different instants. `abo_recovery` records both: the derived end (issue plus tRFM) and, when available, the mechanism's own `recovery_end` event. Every measure that uses recovery duration names which end it uses.

In PRACLeak (`c4809a8`) one ABO state machine serves the whole controller, and recovery enqueues `PREA` and `RFMab` for every rank of the channel. Its `abo_recovery` scope is therefore the channel. Each mechanism module declares the scope for its own tree.

## Matching episodes across runs

Command streams are not aligned after their first divergence, but episodes remain comparable by type: count, duration and affected-request distributions.

Semantic matching pairs two episodes of the same type whose start was triggered by the same row in the same scope. It is the default and makes no causal claim. The same row may have a different history and mechanism state in the two runs.

Causal attribution says that an episode in one run corresponds to an episode in the other because of a common cause. Equal ACT prefixes and equal counter state up to the start are supporting evidence for it, not proof. Queues, timing state and refresh counters are part of the state, and those two observations do not cover them. A causal claim states the evidence it rests on and stays at `claim_level: exploratory` unless that evidence is accepted in review.

## Invariants

- A non-censored episode's end time is not earlier than its start time.
- Every member event lies within the episode's interval and scope.
- No episode record exists without its definition version.

## Test obligations

- One fixture per phase 1 type with hand-computed start, end and members.
- Fixtures for right censoring and for an episode that starts during warm-up.
- A check that a comparison refuses episode tables computed under different definition versions.

## Open questions

- Whether `abo_recovery` should start at the alert or at the back-off start in mechanisms where the two differ. Open decision per mechanism. Recommendation: alert, with back-off start kept as a member event.
- The `queue_saturation` threshold and whether it is a fraction or an absolute size.
