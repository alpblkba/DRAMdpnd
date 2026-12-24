"""The noun-verb commands of dramdpnd (docs/contracts/cli.md). Each handler is a thin layer over an existing function and returns its exit code, its data and its text; `main` alone writes output."""
import io
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import cli_model
import evidence
import terminal
from cli_model import BY_PATH, UsageError
from evidence import EvidenceError

ROOT = Path(__file__).resolve().parents[1]
# Verbs added to groups whose handler answered every argument list before.
ADDED_VERBS = (["capsule", "list"], ["capsule", "show"], ["atlas", "evaluate"])
COMMON = ("env status", "run", "runs list", "capsule list", "open capsule")
ABOUT = "DRAMdpnd runs published DRAM simulators, keeps the evidence of each run and compares their recorded behaviour."


class Failure(EvidenceError):
    """A check that failed so that there is no result to print; the exit code is 1."""


def is_new(argv):
    """Whether `argv` names one of the verbs that an existing handler would refuse."""
    return argv[:2] in ADDED_VERBS


def load_register():
    import rules
    return rules, rules.load()


def runs_list(options, host):
    rows = list(host.run_rows())
    return 0, {"runs": rows}, terminal.table(["artifact", "run", "execution", "evidence", "started (UTC)"], [list(row.values()) for row in rows]) if rows else "No recorded run on this machine.\n"


def runs_show(options, host):
    import reports
    import view_model
    run = evidence.run_path(options.run)
    check = evidence.verify(run)
    metadata = check["metadata"] or {}
    part = lambda key: metadata[key] if isinstance(metadata.get(key), dict) else {}
    execution = metadata.get("execution_status", "LEGACY" if metadata else "UNKNOWN")
    errors = run / "stderr.txt"
    data = {"run_id": run.name, "artifact": run.parent.name, "experiment": {key: part("experiment").get(key) for key in ("name", "configuration")} if part("experiment") else None, "configuration_file": part("configuration").get("file"),
            "source_repository": metadata.get("source_repository"), "source_revision": metadata.get("source_revision"), "evidence_status": check["status"], "issues": check["issues"], "execution_status": execution, "exit_code": metadata.get("exit_status"),
            "wall_seconds": metadata.get("wall_seconds"), "started_at": metadata.get("started_at"), "stderr": errors.read_text(errors="backslashreplace").splitlines()[-10:] if execution == "FAILED" and errors.is_file() and not errors.is_symlink() else None}
    return 0, data, reports.run_report(data, view_model.load_content()["vocabulary"]["axis"])


def runs_verify(options, host):
    run = evidence.run_path(options.run)
    check = evidence.verify(run)
    data = {"run_id": run.name, "artifact": run.parent.name, "evidence_status": check["status"], "issues": check["issues"]}
    return int(check["status"] != "VALID"), data, f"{run.parent.name}/{run.name}: {check['status']}\n" + "".join(f"  {terminal.clean(issue)}\n" for issue in check["issues"])


def runs_analyze(options, host):
    result = evidence.analyze(evidence.run_path(options.run))
    return 0, result, host.analysis_text(result)


def analyze_prac(options, host):
    result = host.abo_result(options)
    return 0, result, host.abo_text(result)


def analyze_align(options, host):
    result = host.align_result(options)
    return 0, result, host.align_text(result)


def export_perfetto(options, host):
    from perfetto_export import export
    return 0, None, f"{export(evidence.run_path(options.run))}\n"


def capsule_list(options, host):
    import capsule
    import reports
    rows = []
    for folder in sorted(path for path in capsule.CAPSULES.glob("*/*") if capsule.NAME.fullmatch(path.parent.name) and capsule.CAPSULE_ID.fullmatch(path.name) and (path / capsule.MANIFEST).is_file()):
        try:
            manifest, issues = capsule.read_manifest(folder), []
        except capsule.CapsuleError as error:
            manifest, issues = {}, [str(error)]
        check = capsule.check(folder) if options.check else None
        rows.append({"name": folder.parent.name, "capsule_id": folder.name, "format_version": manifest.get("format_version"), "created_at": manifest.get("created_at"), "status": check["status"] if check else None, "issues": check["issues"] if check else issues})
    return int(options.check and any(row["status"] != "VALID" for row in rows)), {"checked": options.check, "capsules": rows}, reports.capsule_list(rows, options.check)


