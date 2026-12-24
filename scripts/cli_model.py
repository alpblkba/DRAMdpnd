"""The command model: every command of dramdpnd as data (docs/contracts/cli.md).

The parser of the noun-verb commands, every help text, docs/cli.md, docs/dramdpnd.1, the completions, the hints and the suggestions are built from COMMANDS. A form that existed before the noun-verb tree keeps its own code path and is described here with `kept`.
"""
import argparse
import difflib
from dataclasses import dataclass, field

from workspace import SOURCES

ARTIFACTS = tuple(SOURCES)
EXITS = {0: "success, whatever the scientific outcome", 1: "an integrity or check failure", 2: "a usage error or a refusal", 70: "an unexpected internal error", 130: "interrupted"}
FORMATS = {"text": "text", "json": "JSON", "jsonl": "JSON lines", "csv": "CSV", "path": "a path or address", "none": "nothing on stdout"}


def opt(*flags, **settings):
    """An argument or option with the settings argparse takes for it."""
    return flags, settings


def positive(text):
    """An integer above zero, for argparse."""
    if int(text) < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return int(text)


@dataclass(frozen=True)
class Command:
    path: str
    summary: str
    examples: tuple
    arguments: tuple = ()
    options: tuple = ()
    output: tuple = ("text",)
    codes: tuple = (0, 2, 70, 130)
    kept: bool = False  # a form that existed before the noun-verb tree
    other: str = ""  # the compatibility form of a new command, or the new command of a compatibility form
    recover: tuple = ("help",)  # the command to try after a refusal, and what it does
    following: tuple = field(default=())  # commands that usually come next
    note: str = ""

    @property
    def schema(self):
        return f"dramdpnd.{self.path.replace(' ', '.')}/0.1" if "json" in self.output and not self.kept else None

    @property
    def switches(self):
        """The options together with the ones that every new command takes."""
        if self.kept:
            return self.options
        common = [opt("--json", action="store_true", help=f"print one JSON object with the schema {self.schema}")] if self.schema else []
        if "csv" in self.output:
            common.append(opt("--format", choices=("jsonl", "csv"), help="print one row per line for other programs"))
        return (*self.options, *common, opt("--quiet", action="store_true", help="print no progress and no hint"))


RUN = opt("run", metavar="RUN", help="a run identifier, as `dramdpnd runs list` prints it")
RECORDS = opt("records", nargs="+", metavar="RECORD", help="expectation record files")
CAPSULE = opt("--capsule", required=True, metavar="NAME[/CAPSULE_ID]", help="the capsule to evaluate against")
SHOWN = opt("capsule", metavar="NAME[/CAPSULE_ID]", help="a capsule name with exactly one valid capsule, or one exact capsule")
NO_CACHE = opt("--no-cache", action="store_true", help="parse every native trace again and neither read nor write the derived event cache")
AS_JSON = opt("--json", action="store_true", help="print the result as JSON")
PAIR = opt("--pair", metavar="RUN_A:RUN_B", help="show only this stored pair")
MEASURE = opt("--measure", metavar="OUTPUT_KEY", help="show only this measure, with its stored records")
PRAC = (opt("--tail", metavar="BASE_RUN", help="list requests above BASE_RUN's maximum latency with the ABO episode they overlap"), opt("--requests", metavar="RUN", help="the run whose request log is examined with --tail (default: RUN)"),
        opt("--storm-gap", type=positive, metavar="CYCLES", help="storm threshold G in controller cycles (default: tREFI)"), opt("--window", type=positive, metavar="CYCLES", help="window length W in controller cycles for the refresh collision flags (no default)"), NO_CACHE)
