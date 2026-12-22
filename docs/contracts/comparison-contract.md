# Comparison contract

Version: 0.6 (draft)

Every comparison between two runs carries a comparison contract, and its validity is read from that contract. Running in the same tree, changing one variable or normalizing to a common baseline does not by itself make a comparison valid. Normalization changes scale. It does not remove a semantic difference.

The contract is part of the experiment capsule. It is filled before results are interpreted, partly by the user and partly by the engine.

## Fields

| Field | Defines | How it is filled |
| --- | --- | --- |
| `intervention` | What was deliberately changed | Declared by the user, checked against the configuration diff |
| `controlled_variables` | What was held constant | Computed from the configuration diff; every unexpected difference is flagged |
| `workload_equivalence` | Whether both runs did the same work | Stimulus hash, completed work and dropped stimuli compared |
| `observation_window` | Warm-up end and window length | Declared, then checked against the end of the window the windowed measures use, in both runs |
| `observation_equivalence` | Whether data was collected with the same semantics | Adapter and observer versions, capability declarations of the fields used |
| `measurement_equivalence` | Whether measures were computed by the same definitions | Version hashes of measure and episode definitions, deadline values and their sources |
| `termination_condition` | How each run ended | End condition and the state at the end, for both runs |
| `known_limitations` | Differences that cannot be controlled | Written by the user and the engine together |

A measure may declare the scope of its population, such as the requests of one core. For such a measure, `workload_equivalence` is assessed over that scope. It is satisfied when the scope's stimuli are identical, the scope's completed set is identical (the same stimuli completed), and every co-running source has an identical stimulus hash. The co-runners' completed work is reported as an outcome of the intervention, not as a precondition. In a closed-loop system their progress is part of what the intervention changes. Comparing completed sets by stimulus requires a verified stimulus mapping. Without one, the scoped field is `inconclusive`.

A timeout bounds execution and is not a simulation parameter. A run that reaches it is `INVALID`. The timeout is therefore kept in provenance and excluded from `controlled_variables`.

`observation_window` makes explicit what the measure specifications already require: a declared warm-up end and a window whose length can be compared. Its evidence lists each window kind a measure declares, with the measures that use it and the bounds of both runs. The windowed measures (`interruption` and the `abo_recovery` latencies) run from the warm-up end to `MemorySystem/memory_system_cycles`, so the field is checked against that end, and it is `inconclusive` when either run does not record it. Whole-run measures count every record and do not depend on the field. Request measures keep their own scope, the logged prefix of one core, which that core's scoped `workload_equivalence` assesses.

Completed work for workload equivalence means accepted requests per source and, for closed-loop frontends, retired instructions per core. For a frontend whose stimulus mapping is `zero_or_one`, the sets of dropped stimuli are compared as well. No adapter observes dropped stimuli yet, so `workload_equivalence` is `inconclusive` for such a frontend. For other frontends the dropped-stimulus comparison is `not_applicable`.

## Basis and assessment

Each field carries two independent values. `basis` says how the condition was established: `checked` when the engine verified it, `declared` when the user stated it, `unknown` when neither happened. `assessment` says what the result was: `satisfied`, `violated`, `inconclusive` or `not_applicable`.

`checked` does not imply `satisfied`, since a check can run and fail. A field with `basis: unknown` has `assessment: inconclusive` or `not_applicable`. Each field also records the evidence behind its values, such as the diff entries or the hashes that were compared.

## Validity per measure

Validity is computed for each measure, not for the comparison as a whole. Every [measure specification](measures.md) declares which contract fields it depends on.

A measure supports a controlled claim only if every field it depends on is `satisfied`. Fields with `basis: declared` are written next to the result as assumptions. If any dependent field is `violated`, `inconclusive` or `unknown`, the measure's result stays exploratory.

`observation_equivalence` and `measurement_equivalence` are also assessed for each measure, over what that measure uses. Observation equivalence covers the event kinds the measure reads: commands, mechanism events or request completions, each with its adapter and capability declaration. Measurement equivalence covers the hashes of the parsers, timing rules, episode definitions and measure definitions the measure uses. The comparison-level `observation_equivalence` field covers the command trace only.

A measure whose result is `not_modeled` or `inconclusive` in either run has no claim level. Its reasons name the run and the status. Claim levels qualify only results that are `observed` or `not_observed` in both runs.

