# Measures

Version: 0.3 (draft)

A measure is comparable across runs only when its population, denominator, window and incomplete-observation rule are the same. Silently including or dropping observations cut by the end of a run changes tail values, and when two configurations run for different lengths that change looks like an architectural effect. This contract fixes those rules for phase 1. Changing any rule increments the measure's version.

## Common rules

The observation window runs from the warm-up end declared in the [comparison contract](comparison-contract.md) to the run's termination. An event or episode belongs to the window in which it starts. Items that start during warm-up are excluded and counted.

A measure may declare the scope of its population, such as the requests of one core. Its `workload_equivalence` dependency is then assessed over that scope, as the [comparison contract](comparison-contract.md) defines. The co-runners' completed work is reported as an outcome.

Whenever a rule excludes items, the excluded count is reported with the result, even when it is zero. Every ratio is reported with its denominator. A ratio with a zero denominator is `undefined`.

Distribution statistics use one convention in every implemented measure: quantile q of n ascending values is the value at 0-based index min(n - 1, floor(q * n)); the median is q = 0.5, so for even n it is the upper of the two middle values. A minimum, median, maximum or mean of an empty population is unavailable. It is `null` in JSON and `n/a` in text, never 0.

## Result status

Each measure result has one status.

| Status | Meaning | Value reported |
| --- | --- | --- |
| `observed` | The window was observed and the population is nonempty | Yes |
| `not_observed` | The window was fully observed and the event did not occur | Counts only; ratios are `undefined` |
| `inconclusive` | Observation is incomplete: a gap in the command stream, a sample minimum not reached, or an item that only a longer run could decide | No |
| `not_modeled` | A required layer, capability or model is absent from this backend or capsule | No |

`not_observed` is not zero risk. It holds only for this workload and this window. The user interface shows the four statuses differently, since an empty cell could mean any of them.

## Models a measure can depend on

A fault model declares the blast radius, the weight of each aggressor distance, the refresh assumption, N_RH and the mitigation semantics taken from the mechanism module. A service definition declares a request class, the latency endpoints, the bound L and, for availability, the slice length W and the fraction p. A threat model declares the attacker's position, what it observes and knows, the secret, the statistical test and the minimum sample count.

Each model is a versioned record. A measure whose model is missing reports `not_modeled`. A measure whose model is declared rather than checked writes the model as an assumption next to its result.

## Specifications

| Measure | Population and denominator | Window | Incomplete observation | Basis |
| --- | --- | --- | --- | --- |
| Activation exposure | Victims whose exposure increases at least once in the window; a distribution, not a ratio | Counting from cycle 0, reporting in the window | Intervals still open at the end are included with their observed values, marked open, and are lower bounds | Fault model |
| Detection latency | Trigger instances in the window, from the reference replay | Common | A trigger with no matched detection by the end is censored, excluded from the distribution and counted | Reference model and observation |
| Response latency | Detection events in the window | Common | No alert or back-off start before the end: censored, excluded and counted | Observation |
| Recovery latency | Back-off starts in the window | Common | No recovery end before the end: censored, excluded and counted | Observation and timing table |
| Response window ACTs | Trigger instances in the window | Common | No mitigation before the end: the value is a lower bound, excluded from the distribution; count and largest lower bound reported | Observation |
| Detection coverage | Trigger instances with enough follow-up time | Common, minus the tail | See below | Reference model; labeled by deadline source |
| Mitigation coverage | Detections with enough follow-up time | Common, minus the tail | See below | Observation |
| Protection coverage | Victims whose exposure increases at least once in the window | Common | See below | Fault model; `not_modeled` without N_RH |
| Interruption | Per resource, the intervals in which it cannot serve because of REF, RFM or back-off; denominator is the resource's window length | Common | Intervals cut by a window boundary are clipped | Timing table and observation |
| Deadline compliance | Requests of a service class arriving in the window | Common | A request pending at the end whose age already exceeds L is a violation; otherwise it is `inconclusive`, excluded and counted | Service definition and observation |
| Availability | Slices of length W | Window divided into slices | Slices without demand are excluded and counted; a slice containing an inconclusive request is excluded and counted; the last partial slice is dropped | Service definition and slice rule |
| Distinguishability | Attacker observations per secret value | The threat model's window | Below the declared sample minimum the result is `inconclusive` and no value is given | Threat model and statistics |

### Contract dependencies

Every comparative use depends on `intervention` and `controlled_variables`. The additional dependencies are:

| Measure | Also depends on | Implemented as |
| --- | --- | --- |
| Activation exposure, protection coverage | `workload_equivalence`, `observation_window`, `observation_equivalence`, `measurement_equivalence` | not implemented |
| Detection, response and recovery latency, response window ACTs | `observation_window`, `observation_equivalence`, `measurement_equivalence` | `alert_to_recovery_end`, `recovery_latency` |
| Detection and mitigation coverage | `observation_window`, `observation_equivalence`, `measurement_equivalence`, `termination_condition` | not implemented |
| Interruption | `observation_window`, `observation_equivalence` | `interruption` |
| Deadline compliance, availability | `workload_equivalence`, `observation_window`, `measurement_equivalence`, `termination_condition` | not implemented |
| Distinguishability | `workload_equivalence`, `observation_equivalence`, `measurement_equivalence` | not implemented |
| Command counts, command type distribution and resource counts over the whole run | `workload_equivalence`, `observation_equivalence`, `measurement_equivalence`, `termination_condition` | `command_counts`, `command_type_distribution`, `resource_counts` |
| Command alignment over the whole run | `observation_equivalence`, `measurement_equivalence` | `command_alignment` |
| Episode counts over the whole run | `workload_equivalence`, `observation_equivalence`, `measurement_equivalence`, `termination_condition` | `episode_counts` |
| Request latency and RFM overlap of one logged core | `workload_equivalence` over the core's scope, `observation_equivalence`, `measurement_equivalence`, `termination_condition` | `request_latency`, `rfm_overlap` |

