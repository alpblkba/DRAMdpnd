# Mechanism module

Version: 0.3 (draft)

A mechanism module supplies the semantics of layer 6 of the [behavior model](behavior-model.md) for one family of mechanisms. It is not the platform's data model. The first module covers the PRAC family: PRAC with ABO, TB-RFM, QPRAC and Chronus.

## What a module declares

| Declaration | Content |
| --- | --- |
| Scope | Mechanisms covered, artifact trees and revisions |
| State variables | Name, type, resource scope, and whether the simulator exposes them |
| Events | Name, fields, and for each tree the source and relation kind |
| Trigger predicate | The condition a row must meet to require action, its counting rule and its rule source |
| Mitigation semantics | What a mitigation targets, which victims it refreshes and which counters it resets |
| Episode types | Types beyond the common ones, with scope (see [episodes](episodes.md)) |
| Deadlines | `detection_deadline` and `mitigation_deadline` with value, unit, configuration dependence and source class |
| Early tolerance | How far before a reference trigger a detection may occur and still match |
| Matching policy | `one_to_one_earliest` unless another policy is justified from the mechanism's semantics |
| Outcome point | When a detection's outcome is decided, for completed-case measures |
| Invariants | Executable checks on the module's events |
| Known differences | Every place where the tree's behavior is known to differ from the rule source |

Rule sources are JEDEC clauses or paper sections, cited precisely. A rule is never taken from a simulator's specification file. A simulator's behavior enters only as an implementation record or a `controller_policy` rule in the [rule register](rules.md). A rule that cannot be sourced is registered as `pending`, not filled in.

### Event sources

An event can come from a debug log, a read-only getter, or an instrumentation patch under the [Controlled Instrumentation Exception](instrumentation.md). A parsed debug log is an observed source, but its format is not a stable interface. The parser therefore pins the tree revision and fails on unknown lines rather than skipping them.

If no source exists for an event in a tree, the capability is `absent` and measures that need it report `not_modeled`.

## PRAC family

### Events

| Event | Meaning |
| --- | --- |
| `counter_update` | A row's activation counter changes |
| `threshold_crossing` | A row's counter reaches the alert threshold; the mechanism's detection |
| `alert` | The device asserts the alert |
| `backoff_start`, `backoff_end` | The controller's back-off interval |
| `delay_end` | The end of the mechanism's post-recovery delay, where it has one |
| `mitigation_target` | The row a mitigation acts on |
| `counter_reset` | A row's counter is reset |

### Source notes for PRACLeak

The PRACLeak tree at `c4809a8` implements the PRAC family as follows. Each statement is an implementation record of a registered rule, with its locator in the register. None of them is a rule source.

- Counting: `rule:prac.counter.counted_event`, `rule:prac.counter.update_point` and `rule:prac.counter.initialization`. Counters are per bank, increment at the issue cycle of an `ACT`, and are changed only by `ACT`, `RFMab` and `RFMsb`.
- Trigger and alert: `rule:prac.alert.threshold` and `rule:prac.alert.assertion`. A row is critical when its counter is at or above `abo_threshold` (default 512).
- Recovery: `rule:prac.abo.act_window`, `rule:prac.abo.recovery_sequence`, `rule:prac.abo.rfm_per_abo` and `rule:prac.abo.post_recovery_delay`, with the controller policies `rule:pracleak.recovery_queue`, `rule:pracleak.head_of_line`, `rule:pracleak.delay_counting` and `rule:pracleak.realert_remaining_critical`.
- Refresh during recovery: `rule:prac.abo.refresh_ordering` and `rule:pracleak.pending_refab_issue`. Whether the JESD79-5 standard (revision to be confirmed) allows a refresh between the alert and the first RFM is an open rule-source question, not a defect of the artifact.
- Mitigation: `rule:prac.rfm.target_selection`, `rule:prac.rfm.counter_effect` and `rule:prac.rfm.victim_refresh`. The selected row is the `mitigation_target`. The tree does not represent victim refreshes.
- Timing: `rule:prac.timing.core_modifications`, `rule:ddr5.rfm.duration_and_spacing`, `rule:ddr5.refresh.timing` and `rule:ddr5.timing.rounding`. The bindings for E1 are register parameters, and `rules check` compares them with the values `scripts/episodes.py` derives.
- With debugging enabled, the plugin prints counter updates, mitigation targets and state transitions with its own cycle count. These lines are the phase 1 source for mechanism events in this tree.