def capsule_show(options, host):
    import reports
    import view_model
    import workbench_page
    try:
        folder, result, excluded = workbench_page.select(options.capsule)
        document = view_model.build(folder, check=result, profile="terminal_report")
        workbench_page.route(document, "measure" if options.measure else "comparison" if options.pair else None, options.pair, options.measure)
    except (workbench_page.PageError, view_model.ViewModelError) as error:
        raise (Failure if getattr(error, "code", 1) == 1 else EvidenceError)(str(error)) from error
    if not options.quiet:
        for line in excluded:
            print(terminal.clean(line), file=sys.stderr)
    return 0, document, reports.capsule_report(document, options.pair, options.measure)


def atlas_evaluate(options, host):
    import atlas
    import reports
    results = host.atlas_evaluations(options)
    for result in results:
        result["tier"] = atlas.tier(result)
        result["stored_as"] = str(atlas.write({key: value for key, value in result.items() if key != "tier"}).relative_to(ROOT))
    data = {"capsule": options.capsule, "evaluations": results, "summary": atlas.summary(results)}
    return int(any(result["capsule"]["status"] != "VALID" for result in results)), data, reports.evaluation_report(data)


def rules_list(options, host):
    import reports
    rules, register = load_register()
    rows = [{"rule": rule["id"], "version": rule["version"], "defined_by": rule["defined_by"], "verification": rule["verification"], "parameters": rule.get("parameters", [])} for rule in register["rule"]]
    states = [row["verification"] for row in rows]
    data = {"register": {"file": rules.REGISTER.relative_to(ROOT).as_posix(), "version": register["register"]["version"], "sha256": evidence.sha256(rules.REGISTER)}, "verification": {name: states.count(name) for name in sorted(set(states))},
            "rules": rows, "sources": register.get("source", []), "parameters": [item | {"binding": item.get("binding", [])} for item in register.get("parameter", [])]}
    return 0, data, reports.rules_list(data)


def rules_show(options, host):
    import reports
    _, register = load_register()
    found = {rule["id"]: rule for rule in register["rule"]}
    if options.rule not in found:
        near = cli_model.closest(options.rule, found)
        raise EvidenceError(f"no rule {options.rule} in the register" + (f"; the closest is {near}" if near else ""))
    data = {"rule": found[options.rule], "parameters": [item for item in register.get("parameter", []) if item.get("rule") == options.rule or item["id"] in found[options.rule].get("parameters", [])]}
    return 0, data, reports.rule_report(data)


def glossary(options, host):
    import reports
    import view_model
    _, register = load_register()
    verification = {rule["id"]: rule["verification"] for rule in register["rule"]}
    terms = [{"id": key} | item | {"rules": [{"rule": rule, "verification": verification.get(rule, "unknown")} for rule in item.get("rules", [])]} for key, item in view_model.load_content()["glossary"]["term"].items()]
    if options.term:
        names = {name.casefold(): item for item in terms for name in (item["technical"], item["plain"], item["id"])}
        wanted = options.term.casefold()
        if wanted not in names:
            near = cli_model.closest(wanted, names)
            raise EvidenceError(f"no term {options.term} in the glossary" + (f"; the closest is {names[near]['id']}" if near else ""))
        terms = [names[wanted]]
    data = {"terms": terms}
    return 0, data, reports.glossary_report(data)


def experiment_list(options, host):
    import experiments
    import reports
    found, excluded = experiments.names()
    rows = []
    for name in found:
        check = experiments.check(name)
        if not check["valid"]:
            excluded[name] = "; ".join(check["problems"])
            continue
        definition = experiments.read(name)
        rows.append({"experiment": name, "artifact": definition["artifact"], "configurations": definition["configurations"], "description": definition.get("description")})
    data = {"experiments": rows, "excluded": excluded}
    return 0, data, reports.experiment_list(data)


def experiment_show(options, host):
    import experiments
    import reports
    check = experiments.check(options.experiment)
    if not check["valid"]:
        raise EvidenceError(f"the definition {options.experiment} is not valid: " + "; ".join(check["problems"]))
    definition, (_, register) = experiments.read(options.experiment), load_register()
    differences = [row | {"bindings": experiments.named_by(register, options.experiment, definition["configurations"], row["key"])} for row in experiments.differences(options.experiment, definition["configurations"])]
    data = {"experiment": options.experiment, "timeout_seconds": 60, "description": None} | {key: definition[key] for key in ("artifact", "description", "configurations", "workload_dir", "workloads", "generator", "timeout_seconds") if key in definition} | {"differences": differences}
    return 0, data, reports.experiment_report(data)


