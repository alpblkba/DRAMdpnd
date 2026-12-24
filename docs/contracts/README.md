# Semantic contracts

These documents define what DRAMdpnd's observations, episodes, measures and comparisons mean. They are the M0 drafts of the comparative laboratory design. Code, schemas and user interfaces implement these definitions. They do not redefine them.

Status: draft. These definitions remain provisional pending technical review. The design review that preceded these drafts was methodological. It did not verify JEDEC clauses, mechanism-specific deadlines or instrumentation behavior.

| Contract | Defines |
| --- | --- |
| [Identity](identity.md) | Stimulus, request instance and event identifiers and their lifecycle |
| [Behavior model](behavior-model.md) | Layers, resources, events, time and relation kinds |
| [Episodes](episodes.md) | Versioned episode definitions, censoring and matching across runs |
| [Comparison contract](comparison-contract.md) | Validity of a comparison, claim levels and comparison levels |
| [Measures](measures.md) | Populations, windows, incomplete observations and result status for each measure |
| [Mechanism module](mechanism-module.md) | What a mechanism module declares, including deadlines and trigger matching |
| [Instrumentation](instrumentation.md) | The Controlled Instrumentation Exception and the three-profile transparency test |
| [Reference replay](reference-replay.md) | The toyDRAM replay model and the provenance of its rules |
| [Rule register](rules.md) | Registered rules, their provenance axes, parameter bindings and `rules check` |
| [Capsules](capsules.md) | Sealed snapshots of run evidence, expectation records, registration and the evaluation order |
| [View model](view-model.md) | The document a page is drawn from: quantities, evidence boundaries, comparison coverage and validation |
| [Command line](cli.md) | The commands, their routing, output streams, JSON schemas, exit codes and the compatibility rule |

## How to read a contract

Each contract states definitions, invariants, observation requirements and test obligations. Open questions sit next to the definition they affect. A statement verified from source names the repository and revision. A statement that still needs a source says so.

Some definitions encode a DRAM modeling choice rather than an engineering choice. These are marked as open decisions and carry a recommendation. An implementation may adopt a recommendation provisionally and labels it provisional. Adopting it does not settle the decision.

## Status vocabularies

DRAMdpnd keeps several status axes apart. They answer different questions, and a value on one axis never implies a value on another.

| Axis | Applies to | Values |
| --- | --- | --- |
| `evidence_status` | A recorded run | `VALID`, `UNVERIFIED`, `INVALID`, `INCOMPLETE`, `UNSUPPORTED` ([run evidence](../measurements.md)) |
| `basis` | One comparison contract field | `checked`, `declared`, `unknown` |
| `assessment` | One comparison contract field | `satisfied`, `violated`, `inconclusive`, `not_applicable` |
| `status` | One measure result | `observed`, `not_observed`, `inconclusive`, `not_modeled` |
| `verdict` | One property assessment | `violated_in_run`, `satisfied_in_scope`, `inconclusive`, `not_supported` |
| `evidence_class` | One reported number | `simulation`, `fault_injection`, `analytic`, `cited_reference`, `config_derived`, `assumption` |
| `claim_level` | One stated result | `exploratory`, `controlled`, `candidate_finding` |
| `defined_by` | One registered rule | `jedec`, `mechanism_paper`, `controller_policy`, `experiment`, `analysis`, `first_principles` |
| `verification` | One registered rule | `verified`, `derived`, `pending`, `not_in_source`, `conflicting` |
| `expectation_class` | One evaluated expectation record | `independent`, `implementation_consistency`, `diagnostic` ([capsules](capsules.md)) |
| `registration` | One expectation record | `retrospective`, `prospective` |
| `provenance` | One quantity or one recomputed item in a view model | `sealed_capsule`, `reconstructed_native`, `schematic` ([view model](view-model.md)) |
| `reason_class` | One result that is not `observed`, in a view model | `capability_absent`, `parameter_missing`, `evidence_insufficient`, `data_unavailable`, `not_applicable`, `unclassified` |
| `parameter_class` | One analysis or run parameter | `P0` (re-analysis of recorded evidence), `P1` (new runs) |

`verified` is narrow. It says that a rule's statement was checked against its primary source at the revision recorded in `verified_against`. It does not say that an implementation conforms, that the rule holds for other configurations or revisions, that a measurement is correct or that a mechanism is safe ([rule register](rules.md)).

The design document called the contract axis "evidence status". It is renamed `basis` here because `evidence_status` already names run validity in the existing evidence layer.

A ratio whose denominator is zero has the value `undefined`. It is never reported as 0 % or 100 %, and every ratio is reported with its denominator.

## Versioning

Every contract, episode definition and measure specification has a version. A change that can alter a computed value increments the version, even when the name stays the same. Measurement equivalence compares these versions by hash, so two runs computed under different versions are not equivalent.

Editorial changes that cannot alter any value do not increment the version. When in doubt, increment it.

## Changes to a definition

A definition changes only through a versioned revision of its contract. Implementations conform to the semantic contracts and report deviations. An implementation never changes a definition to make itself pass.
