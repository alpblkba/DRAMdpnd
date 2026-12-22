# Rule register

Version: 0.3 (draft)

The rule register records which rules the behavior definitions rest on, who defines each rule and how far each has been checked against its source. It is a versioned data file per mechanism family, `rules/prac.toml` for the PRAC family, read with Python's `tomllib`. One command checks it: `dramdpnd rules check`.

## What is registered

A rule is registered when it affects a behavioral expectation, a semantic interpretation or a conformance claim. Explanatory prose in a contract stays prose and carries no identifier. A contract, a measure specification or an episode definition cites a registered rule as inline code with a `rule:` prefix, for example `rule:prac.alert.threshold`.

## Record types

A source record names a document or tree that rules come from: `id`, `kind` (`jedec_standard`, `paper`, `simulator_tree` or `analysis_code`), `title` and `revision`, the revision, edition or identifier its locators refer to. A locator or revision that is not yet known reads "to confirm" or "to record". A tree that changes, such as this repository's working tree, is registered without a revision for its implementation records, and a fixed commit of it is a separate source record with its own revision.

A rule record has these fields:

| Field | Content |
| --- | --- |
| `id`, `version` | Dotted name and an integer version, incremented when the statement changes |
| `defined_by` | Who defines the rule: `jedec`, `mechanism_paper`, `controller_policy`, `experiment`, `analysis` or `first_principles` |
| `verification` | How far the statement has been checked: `verified`, `derived`, `pending`, `not_in_source` or `conflicting` |
| `verified_against` | The list of source records, each with an identified revision, that a `verified` statement was checked against |
| `decides` | What the rule determines. While the rule is pending, it is phrased without asserting the answer |
| `primary` | Locators in the primary source |
| `secondary` | What a secondary source says, attributed to it, with `independent_of` where the independence of two sources is in question |
| `implementation` | What a tree does (`tree`, `behavior`, `locator`) and its `relation` to the rule: `conforms`, `differs` or `unknown` |
| `assumptions` | The assumptions of a `derived` rule |
| `depends_on` | Other registered rules this rule rests on |
| `parameters`, `consequence`, `open_question`, `note` | Context for readers and for the reverse index |

A parameter record names a quantity, the rule that defines it and its unit. Each `binding` gives the value a tree uses: the tree revision, the experiment and the configurations it holds for, the value, and its provenance classes. The provenance classes are those of timing values in [episodes](episodes.md): `config_derived`, `pinned_source`, `run_output` and `normative_specification`. A parameter carries normative content, a `normative_value` or a binding with the `normative_specification` provenance class, only when its rule is a verified `jedec` rule and its `normative_locator` is one of that rule's clause locators.

The `evidence_class` of a reported number is a separate axis ([status vocabularies](README.md)). A rule's verification says nothing about the evidence class of a value computed from it.

## The meaning of verified

`verified` means that the rule's statement was checked against the named primary source, at the revision in `verified_against`. It does not mean that an implementation conforms, that the rule applies to other configurations, that a measurement is correct, or that a mechanism is safe. Implementation conformance is the `relation` of each implementation record. While a rule is `pending`, every implementation relation is `unknown`.

Verification is scoped to one revision. A rule verified for one revision of a source is `pending` for any other, and nothing carries over automatically. Every parameter binding names the tree revision and the configurations it holds for.

`derived` applies only to rules defined by `first_principles` or `analysis`, and records the derivation's assumptions. `not_in_source` means the primary source was read and says nothing on the question. `conflicting` means two sources disagree, and both are recorded.

The source a statement is verified against must fit who defines it: a `jedec` rule only against a `jedec_standard` source, a `mechanism_paper` rule against a `paper`, a `controller_policy` against a `simulator_tree`, and an `experiment` rule against the experiment definition (`analysis_code`) and the tree that interprets it (`simulator_tree`). A simulator that implements a standard is never evidence of what the standard says. An `experiment` rule records a fact of the experiment's design, such as the rows the stimulus generator writes, which is distinct from a value derived from a run's configuration or output.

A rule defined by the standard stays `pending` until a clause is read at a named revision. The register contains no clause text, no clause number and no normative value before then.

## Copyright

Rules are paraphrased. A standard or a paper is cited by clause, section or table number once that number has been read in the source. No text is copied from a standard or a paper.

## What `rules check` enforces

- Rule, parameter and source identifiers are unique, rule versions are integers, and every field value is in its vocabulary.
- A `verified` rule has a `verified_against` list and at least one primary locator that contains neither "to confirm" nor "to record". Every entry of the list is a registered source with an identified revision, of a kind that fits the rule's `defined_by`, and every primary locator names a source from the list.
- `derived` appears only with `first_principles` or `analysis`, and with a nonempty `assumptions` list.
- Normative content appears only on a parameter whose rule is a verified `jedec` rule, with a `normative_locator` that is one of that rule's clause locators.
- Every `depends_on` entry names another registered rule, and no rule reaches itself through `depends_on`.
- Every name in a rule's `parameters` list is a registered parameter.
- A parameter has a unit and names a registered rule when it names one. Each binding names a registered tree with an identified revision, an experiment and a numeric value. No configuration of an experiment on a tree has two bindings for one parameter, even with equal values.
- An implementation record of a `pending` rule has `relation = "unknown"`.
- Every source a rule or binding names is registered, and every binding names its configurations and provenance classes.
- Every `rule:` citation in `docs/contracts/` and in `scripts/` resolves to a registered rule.
- For each E1 configuration, the timing values that `scripts/episodes.py` derives (tCK, tRP, tRFC, tREFI, tRFM) equal the register binding for that configuration. A difference, or a configuration without a binding, is reported as drift.

`dramdpnd rules check --pending` also lists every pending rule with the places that cite it. The reverse index is computed from the cited files on every run and is never stored. The offline release check runs `rules check` and requires the `rules/` allowlist lines in `.gitignore`.

## Test obligations

- A positive fixture and one negative fixture for each check above, in temporary directories.
- A drift fixture in which a binding differs from the derived timing, one in which a binding is missing, and one in which two bindings claim one configuration.

## Open questions

- Whether a second mechanism family gets its own register file or a module inside one file.