def experiment_check(options, host):
    import experiments
    import reports
    data = experiments.check(options.experiment)
    return int(not data["valid"]), data, reports.experiment_check(data)


def run(options, host):
    if options.registration:
        import atlas
        options.registration = atlas.registration_entry(options.registration)
    try:
        host.load_experiment(options.artifact, options.experiment)
    except KeyError as error:
        raise EvidenceError(f"the experiment definition has no {error.args[0]}") from error
    # The artifact form's own output goes straight to the streams, and its exit code passes through.
    return host.simulate(options.artifact, options.relative, options.experiment, options.registration), None, None


def env_status(options, host):
    rows = list(host.status_rows())
    return 0, {"artifacts": rows}, terminal.table(list(rows[0]), [list(row.values()) for row in rows])


def env_doctor(options, host):
    rows = [{"name": name, "value": value} for name, value in host.doctor_rows()]
    return 0, {"checks": rows}, "".join(f"{row['name']}: {terminal.clean(row['value'])}\n" for row in rows)


def completion(options, host):
    import cli_reference
    return 0, None, cli_reference.completion(options.shell)


# What runs while a person waits. The other commands answer from one or two files.
PROGRESS = {"runs list": "Verifying the recorded runs", "runs show": "Verifying the run", "runs verify": "Verifying the run", "runs analyze": "Reading the native trace", "analyze prac": "Deriving the recovery episodes", "analyze align": "Aligning the requests of two runs",
            "export perfetto": "Exporting the issued commands", "capsule show": "Checking the capsule and its runs", "atlas evaluate": "Checking the capsule and evaluating the records", "env status": "Checking the artifacts and their runs", "env doctor": "Checking the tools"}


def handler(command):
    """A command and its handler share their name."""
    return globals()[command.path.replace(" ", "_")]


def filled(text, command, options):
    """A command form from the model with the values that were typed in place of its placeholders."""
    for flags, settings in command.arguments:
        value = getattr(options, flags[0], None)
        if isinstance(value, str):
            text = text.replace(settings["metavar"].partition("[")[0], terminal.clean(value))
    return text


def orientation():
    """The screen without arguments. Its counts come from listing directories; nothing is verified."""
    import capsule
    import experiments
    width = max(len(name) for name in COMMON)
    capsules = [path for path in capsule.CAPSULES.glob("*/*") if capsule.CAPSULE_ID.fullmatch(path.name)]
    return "\n".join([ABOUT, "", "Common commands:", *(f"  dramdpnd {name.ljust(width)}  {BY_PATH[name].summary}" for name in COMMON), "",
                      f"This workspace, not verified: runs {len(evidence.discover())}, capsules {len(capsules)}, experiments {len(experiments.names()[0])}", "Help: dramdpnd help, or dramdpnd help COMMAND"]) + "\n"


def version():
    """The revision of this checkout and whether its files differ from it."""
    from workspace import call
    import shutil
    if not shutil.which("git"):
        return "dramdpnd revision unknown: git is not available\n"
    # Without the option, git would refresh its index file for a command that only reads.
    revision, state = (call("git", "--no-optional-locks", "-C", str(ROOT), *arguments) for arguments in (("rev-parse", "HEAD"), ("status", "--porcelain")))
    if revision.returncode or state.returncode:
        return "dramdpnd revision unknown: this is not a git checkout\n"
    return f"dramdpnd {revision.stdout.strip()}; the working tree {'differs from it' if state.stdout.strip() else 'is the same'}\n"


def find(words):
    """(command, number of words it takes) for the longest path at the start of `words`, or (None, 0)."""
    for length in (2, 1):
        command = BY_PATH.get(" ".join(words[:length]))
        if command and len(words) >= length:
            return command, length
    return (BY_PATH["ARTIFACT"], 1) if words and words[0] in cli_model.ARTIFACTS else (None, 0)


