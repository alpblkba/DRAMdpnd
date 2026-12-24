# Command line

This contract defines the commands of `dramdpnd`: which argument list reaches which command, what each output stream carries, the JSON schemas, the exit codes and what stays the same for the forms that existed first. The [generated reference](../cli.md) lists every command with its options.

Contract version: 0.1. Status: draft, pending technical review.

## Command tree

A command is `dramdpnd OBJECT VERB`. An object is something a study works with: a run, a capsule, a rule, an experiment. A few commands have an object only, since they do one thing.

| Object | Verbs |
| --- | --- |
| `runs` | `list`, `show`, `verify`, `analyze` |
| `analyze` | `prac`, `align` |
| `export` | `perfetto` |
| `capsule` | `list`, `show`, `build`, `check` |
| `open` | `capsule` |
| `atlas` | `register`, `evaluate` |
| `rules` | `list`, `show`, `check` |
| `experiment` | `list`, `show`, `check` |
| `env` | `status`, `doctor` |
| `run`, `compare`, `figures`, `ui`, `glossary`, `completion`, `help` | none |

`scripts/cli_model.py` holds every command as data. The parser of the new commands, all help texts, the generated reference, the manual page, the completions, the hints and the suggestions come from it.

## New commands and compatibility forms

A new command is one that this contract introduced. Every other form existed before it and follows the compatibility rule: an argument list that was valid keeps its behaviour, which covers its output streams, its bytes and its exit code. An argument list that was a usage error and reached no command may become a valid new command or a usage error in the new presentation.

A compatibility form has a new command beside it. `compare`, `figures`, `ui`, `capsule build`, `capsule check`, `open capsule`, `atlas register`, `rules check` and `ramulator ramviz` also existed before. They keep their behaviour and have no second form.

| Compatibility form | New command | Difference |
| --- | --- | --- |
| `runs` | `runs list` | none in content |
| `inspect RUN` | `runs show RUN` | the new report adds the experiment and leaves out the file list |
| `verify RUN` | `runs verify RUN` | none in content |
| `analyze RUN` | `runs analyze RUN --json` | the new command wraps the result in the envelope |
| `analyze RUN --summary` | `runs analyze RUN` | none in content |
| `abo RUN` | `analyze prac RUN` | `--json` adds the envelope |
| `align RUN_A RUN_B` | `analyze align RUN_A RUN_B` | `--json` adds the envelope |
| `perfetto RUN` | `export perfetto RUN` | none in content |
| `atlas check RECORD... --capsule NAME` | `atlas evaluate RECORD... --capsule NAME` | an invalid capsule gives exit code 1 instead of 0 |
| `status`, `doctor` | `env status`, `env doctor` | none in content |
| `ARTIFACT --experiment EXPERIMENT/CONFIGURATION` | `run ARTIFACT --experiment EXPERIMENT/CONFIGURATION` | the presentation of a refusal |

`ARTIFACT` alone starts the artifact's ordinary workload. No new command does that.

## Routing

The first row that matches decides. An argument list never reaches two commands, and a suggestion is never run.

| Order | Argument list | Goes to |
| --- | --- | --- |
| 1 | none, `help`, `--help`, `help COMMAND`, `--version` | the new tree |
| 2 | `capsule list`, `capsule show` or `atlas evaluate`, with any further arguments | the new command |
| 3 | any list that a compatibility form or another earlier command handles, including its own errors | that form |
| 4 | a new command, with any further arguments | the new command |
| 5 | a known first word | a usage error of the new tree, exit code 2 |
| 6 | anything else | the grouped help and `unknown command`, exit code 2 |

Row 3 decides these cases:

| Argument list | Result |
| --- | --- |
| `analyze prac` | the analysis of a run named `prac` |
| `analyze prac --summary` | the same analysis as text |
| `analyze prac RUN` | the recovery analyses of `RUN`, a new command |
| `analyze RUN --json` | a usage error that names the verbs of `analyze` |
| `runs` | the compatibility form |
| `runs list` | the new command |
| `capsule check` | the earlier command |
| `atlas check` | the compatibility form |
| `wmb`, `wmb --relative` | an execution of the ordinary workload |
| `wmb ramviz` | the refusal that the artifact form always gave |
| `run wmb` | a usage error, since `run` needs `--experiment` |
| `nothing list` | an unknown command, although `list` is a verb elsewhere |

