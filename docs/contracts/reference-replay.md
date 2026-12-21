# Reference replay

Version: 0.1 (draft)

toyDRAM is a separate repository. In phase 1 it is a reference replay model, not a full simulator. It reads the command stream a run actually issued and computes the architectural state that stream implies under a cited rule set. It produces no alternative behavior, so it reports consistency and conformance rather than what another design would have done.

| | Replay model | Simulation backend |
| --- | --- | --- |
| Input | Realized command stream | Workload or requests |
| Output | Expected architectural state | A new command stream and service behavior |
| Scheduler | Not needed | Needed |
| Use | State derivation and conformance | Independent architectural experiments |
| When | Phase 1 | Later |

## What the replay derives

In phase 1 the replay derives bank state and open rows, and PRAC activation counters with their trigger instances. Timing checks follow if time allows, and they are the first part cut if the schedule slips. Every derived value is a layer 5 event with relation kind `derived`, and it names the rule and version that produced it.

## Rule provenance

Every rule carries its source. The JESD79-5 standard (revision to be confirmed) supplies device, protocol, timing, PRAC counter and ABO rules. Papers supply mechanism-specific algorithms: QPRAC's priority-based service queue and proactive mitigation, Chronus's counter subarray and dynamic back-off, and the WMB paper's TB-RFM window. Paper specifications are less precise than JEDEC, and every point they leave open is recorded as an open question.

Rules are never taken from Ramulator's specification files, or the model would copy the simulator's errors. Ramulator 2.1's PRAC implementation enters comparisons as a second implementation, not as ground truth.

## Conformance comparison

A replay comparison is a comparison of the class "same tree, model and implementation" (see [comparison contract](comparison-contract.md)). It reports the first command at which the artifact's mechanism events and the replay's derived state disagree, and the state of both at that point.

A systematic difference, such as a counter updated at a different command, is reported once as a known difference with its source location. It is then accounted for in matching, through the module's early tolerance, instead of being reported again at every occurrence. A conformance difference is a `candidate_finding` at most. It is not reported as a bug in the artifact until it has been reviewed against the rule source.

## Invariants

- The replay consumes only recorded commands and the resolved configuration, never the artifact's mechanism events.
- Every derived value names a rule that has a source.

## Test obligations

- A hand-written command sequence per rule with expected state, independent of any simulator run.
- A replay of a recorded PRACLeak run in which the first threshold crossing is checked against the debug log by hand.

## Open questions

- Access to the JESD79-5 revision that defines PRAC. If it cannot be obtained, the PRAC rules come from the papers' explicit definitions and are labeled with that source.