ALIGN = (opt("--core", default="probe.trace", help="the core whose requests are aligned (default: probe.trace)"), NO_CACHE)
SNAPSHOT = opt("--registration", metavar="SNAPSHOT", help="a registration snapshot written by `dramdpnd atlas register`")
RELATIVE = opt("--relative", action="store_true", help="print the run directory relative to the repository")
EXPERIMENT = opt("--experiment", required=True, metavar="EXPERIMENT/CONFIGURATION", help="the experiment and one of its configurations")
NAME = opt("experiment", metavar="NAME", help="an experiment name, as `dramdpnd experiment list` prints it")
PENDING = opt("--pending", action="store_true", help="also list every pending rule and where it is cited")

# The groups in the order of the grouped help, each with its line.
GROUPS = {
    "runs": "list, show, verify and analyze recorded runs",
    "analyze": "mechanism analyses of recorded runs",
    "compare": "compare two runs under the comparison contract",
    "figures": "make the figures of a run",
    "export": "convert a run for another tool",
    "capsule": "build, check, list and show sealed capsules",
    "open": "open the page of a capsule in a browser",
    "ui": "open the page of all runs in a browser",
    "atlas": "register and evaluate expectation records",
    "rules": "show and check the rule register",
    "glossary": "explain the terms used in reports and pages",
    "experiment": "list, show and check experiment definitions",
    "run": "run one experiment configuration in Docker",
    "env": "the state of sources, builds and tools",
    "completion": "print the shell completion",
    "help": "this help, or the help of one command",
}

