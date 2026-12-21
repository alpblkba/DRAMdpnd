# Instrumentation

Version: 0.1 (draft)

DRAMdpnd runs every artifact in its original Ramulator 2.0 tree. Request identity cannot be observed without a small source change, so that rule is extended by a written exception rather than removed. This contract states the exception and the test that every instrumentation patch must pass.

## Controlled Instrumentation Exception

1. The original artifact implementations remain DRAMdpnd's authoritative execution targets.
2. Small, reviewable changes may be made to their source only for architectural observation, carrying request identity and collecting evidence.
3. Instrumentation must not change scheduling policies, command eligibility, timing parameters, address mapping, mitigation decisions or architectural results.
4. Each instrumentation patch is recorded separately, versioned, hashed and tested for observer transparency. The original and the instrumented implementations both remain independently runnable.
5. Instrumentation that fails the transparency test cannot be used as evidence for architectural findings.

The fault injection hook is outside this exception, because it changes behavior on purpose. It falls under a separate exception and is not part of phase 1.

## Patch record

| Field | Content |
| --- | --- |
| `patch_id`, `version` | Stable name and version |
| `target` | Repository, revision and tree path |
| `purpose` | `observation`, `identity` or `evidence` |
| `files` | Every file touched, including build files |
| `diff_sha256` | Hash of the exact diff applied |
| `transparency` | The configurations tested and the result for each |

A patch is applied by the runner at build time. The pinned original source is never edited in place, and the original binary is built from the untouched tree.

## Rules for observers

- An observer is read-only. `IControllerPlugin::update` receives a mutable `ReqBuffer::iterator&`, so read-only access is a discipline the review checks, not something the type enforces.
- An observer dereferences the iterator only when `request_found` is true.
- An observer registers no statistic whose name could collide with a native one, and its own statistics are excluded from transparency comparisons by an explicit list.
- An observer's position in the plugin list is part of the patch record. Plugins run in configured order, and an earlier plugin can modify the request an observer sees.

## Three-profile transparency test

| Profile | Content |
| --- | --- |
| A, original | Untouched tree, with the in-tree text trace recorder enabled |
| B, instrumented, observation off | Patch applied, observer output disabled |
| C, instrumented, observation on | Patch applied, observer enabled |

The in-tree trace recorder is enabled identically in all three profiles, since it is the instrument of comparison. A difference between A and B tests the effect of the source change. A difference between B and C tests the effect of the active observer.

The test passes for a configuration when all three profiles exit identically, produce the same command stream record by record, and produce identical native statistics apart from the listed observer statistics. Longer host wall time is acceptable. Any change in simulated architectural behavior is not.

A pass is evidence for the tested configurations only, not a proof for every configuration. The tested set contains at least the ordinary workload and every configuration used by a capsule that cites the patch. The test is repeated whenever the patch, the tree revision, the compiler or the execution image changes.

## Test obligations

- A harness that builds the three profiles from one pinned revision and one patch.
- A comparison that reports the first differing command record or statistic.
- A negative control: a deliberately non-transparent patch, such as one that delays one command, must fail the test.

## Open questions

- Whether a send-path hook for forwarded reads (see [behavior model](behavior-model.md)) belongs to the identity patch or to a separate observation patch. Recommendation: separate, so each can pass or fail on its own.