## Output streams

Stdout carries the primary output of a command and nothing else. Stderr carries messages, warnings, progress and hints. A new command writes stdout once, after its result is known, so a command that fails leaves stdout empty.

A command whose job is to report a check writes its report even when the check fails: `runs verify`, `capsule list --check`, `experiment check` and `atlas evaluate`. These exit with 1. `run` streams the output of the artifact form instead, and `export perfetto` prints the path of the exported file as `perfetto` does.

A closed pipe ends a new command without a traceback. The exit code stays the one that the result gave, so a check that failed still reports 1 to a pipeline that reads it.

No output contains an ANSI escape sequence and no status is shown by colour. Every status is a word.

Text from data can hold control characters. Text and CSV output show them as escapes such as `\x1b`, which covers the C0 and C1 controls and the characters that change the direction of text. JSON output keeps the exact strings, which JSON itself escapes where it must.

Output is UTF-8 whatever the locale, and no time is converted to a local time zone. Timestamps appear as they were recorded.

## JSON and row formats

`--json` writes one envelope, `{"schema": "dramdpnd.<object>.<verb>/0.1", "data": ...}`. The schema of `glossary` is `dramdpnd.glossary/0.1`. A field that has no value is `null`, unless the table below says otherwise.

| Schema | Fields of `data` |
| --- | --- |
| `dramdpnd.runs.list/0.1` | `runs`: rows with `artifact`, `run_id`, `execution_status`, `evidence_status`, `started_at` |
| `dramdpnd.runs.show/0.1` | `run_id`, `artifact`, `experiment` (`name`, `configuration`, or `null`), `configuration_file`, `source_repository`, `source_revision`, `evidence_status`, `issues`, `execution_status`, `exit_code`, `wall_seconds`, `started_at`, `stderr` (the last lines after a failed run, otherwise `null`) |
| `dramdpnd.runs.verify/0.1` | `run_id`, `artifact`, `evidence_status`, `issues` |
| `dramdpnd.runs.analyze/0.1` | the object that `analyze RUN` prints |
| `dramdpnd.analyze.prac/0.1` | the object that `abo RUN --json` prints |
| `dramdpnd.analyze.align/0.1` | the object that `align RUN_A RUN_B --json` prints |
| `dramdpnd.capsule.list/0.1` | `checked`, `capsules`: rows with `name`, `capsule_id`, `format_version`, `created_at`, `status` (`null` when not checked), `issues` |
| `dramdpnd.capsule.show/0.1` | the [view model](view-model.md) document, unchanged; it carries its own version |
| `dramdpnd.atlas.evaluate/0.1` | `capsule`, `evaluations` (the stored [evaluation](capsules.md) with `tier` and `stored_as`), `summary` |
| `dramdpnd.rules.list/0.1` | `register` (`file`, `version`, `sha256`), `verification` (a count per state), `rules`: rows with `rule`, `version`, `defined_by`, `verification`, `parameters`; `sources` and `parameters` as the [register](rules.md) stores them, with an empty `binding` where none exists |
| `dramdpnd.rules.show/0.1` | `rule`, `parameters`, both as the register stores them; an absent field stays absent |
| `dramdpnd.glossary/0.1` | `terms`: `id`, `technical`, `plain`, `definition`, `rules` (`rule`, `verification`), `review` |
| `dramdpnd.experiment.list/0.1` | `experiments`: rows with `experiment`, `artifact`, `configurations`, `description`; `excluded`: the reason per name |
| `dramdpnd.experiment.show/0.1` | `experiment`, `artifact`, `description`, `configurations`, `workload_dir`, `workloads`, `generator`, `timeout_seconds`, `differences` (`key`, `values` per configuration, `bindings`) |
| `dramdpnd.experiment.check/0.1` | `experiment`, `valid`, `problems`, `missing_workloads`, `generator` |
| `dramdpnd.env.status/0.1` | `artifacts`: rows with `artifact`, `source`, `build`, `ready`, `valid`, `unverified`, `invalid`, `incomplete`, `trace`, `ramviz`, `perfetto` |
| `dramdpnd.env.doctor/0.1` | `checks`: `name`, `value` |