Two consequences follow for the module. First, the artifact counts at `ACT` issue. If the rule source counts at a different point, such as precharge, the artifact detects before the reference trigger, and the early tolerance (`rule:dramdpnd.prac.early_tolerance`) must allow it. Otherwise early detections would be counted as misses. Second, mitigation semantics in this tree are "reset the largest counter in each addressed bank", whether or not that row reached the threshold. The victim set refreshed by that mitigation must come from the rule source, not from the artifact.

### Back-off mapping for PRACLeak (provisional)

This mapping was set on 2026-12-10 as a provisional modeling decision. Each rule is a named constant in `scripts/episodes.py` and stays provisional until a rule source replaces it.

- `backoff_start` is the first `PREA` command issued for the ABO, attributed by order within the `abo_recovery` episode. The controller enqueues one `PREA` per rank once the recovery start is within `nRP + 5` cycles (`prac_dram_controller.cpp:169-175`), and the issued `PREA` is the first observed command of the service stop. The scheduler may refuse requests earlier, because a request must fit before the recovery start (`prac_dram_controller.cpp:277`). That refusal is not observable without instrumentation. A `PREA` issued before the recovery setup point (recovery start minus `nRP` minus 5) cannot be a recovery `PREA`, so such an episode's back-off start is marked ambiguous and the episode is excluded from recovery latency and counted. A refresh `PREA` at or after that point would still be taken as the back-off start.
- `backoff_end` is the transition from `RECOVERY` to `DELAY` (`prac.cpp:148-154`), printed with the plugin's cycle. Normal service resumes there. The `DELAY` state only counts ACTs before the next alert is allowed (`rule:pracleak.delay_counting`), and `delay_end` is the transition from `DELAY` to `NORMAL`.
- `abo_recovery` starts at the alert. Recovery latency runs from `backoff_start` to each named end in [episodes](episodes.md). The quantity from the alert to the derived completion and to `delay_end` is reported separately as `alert_latency`, keyed `alert_to_derived_end` and `alert_to_delay_end`. Up to its version 0.3 that measure was named `alert_to_recovery_end`; the rename keeps no alias ([episodes](episodes.md)).

### Rule sources still needed

Every rule with `defined_by = "jedec"` in the register is `pending`, and `dramdpnd rules check --pending` lists them with the places that cite them. The QPRAC, Chronus and TB-RFM mechanisms have no registered rules yet: QPRAC's priority-queue insertion and proactive mitigation, Chronus's counter subarray update, dynamic back-off and counter width, and the TB-RFM window rule from the WMB paper.

### Deadlines

No deadline in this family has been sourced yet (`rule:prac.deadlines`). Until one is, detection and mitigation coverage report `not_modeled` for that mechanism, while the latency measures remain available. A mechanism whose sources define no bound is recorded as such.

## Invariants for the PRAC family

- Every `mitigation_target` has a `counter_reset` for the same row in the same cycle.
- At every `alert`, at least one row's counter is at or above the alert threshold. In PRACLeak a new alert can follow recovery without a new crossing, because rows the RFMs did not reset stay critical.
- No `RFMab` issued for ABO recovery precedes the recovery start.

These are checks on recorded events. A violation is reported as a conformance difference, not corrected.

For PRACLeak, `prac_events.invariants` implements the three checks. The PRAC debug log prints the targeted row of an RFM and its count, but not the reset itself (`prac.cpp:278-281`). The parser derives `mitigation_target` and `counter_reset` from that one line, so the first invariant as written holds by construction. For PRACLeak it was restated on 2026-12-10: the row's next ACT after its `mitigation_target` reports count 1. This verifies a reset before the next ACT, not in the same cycle. Rows with no later ACT stay unverified and are counted. The second check rebuilds every row's counter from the `[ACT]` counts and the resets, and compares the highest counter at each alert with the threshold. The third check takes each `RFMab` issued between an alert and the transition from `PRE_RECOVERY` to `RECOVERY` as a violation. Each result is `violated`, `holds_on_observed_run` or `inconclusive`. A result that holds says nothing beyond the recorded run.

## Test obligations

- A debug-log parser fixture for each tree, including a line format it must reject.
- Fixtures for each invariant, with one passing and one failing case.
- A replay comparison on a short ACT sequence that crosses the threshold once, checked by hand.

## Open questions

- The early tolerance for the PRAC family, which depends on the counting rule in the JESD79-5 standard (revision to be confirmed). Open until the clause is read.
- Whether QPRAC's three copies need one module or one module with per-tree known differences. Recommendation: one module, per-tree differences listed.