COMMANDS = (
    Command("runs list", "List the recorded runs with their execution and evidence status", ("dramdpnd runs list", "dramdpnd runs list --format csv"), output=("text", "json", "jsonl", "csv"), other="runs", recover=("env status", "shows whether the workspace is ready"), following=("runs show RUN",), note="Every run is verified, which reads its files."),
    Command("runs show", "Show one run: identity, configuration, evidence and execution", ("dramdpnd runs show 20260101T000000Z-aaaaa0",), (RUN,), output=("text", "json"), other="inspect RUN", recover=("runs list", "lists the recorded runs"), following=("runs analyze RUN",), note="After a failed run, the report ends with the last lines of the simulator's stderr file."),
    Command("runs verify", "Check a run's files against their recorded hashes", ("dramdpnd runs verify 20260101T000000Z-aaaaa0",), (RUN,), output=("text", "json"), codes=(0, 1, 2, 70, 130), other="verify RUN", recover=("runs list", "lists the recorded runs"), following=("runs show RUN",)),
    Command("runs analyze", "Summarize a run's commands and native statistics", ("dramdpnd runs analyze 20260101T000000Z-aaaaa0", "dramdpnd runs analyze 20260101T000000Z-aaaaa0 --json"), (RUN,), output=("text", "json"), other="analyze RUN --summary", recover=("runs verify RUN", "names the problems of the run"), following=("runs show RUN",)),
    Command("analyze prac", "ABO recovery analyses of a PRACLeak run with PRAC debug output", ("dramdpnd analyze prac 20260101T000000Z-aaaaa0", "dramdpnd analyze prac 20260101T000000Z-aaaaa0 --storm-gap 9000"), (RUN,), PRAC, ("text", "json"), other="abo RUN", recover=("runs list", "lists the recorded runs"), note="`dramdpnd analyze prac` without a run is the compatibility form for a run named prac."),
    Command("analyze align", "Align one core's requests of two runs by stimulus", ("dramdpnd analyze align 20260101T000000Z-aaaaa0 20260101T000001Z-aaaaa1",), (opt("run_a", metavar="RUN_A", help="the first run"), opt("run_b", metavar="RUN_B", help="the second run")), ALIGN, ("text", "json"), other="align RUN_A RUN_B", recover=("runs list", "lists the recorded runs")),
    Command("export perfetto", "Export the issued commands of a run as a Perfetto trace", ("dramdpnd export perfetto 20260101T000000Z-aaaaa0",), (RUN,), output=("path",), other="perfetto RUN", recover=("runs verify RUN", "names the problems of the run")),
    Command("capsule list", "List the capsules under each name", ("dramdpnd capsule list", "dramdpnd capsule list --check"), options=(opt("--check", action="store_true", help="check every listed capsule; without it none is checked"),), output=("text", "json", "jsonl", "csv"), codes=(0, 1, 2, 70, 130), following=("capsule show NAME",), note="With --check the exit code is 1 when a listed capsule is not valid."),
    Command("capsule show", "Show a capsule: evidence, runs, pairs, measures and limitations", ("dramdpnd capsule show e1-refs-sweep", "dramdpnd capsule show e1-refs-sweep --measure recovery_latency.derived_end", "dramdpnd capsule show e1-refs-sweep --json"), (SHOWN,), (PAIR, MEASURE), ("text", "json"), (0, 1, 2, 70, 130), recover=("capsule list", "lists the capsules on this machine"), note="The capsule is checked first. The report leaves out the reconstructed episodes, which the page of the capsule shows."),
    Command("atlas evaluate", "Evaluate expectation records against a capsule and store each evaluation", ("dramdpnd atlas evaluate record.toml --capsule e1-refs-sweep",), (RECORDS,), (CAPSULE,), ("text", "json"), (0, 1, 2, 70, 130), other="atlas check RECORD... --capsule NAME", recover=("capsule list", "lists the capsules on this machine"), note="The scientific outcome does not change the exit code. A capsule that is not valid gives 1."),
    Command("rules list", "List the rule register: rules, sources and parameters with their bindings", ("dramdpnd rules list", "dramdpnd rules list --format jsonl"), output=("text", "json", "jsonl", "csv"), following=("rules show RULE",), note="The row formats hold the rules."),
    Command("rules show", "Show one rule with its sources, implementations and parameters", ("dramdpnd rules show prac.alert.threshold",), (opt("rule", metavar="RULE", help="a rule identifier, as `dramdpnd rules list` prints it"),), output=("text", "json"), recover=("rules list", "lists the rules")),
    Command("glossary", "Print the glossary, or one term", ("dramdpnd glossary", "dramdpnd glossary alert"), (opt("term", nargs="?", metavar="TERM", help="a term by its identifier, technical name or plain name"),), output=("text", "json"), recover=("glossary", "lists every term")),
    Command("experiment list", "List the experiment definitions", ("dramdpnd experiment list",), output=("text", "json", "jsonl", "csv"), following=("experiment show NAME",)),
    Command("experiment show", "Show an experiment and the configuration values that differ", ("dramdpnd experiment show e1",), (NAME,), output=("text", "json"), recover=("experiment list", "lists the experiments"), following=("experiment check NAME",)),
    Command("experiment check", "Check an experiment definition without running anything", ("dramdpnd experiment check e1",), (NAME,), output=("text", "json"), codes=(0, 1, 2, 70, 130), recover=("experiment list", "lists the experiments"), note="Missing generated workloads leave the definition valid. The report names them and the generator that makes them."),
    Command("run", "Run one experiment configuration in Docker and record it", ("dramdpnd run wmb --experiment e1/E_abo_debug",), (opt("artifact", choices=ARTIFACTS, metavar="ARTIFACT", help="one of " + ", ".join(ARTIFACTS)),), (EXPERIMENT, RELATIVE, SNAPSHOT), other="ARTIFACT --experiment EXPERIMENT/CONFIGURATION", codes=(0, 1, 2, 70, 130), recover=("env status", "shows which artifacts are ready"), following=("runs list",), note="A simulator that fails passes its own exit code through."),
    Command("env status", "Show sources, builds, readiness and evidence per artifact", ("dramdpnd env status",), output=("text", "json"), other="status", following=("env doctor",)),
    Command("env doctor", "Show the host, the tools and what each artifact still needs", ("dramdpnd env doctor",), output=("text", "json"), other="doctor", following=("env status",)),
    Command("completion", "Print the shell completion for bash or zsh", ("dramdpnd completion bash", "source <(dramdpnd completion zsh)"), (opt("shell", choices=("bash", "zsh"), metavar="SHELL", help="bash or zsh"),), codes=(0, 2, 70, 130)),
    Command("help", "Print the grouped help, or the help of one command", ("dramdpnd help", "dramdpnd help capsule show"), (opt("command", nargs="*", metavar="COMMAND", help="a command or a group"),), codes=(0, 2, 70, 130)),
    # Forms that existed before the noun-verb tree.
    Command("compare", "Compare two recorded runs under the comparison contract", ("dramdpnd compare 20260101T000000Z-aaaaa0 20260101T000001Z-aaaaa1",), (opt("run_a", metavar="RUN_A", help="the first run"), opt("run_b", metavar="RUN_B", help="the second run")),
            (AS_JSON, opt("--intervention", action="append", metavar="PATH", help="a deliberately changed path; repeat for several, or `none`"), opt("--warmup", metavar="CYCLES", help="the end of the warm-up in controller cycles"), opt("--context", metavar="N", help="records shown around a divergence"),
             opt("--limitation", action="append", metavar="TEXT", help="a known limitation; repeat for several"), opt("--episodes", action="store_true", help="add episode, interruption, recovery and request results"), NO_CACHE), ("text", "json"), kept=True),
    Command("figures", "Make the figures of a run in the optional plotting environment", ("dramdpnd figures 20260101T000000Z-aaaaa0",), (RUN,), output=("path",), kept=True),
    Command("capsule build", "Build a new capsule from existing runs", ("dramdpnd capsule build demo --runs 20260101T000000Z-aaaaa0",), (opt("name", metavar="NAME", help="the capsule name"),),
            (opt("--runs", nargs="+", required=True, metavar="RUN", help="the runs"), opt("--pairs", nargs="*", metavar="RUN_A:RUN_B", help="pairs to store with their comparison contract"), opt("--intervention", action="append", metavar="PATH", help="the deliberately changed path of every pair"),
             opt("--storm-gap", metavar="CYCLES", help="storm threshold G"), opt("--window", metavar="CYCLES", help="window length W for refresh collision")), kept=True),
    Command("capsule check", "Check a capsule's files and its runs' native evidence", ("dramdpnd capsule check e1-refs-sweep",), (opt("name", metavar="NAME[/CAPSULE_ID]", help="a name, meaning its newest capsule, or one capsule"),), (AS_JSON,), ("text", "json"), (0, 1, 2), kept=True),
    Command("open capsule", "Make the offline page of a capsule and open it", ("dramdpnd open capsule e1-refs-sweep", "dramdpnd open capsule e1-refs-sweep --view evidence --print"), (SHOWN,),
            (opt("--view", choices=("overview", "comparison", "measure", "evidence"), help="the view to open first"), opt("--pair", metavar="RUN_A:RUN_B", help="a stored pair, for the comparison view"), opt("--measure", metavar="OUTPUT_KEY", help="a measure, for the measure view"), opt("--print", action="store_true", help="print the address and open no browser")), ("path",), (0, 1, 2), kept=True),
    Command("ui", "Make the page of all runs and open it", ("dramdpnd ui --no-open",), options=(opt("--no-open", action="store_true", help="print the path and open no browser"),), output=("path",), kept=True),
    Command("atlas register", "Write the registration snapshot of an expectation record", ("dramdpnd atlas register record.toml",), (opt("record", metavar="RECORD", help="an expectation record file"),), kept=True),
    Command("rules check", "Check the rule register, its citations and its bindings", ("dramdpnd rules check", "dramdpnd rules check --pending"), options=(PENDING,), codes=(0, 1, 2), kept=True),
    Command("ramulator ramviz", "Open a recorded upstream trace in RamViz", ("dramdpnd ramulator ramviz",), output=("none",), kept=True),
    # Compatibility forms: each keeps its behaviour and has a new command beside it.
    Command("runs", "List the recorded runs", ("dramdpnd runs",), kept=True, other="runs list"),
    Command("inspect", "Show a run's recorded identity and files", ("dramdpnd inspect 20260101T000000Z-aaaaa0",), (RUN,), kept=True, other="runs show"),
    Command("verify", "Check a run's files against their recorded hashes", ("dramdpnd verify 20260101T000000Z-aaaaa0",), (RUN,), codes=(0, 1, 2), kept=True, other="runs verify"),
    Command("analyze", "Print a run's analysis as JSON, or as text with --summary", ("dramdpnd analyze 20260101T000000Z-aaaaa0", "dramdpnd analyze 20260101T000000Z-aaaaa0 --summary"), (RUN,), (opt("--summary", action="store_true", help="print text; it comes after RUN"),), ("json", "text"), kept=True, other="runs analyze"),
    Command("perfetto", "Export the issued commands of a run as a Perfetto trace", ("dramdpnd perfetto 20260101T000000Z-aaaaa0",), (RUN,), output=("path",), kept=True, other="export perfetto"),
    Command("abo", "ABO recovery analyses of a PRACLeak run with PRAC debug output", ("dramdpnd abo 20260101T000000Z-aaaaa0",), (RUN,), (*PRAC, AS_JSON), ("text", "json"), kept=True, other="analyze prac"),
    Command("align", "Align one core's requests of two runs by stimulus", ("dramdpnd align 20260101T000000Z-aaaaa0 20260101T000001Z-aaaaa1",), (opt("run_a", metavar="RUN_A", help="the first run"), opt("run_b", metavar="RUN_B", help="the second run")), (*ALIGN, AS_JSON), ("text", "json"), kept=True, other="analyze align"),
    Command("atlas check", "Evaluate expectation records against a capsule", ("dramdpnd atlas check record.toml --capsule e1-refs-sweep",), (RECORDS,), (CAPSULE, AS_JSON), ("text", "json"), kept=True, other="atlas evaluate"),
    Command("status", "Show sources, builds, readiness and evidence per artifact", ("dramdpnd status",), kept=True, other="env status"),
    Command("doctor", "Show the host, the tools and what each artifact still needs", ("dramdpnd doctor",), kept=True, other="env doctor"),
    Command("ARTIFACT", "Run an artifact's ordinary workload, or one experiment configuration, in Docker", ("dramdpnd wmb --experiment e1/E_abo_debug",), options=(opt("--experiment", metavar="EXPERIMENT/CONFIGURATION", help="the experiment and one of its configurations"), RELATIVE, SNAPSHOT), codes=(0, 1, 2, 130), kept=True, other="run",
            note=f"ARTIFACT is one of {', '.join(ARTIFACTS)}. Without --experiment the ordinary workload starts at once. A simulator that fails passes its own exit code through."),
)
# The columns of --format csv and the fields of a --format jsonl row.
ROWS = {
    "runs list": ("artifact", "run_id", "execution_status", "evidence_status", "started_at"),
    "capsule list": ("name", "capsule_id", "format_version", "created_at", "status", "issues"),
    "rules list": ("rule", "version", "defined_by", "verification", "parameters"),
    "experiment list": ("experiment", "artifact", "configurations", "description"),
}
BY_PATH = {command.path: command for command in COMMANDS}
# What a person can type first. `ARTIFACT` stands for the artifact names.
WORDS = tuple(dict.fromkeys([command.path.split()[0] for command in COMMANDS if command.path != "ARTIFACT"] + list(ARTIFACTS)))