For example, a latency comparison depends on workload equivalence. If workload equivalence is violated, the latency result is exploratory, while command alignment up to the first divergence, which does not depend on it, may still be controlled. A command-type distribution does depend on it, since proportions change when one run is cut off earlier.

## Claim levels

| Level | Meaning |
| --- | --- |
| `exploratory` | A pattern worth following, without the conditions for an architectural claim |
| `controlled` | Every contract field the measure depends on is satisfied |
| `candidate_finding` | A controlled result that contradicts, extends or is absent from a published claim, or that reveals a discrepancy in an artifact |

A candidate finding names the verification it still needs in its capsule. Promotion or rejection is a project decision, recorded with the verification that settled it. No claim states that a paper's result is wrong while it is a candidate. The comparison engine assigns only `exploratory` and `controlled`, never `candidate_finding`.

A candidate finding is gated by what it is about. A finding about conformance to a rule source requires every rule it rests on to be `verified` in the [rule register](rules.md). A finding about internal consistency, meaning that an artifact behaves differently from its own declared timing or selection rule, requires the implementation locator of that rule and nothing more.

## Deadlines in comparisons

A specification deadline is a mechanism's own bound, taken from its module. Evaluating a mechanism against its own specification deadline is a conformance measurement. A comparison deadline is one bound applied to both sides of a comparison. Comparing two mechanisms' coverage is a comparative measurement and uses a comparison deadline.

Coverage values computed under different deadlines are not equivalent. The deadline value and its source are part of measurement equivalence.

## Comparison levels

| Level | Key | Rule |
| --- | --- | --- |
| Command | Position in the command stream | Only up to the first divergence. For deterministic pairs with a common prefix, the engine reports the divergence instant and the mechanism state at that instant. |
| Request | Stimulus ID | Latency differences and their surrounding windows. Relations inside a window are associated. |
| Episode | Episode type, then semantic matching | Causal attribution needs additional evidence (see [episodes](episodes.md)). |
| Workload | Completed work and aggregate measures | Requires workload equivalence. |

Command-level equivalence and workload-level equivalence are different properties. Two controllers can finish the same work with different command orders. Every result states the level at which it was compared.

## Comparison classes

| Class | Example | Typical contract risk |
| --- | --- | --- |
| Same tree, one variable | ABO and TB-RFM in PRACLeak | Termination and workload equivalence |
| Same tree, model and implementation | PRAC plugin and the toyDRAM replay | Ambiguity in the rule source |
| Cross-tree, same mechanism | The three QPRAC copies | Timing and default differences |
| Cross-tree, different mechanism | ABO in PRACLeak and Chronus | Observation and measurement equivalence; results stay qualitative or are normalized to each run's own baseline with the semantic differences written down |
| Cross-backend | Ramulator and a later DRAMSys backend | Only measures declared equivalent across backends |

Results are not ranked across trees or mechanisms.

## Worked example: E1

E1 in PRACLeak ends when the observer core retires 2 million instructions. The probe and aggressor cores issue requests without waiting until then. ABO and TB-RFM runs last longer than the baseline, so the no-wait cores issue a different number of requests in each run. In the recorded E1 runs the aggressor core retired 1,523,841 instructions in the baseline and 1,523,975 with ABO.

Both runs end under the same rule, and both reach it, so `termination_condition` is satisfied. It records each no-wait core's state at the end as evidence. The different progress of the no-wait cores is assessed once, in `workload_equivalence`, since the completed work differs. The probe core, however, reaches its own instruction count in every run and logs the same 39,215 requests. Its latency measures are scoped to those requests: their `workload_equivalence` holds when the probe's stimuli and completed set are identical and every co-runner's stimulus hash is identical. The aggressor's different progress is reported as an outcome. The E1 numbers are recomputed in the new core as its first validation case.

## Invariants

- Every comparison result names its comparison level, class and claim level.
- A `controlled` result has no dependent field that is not `satisfied`.
- A field with `basis: unknown` is never `satisfied` or `violated`.

## Test obligations

- A configuration diff fixture in which an undeclared difference is flagged.
- A fixture pair with unequal termination that yields `workload_equivalence: violated`.
- A test that a latency measure is reported as exploratory when workload equivalence is violated, while an independent measure is not.
- A test that coverage comparisons under different deadlines fail measurement equivalence.

## Open questions

- How completed work is compared when two runs end mid-pass in the same open-loop trace. Recommendation: compare the common prefix of stimuli and report the remainder.