The list commands also take `--format jsonl`, one row object per line, and `--format csv`, a header row and then one row per line. The rows are the ones in the table above and carry no envelope. In CSV a list is joined with spaces and a missing value is empty. `--json` and `--format` exclude each other.

`capsule show --pair` and `--measure` select what the text shows. The JSON document stays whole, since a part of it would not pass its own validation. An unknown pair or measure is refused in both formats.

`help`, `--help`, `--version`, `completion`, `run` and `export perfetto` have no JSON output.

## Exit codes

| Code | Meaning for a new command |
| --- | --- |
| 0 | success, whatever the scientific outcome |
| 1 | an integrity or check failure |
| 2 | a usage error or a refusal |
| 70 | an unexpected internal error |
| 130 | interrupted |

A violated expectation, an inconclusive measure or a run with a failed simulator does not change the exit code of a command that reports it. `run` passes the simulator's exit code through, as the artifact forms do, so a code from `run` that is not in the table is the simulator's.

An unexpected error writes one line to stderr and its traceback to a file under `runs/logs/`. `DRAMDPND_DEBUG=1` prints the traceback instead.

Compatibility forms keep their exit codes, including 1 after an uncaught exception.

## Errors

An error of a new command has three parts: what happened, why, and what can be done next.

```text
refused: dramdpnd rules show stopped without a result
  Reason: no rule prac.alert.treshold in the register; the closest is prac.alert.threshold
  Next: dramdpnd rules list lists the rules
```

The first word is `usage:` when the arguments do not fit the command, `refused:` when they fit but the request cannot be served, and `failed:` when a check failed and left no result. The first two give exit code 2 and the third gives 1. An unknown command writes `unknown command 'NAME'` instead, followed by the closest command when one is close.

## Terminals, pipes and CI

A command never asks a question, so it behaves the same with and without a person present.

A new command that can take longer than a second says on stderr what it is doing before it starts. On a terminal the line shows the elapsed seconds and is updated in place. Otherwise there is one line at the start and one at the end. `CI` or `NO_COLOR` in the environment or `TERM=dumb` selects the second behaviour.

A hint such as `Next: dramdpnd capsule show NAME` follows a successful result when stdout and stderr are both terminals and `CI` is not set. `--json`, `--format` and `--quiet` suppress it, and `--quiet` also suppresses progress.

A table that is wider than the terminal becomes one block of labelled lines per row. No value is cut. Off a terminal a table always keeps its columns.

Compatibility forms have no progress lines, no hints and none of the error presentation above, on a terminal or off it.

## Vocabulary

Reports print the technical value first and the plain label after it in parentheses, for example `exploratory (Informal comparison)`. The labels come from the [shared vocabulary](view-model.md) and are not written again in the command line. A report that shows a label whose wording is still a draft says so once.

A terminal report computes no value. It selects and lays out what a validated document, a run record or a definition file holds. The one kind of number that it adds is a count of the entries it lists.

`experiment show` can name the register binding whose locator ends in a configuration key. The locator is a source reference. The link is information for the reader and does not identify a parameter.

## Changing this contract

A new command, a new option or a new field in a JSON object is additive and keeps the schema version. Removing or renaming a field, or changing its meaning, increments the version of that schema. The text layout of a report is made for reading and can change without a version. A program should read `--json` or `--format`.

A compatibility form changes only through a declared migration, which records the behaviour before and after it. Four changes were declared with this version:

- `dramdpnd` without arguments prints a short orientation screen instead of the list of forms. The exit code stays 0.
- `help` and `--help` print the grouped help. The exit code stays 0.
- An unknown command prints the grouped help on stdout and names the command on stderr. The exit code stays 2.
- An interpreter older than Python 3.11 is refused with one line and exit code 2.

## Test obligations

- Recorded transcripts replay every compatibility form and compare both streams and the exit code.
- Every row of the routing tables has a regression test.
- Every new command is tested for its text, its JSON schema and fields, its exit codes and an empty stdout after an error.
- Every number in a report appears in the same form in the source it came from.
- No test starts a simulation or a container.

## Open questions

- Whether `run` keeps passing the simulator's exit code, since a simulator can use a code that this contract gives another meaning.
- Whether a command should be able to turn a scientific outcome into an exit code on request.