def under(word):
    """The commands that start with a word, new ones first."""
    if word in ARTIFACTS:
        return [command for command in COMMANDS if command.path.split()[0] == word or command.path == "ARTIFACT"]
    return [command for command in COMMANDS if command.path.split()[0] == word]


def closest(text, known):
    """The nearest known word, or None. Nothing is ever run from a suggestion."""
    return next(iter(difflib.get_close_matches(text, known, 1)), None)


def shown(flags, settings):
    """An argument or option as it stands in a usage line."""
    value = settings.get("metavar") or ("{" + ",".join(settings["choices"]) + "}" if "choices" in settings else flags[0].lstrip("-").upper())
    if not flags[0].startswith("-"):
        return {"+": f"{value}...", "*": f"[{value}...]", "?": f"[{value}]"}.get(settings.get("nargs"), value)
    text = flags[0] if settings.get("action") == "store_true" else f"{flags[0]} {value}" + ("..." if settings.get("nargs") in ("+", "*") else "")
    return text if settings.get("required") else f"[{text}]"


def usage(command):
    return " ".join(["dramdpnd", command.path, *(shown(*item) for item in (*command.arguments, *command.switches))])


def describe(command):
    """The help of one command. It starts with an example."""
    head = "Example: " if len(command.examples) == 1 else "Examples:\n  "
    lines = [head + "\n  ".join(command.examples), "", f"Usage: {usage(command)}", "", command.summary + "." + (f" {command.note}" if command.note else "")]
    for title, items in (("Arguments", command.arguments), ("Options", command.switches)):
        if items:
            names = [" ".join(filter(None, [flags[0] if flags[0].startswith("-") else "", settings.get("metavar") or ("{" + ",".join(settings["choices"]) + "}" if "choices" in settings else "" if settings.get("action") == "store_true" else flags[0].lstrip("-").upper())])) for flags, settings in items]
            lines += ["", f"{title}:", *(f"  {name.ljust(max(map(len, names)))}  {settings['help']}" for name, (_, settings) in zip(names, items))]
    lines += ["", "Output: " + ", ".join(FORMATS[name] for name in command.output) + (f"; schema {command.schema}" if command.schema else "")]
    lines.append("Exit codes: " + ", ".join(f"{code} {EXITS[code]}" for code in command.codes))
    if command.other:
        lines.append(f"{'New command' if command.kept else 'Compatibility form'}: dramdpnd {command.other}")
    return "\n".join(lines) + "\n"