def unknown(words):
    """The usage error of words that name no command."""
    verbs = [command.path.split()[1] for command in cli_model.under(words[0]) if " " in command.path]
    near = cli_model.closest(words[1], verbs) if len(words) > 1 else None
    alone, _ = find(words[:1])
    reason = "; ".join([*([f"`dramdpnd {words[0]}` takes one of {', '.join(verbs)}"] if verbs else []), *([f"the closest to {words[1]} is {near}"] if near else []), *([f"the form without a verb is `{cli_model.usage(alone)}`" if verbs else f"it is called as `{cli_model.usage(alone)}`"] if alone else [])])
    return terminal.message("usage", "no command " + " ".join(["dramdpnd", *words]), terminal.clean(reason), f"dramdpnd help {words[0]}")


def help_for(words):
    """(exit code, stdout, stderr) of `help WORDS...`."""
    if not words:
        return 0, cli_model.overview(), ""
    command, length = find(words)
    if command and length == len(words) and not (len(words) == 1 and len(cli_model.under(words[0])) > 1):
        return 0, cli_model.describe(command), ""
    if len(words) == 1 and words[0] in cli_model.WORDS:
        return 0, cli_model.describe_group(words[0]), ""
    return (2, "", unknown(words)) if words[0] in cli_model.WORDS else unknown_command(words[0])


def unknown_command(word):
    near = cli_model.closest(word, cli_model.WORDS)
    return 2, cli_model.overview(), f"unknown command '{terminal.clean(word)}'\n" + (f"The closest command is {near}.\n" if near else "")


def answer(argv, host):
    """(exit code, stdout, stderr) of an argument list that is no compatibility form."""
    if not argv:
        return 0, orientation(), ""
    if argv[0] in ("help", "--help"):
        return help_for([word for word in argv[1:] if word != "--help"])
    if argv == ["--version"]:
        return 0, version(), ""
    if argv[0] not in cli_model.WORDS:
        return unknown_command(argv[0])
    command, length = find(argv)
    if "--help" in argv:
        return help_for(argv[:length or 1])
    if command is None or command.kept:
        return 2, "", unknown(argv)
    try:
        options = cli_model.parse(command, argv[length:])
    except UsageError as error:
        return 2, "", terminal.message("usage", f"dramdpnd {command.path} was not run", terminal.clean(error), f"dramdpnd help {command.path}")
    quiet = options.quiet
    try:
        waiting = PROGRESS.get(command.path) or ("Checking the capsules" if getattr(options, "check", False) else None)
        with terminal.Progress(waiting or "", quiet or not waiting):
            code, data, text = handler(command)(options, host)
    except EvidenceError as error:
        form, use = (*command.recover, "prints the help")[:2]
        kind, code = ("failed", 1) if isinstance(error, Failure) else ("refused", 2)
        return code, "", terminal.message(kind, f"dramdpnd {command.path} stopped without a result", terminal.clean(error), f"dramdpnd {filled(form, command, options)} {use}")
    if getattr(options, "json", False):
        return code, terminal.envelope(command.schema, data), ""
    if getattr(options, "format", None):
        rows = next(value for value in data.values() if isinstance(value, list))
        return code, terminal.rows_as(options.format, rows, cli_model.ROWS[command.path]), ""
    hint = "".join(f"Next: dramdpnd {filled(form, command, options)}\n" for form in command.following) if not quiet and code == 0 and terminal.interactive(sys.stderr) and terminal.interactive(sys.stdout) else ""
    return code, terminal.printable(text or ""), hint


def internal(error):
    """One line about an unexpected error; the traceback goes to a file under runs/logs/."""
    text = "".join(traceback.format_exception(error))
    if os.environ.get("DRAMDPND_DEBUG") == "1":
        return text
    folder = ROOT / "runs/logs"
    target = folder / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{os.getpid()}.txt"
    try:
        if any(path.is_symlink() for path in (folder, folder.parent)):
            raise OSError("runs/logs leads elsewhere")
        folder.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", errors="backslashreplace")
        where = f"the traceback is in {target.relative_to(ROOT)}"
    except OSError:
        where = "the traceback could not be written; DRAMDPND_DEBUG=1 prints it"
    return f"internal error: {type(error).__name__}: {terminal.clean(error)}; {where}\n"


def main(argv, host):
    """Run an argument list that is no compatibility form, write its output and return the exit code."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        code, out, err = answer(argv, host)
    except KeyboardInterrupt:
        code, out, err = 130, "", "interrupted\n"
    except Exception as error:
        code, out, err = 70, "", internal(error)
    terminal.send(sys.stdout, out)
    terminal.send(sys.stderr, err)
    return code