Whole-run measures do not depend on `observation_window`, because they count every record of a run whatever warm-up is declared. A measure that depends on `observation_window` has no controlled result unless a warm-up end is declared and lies inside both runs. The window then runs from that cycle to the end of each run's command stream under the same rule. The two window lengths are reported, and they are required to be equal only where this table's notes say so.

For protection coverage, `observation_window` requires equal window lengths, since a longer window offers more opportunities to reach the threshold. Equal length is necessary and not sufficient: workload, initial state and fault model must also match.

## Activation exposure

`E_v(t)` is the weighted number of ACTs to rows within the blast radius of victim `v` since `v` was last refreshed. A mitigation refreshes the victims that the mechanism module's mitigation semantics name. Periodic refresh is ignored, because Ramulator does not model which rows a `REFab` refreshes. With the other assumptions fixed, ignoring a reduction in exposure bounds exposure from above. A result below threshold is conservative within the model, and a result at threshold may be a false alarm.

Exposure is a stress proxy under a disturbance model. Reaching N_RH is a model threshold, not an error or a failure.

## Trigger instances and matching

A trigger instance is a transition of the reference replay's trigger predicate for one row from false to true. For the PRAC family the predicate is a row counter at or above N_BO, under the counting rule the module cites. Further ACTs while the predicate holds create no new instance. The same row can produce several instances in a run, separated by resets.

Detections are matched to trigger instances one to one by default. A detection event is assigned to the earliest unmatched trigger instance of the same row whose matching interval contains it. The interval runs from the module's early tolerance before the trigger to the deadline after it, and the early tolerance is zero unless the module declares otherwise. One detection cannot satisfy two instances. A detection before its trigger has a negative detection latency, which is reported as a conformance difference. A module may declare another matching policy if one mechanism operation genuinely discharges several obligations, and the policy is part of measurement equivalence.

## Detection coverage

`C_det(D) = |{τ ∈ T : τ is matched within D}| / |T|`, where `T` contains the trigger instances in the window whose time plus `D` does not exceed the window end. `D` is the detection deadline.

Trigger instances in the last `D` of the window are excluded from both numerator and denominator, whatever their outcome, and counted. Including the detected ones while excluding the missed ones would inflate coverage.

## Mitigation coverage

`C_mit(M) = |{δ ∈ R : the row of δ is mitigated within M}| / |R|`, where `R` contains the detections in the window whose time plus `M` does not exceed the window end. `M` is the mitigation deadline. Detections in the last `M` are excluded from both sides and counted.

Without a mitigation deadline, the module declares an outcome point for each detection, such as the end of the recovery episode it triggered. Detections whose outcome point lies beyond the run end are excluded. This is a completed-case measure. It can favor a slow mechanism, whose slower outcomes are excluded more often, so it carries the label `completed_case` and remains exploratory.

## Protection coverage

The full name is window-bounded modeled protection coverage. The interface may show it as protection coverage.

`C_prot(W) = |{v ∈ V_W : max_{t ∈ W} E_v(t) < N_RH}| / |V_W|`, where `V_W` contains the victims whose exposure increases at least once in the window. A victim's exposure increases when a row within its blast radius is activated. The design document's wording, "victims that receive an ACT", is corrected here, since the aggressor receives the ACT.

The maximum over the window is used, not the value at the end. Reaching N_RH is a violation. Exposure carries over from warm-up. A victim whose interval is still open at the end and has not reached N_RH counts as protected within the window, and the number of open intervals is reported. A victim whose observation is incomplete is not counted as protected. It is `inconclusive`.

`|V_W|` is reported for both runs of a comparison, because a mechanism can change which rows receive ACTs.

## Deadlines and their sources

Detection and mitigation deadlines come from the mechanism module and depend on mechanism and configuration. Each deadline records its source, which determines how the result is read.

| Deadline source | Reading of the result |
| --- | --- |
| JEDEC specification | Specification-based evaluation |
| Paper specification | Mechanism-specific evaluation |
| User-defined | Service objective, not a specification guarantee |
| Unverified bound | Exploratory; no conformance result |
| No bound | Deadline-bounded coverage is not supported; the measure reports `not_modeled` |

A missing bound does not block a mechanism module. It only makes these measures unavailable. Finding that a source defines no bound is a valid result, and a bound is never invented to fill the gap.

## Deadline compliance and availability

Deadline compliance is not availability. Availability is computed only when the service definition contains a slice rule: a slice of length W provides correct service if at least a fraction p of the requests arriving in it meet L. W and p are written with every availability result.

Forwarded reads in PRACLeak keep the default `arrive` value. Their arrival time comes from the acceptance event (see [behavior model](behavior-model.md)).

## Distinguishability

Distinguishability holds only for the secret pair and threat model that were tested. The statistical test and the minimum sample count are declared before the runs. A difference between distributions is not by itself a confidentiality failure.

## Test obligations

- One fixture per measure with hand-computed values, including a zero-denominator case.
- A tail fixture in which a detected and a missed trigger both fall in the last `D` and are both excluded.
- A protection fixture with an open interval below threshold, one that reaches threshold, and one with an observation gap.
- A deadline compliance fixture with pending requests on both sides of L at the end.
- An availability fixture with an empty slice and a partial last slice.

## Open questions

- Distance weights for activation exposure, and whether Half-Double effects are modeled as a distance-2 weight. Open decision. Recommendation: unweighted distance 1 for phase 1, with the weights field present and recorded.
- Whether `V_W` should also contain victims whose exposure comes only from warm-up activations.