def describe_group(word):
    """The help of a word that starts several commands."""
    commands = under(word)
    if len(commands) == 1:
        return describe(commands[0])
    width = max(len(command.path) for command in commands)
    return "\n".join([f"Example: {commands[0].examples[0]}", "", f"Usage: dramdpnd {word} ...", "", "Commands:", *(f"  dramdpnd {command.path.ljust(width)}  {command.summary}" for command in commands), "", f"Help of one command: dramdpnd help {commands[0].path}"]) + "\n"


def overview():
    """The grouped help."""
    width = max(map(len, GROUPS))
    kept = [command.path for command in COMMANDS if command.kept and command.other]
    return "\n".join(["Usage: dramdpnd COMMAND [ARGUMENTS] [OPTIONS]", "       dramdpnd help COMMAND", "       dramdpnd --version", "", "Commands:", *(f"  {name.ljust(width)}  {line}" for name, line in GROUPS.items()), "",
                      "Compatibility forms, which keep their behaviour:", f"  {', '.join(kept)}", f"  ARTIFACT is one of {', '.join(ARTIFACTS)}.", "", "Artifact commands and `run` start a simulation in Docker. Existing runs are never overwritten.", "The full reference is docs/cli.md."]) + "\n"


class UsageError(Exception):
    """An argument list that a command does not take."""

    def __init__(self, command, reason):
        super().__init__(reason)
        self.command = command


def parse(command, arguments):
    """The options of a new command, from the same data as its help."""
    parser = argparse.ArgumentParser(prog=f"dramdpnd {command.path}", add_help=False, allow_abbrev=False)

    def error(reason):
        raise UsageError(command, reason)

    parser.error = error
    for flags, settings in (*command.arguments, *command.switches):
        parser.add_argument(*flags, **settings)
    options = parser.parse_args(arguments)
    if getattr(options, "json", False) and getattr(options, "format", None):
        error("--json and --format cannot be combined")
    return options
