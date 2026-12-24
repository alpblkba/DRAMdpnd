"""Read and check the experiment definitions under experiments/ without generating or running anything."""
import json
import re
from pathlib import Path

import rules
from compare import flatten_yaml
from evidence import EvidenceError
from workspace import SOURCES

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENTS = ROOT / "experiments"
NAME = re.compile(r"[A-Za-z0-9_-]+")


def inside(path):
    """The path itself, refused when it or a symbolic link on its way leads out of experiments/."""
    if not path.resolve().is_relative_to(EXPERIMENTS.resolve()) or EXPERIMENTS.is_symlink():
        raise EvidenceError(f"{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path.name} leads out of experiments/")
    return path


def names():
    """(experiments, {entry: why it is left out}) from the directories that hold an experiment.json."""
    found, left = [], {}
    for path in sorted(EXPERIMENTS.iterdir()) if EXPERIMENTS.is_dir() else []:
        if (path / "experiment.json").is_file():
            try:
                if not NAME.fullmatch(path.name):
                    raise EvidenceError("its name holds characters other than letters, digits, underscore and hyphen")
                inside(path / "experiment.json")
                found.append(path.name)
            except EvidenceError as error:
                left[path.name] = str(error)
    return found, left


def read(name):
    """The parsed experiment.json of a named experiment."""
    if not NAME.fullmatch(name):
        raise EvidenceError(f"experiment name {name!r} holds characters other than letters, digits, underscore and hyphen")
    path = inside(EXPERIMENTS / name / "experiment.json")
    if not path.is_file():
        raise EvidenceError(f"no experiment named {name}")
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError, RecursionError) as error:
        raise EvidenceError(f"experiments/{name}/experiment.json is unreadable: {error}") from error


def check(name):
    """{valid, problems, missing_workloads, generator}: every problem that would stop a run of the definition, and apart from them the generated workloads that are not there yet."""
    out = {"experiment": name, "valid": False, "problems": [], "missing_workloads": [], "generator": None}
    try:
        definition = read(name)
    except EvidenceError as error:
        if isinstance(error.__cause__, (ValueError, RecursionError)):
            return out | {"problems": [str(error)]}
        raise
    if not isinstance(definition, dict):
        return out | {"problems": ["the definition is not a JSON object"]}
    problems, texts = out["problems"], lambda value: isinstance(value, list) and value != [] and all(isinstance(item, str) and item.isprintable() for item in value)
    if definition.get("artifact") not in list(SOURCES):  # a list compares by value, so an unhashable value is reported too
        problems.append(f"artifact {definition.get('artifact')!r} is not one of {', '.join(SOURCES)}")
    configurations = definition.get("configurations")
    if not texts(configurations):
        problems.append("configurations is not a list of names")
    for item in dict.fromkeys(configurations) if texts(configurations) else []:
        if configurations.count(item) > 1:
            problems.append(f"configuration {item} is listed {configurations.count(item)} times")
        if not NAME.fullmatch(item):
            problems.append(f"configuration name {item!r} holds characters other than letters, digits, underscore and hyphen")
        elif not inside(EXPERIMENTS / name / f"{item}.yaml").is_file():
            problems.append(f"configuration {item} has no file experiments/{name}/{item}.yaml")
        else:
            try:
                flatten_yaml((EXPERIMENTS / name / f"{item}.yaml").read_text())
            except (OSError, UnicodeError, EvidenceError) as error:
                problems.append(f"experiments/{name}/{item}.yaml: {error}")
    timeout = definition.get("timeout_seconds", 60)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 3600:
        problems.append("timeout_seconds must be an integer from 1 to 3600")
    generator, source, workloads = definition.get("generator"), definition.get("workload_dir"), definition.get("workloads")
    if not isinstance(generator, str) or not generator.isprintable() or not inside(ROOT / generator).is_file():
        problems.append(f"generator {generator!r} is not a file")
    else:
        out["generator"] = generator
    if not texts(workloads):
        problems.append("workloads is not a list of file names")
    if not isinstance(source, str) or not source.isprintable():
        problems.append("workload_dir is not a path")
    elif texts(workloads):
        out["missing_workloads"] = [item for item in workloads if not inside(ROOT / source / item).is_file()]
    return out | {"valid": not problems}


def differences(name, configurations):
    """[{key, values by configuration}] for the flattened keys whose values are not the same in every configuration; an absent key has the value null."""
    flat = {item: flatten_yaml(inside(EXPERIMENTS / name / f"{item}.yaml").read_text()) for item in configurations}
    keys = dict.fromkeys(key for values in flat.values() for key in values)
    return [{"key": key, "values": {item: values.get(key) for item, values in flat.items()}} for key in keys if len({values.get(key) for values in flat.values()}) > 1]


def named_by(register, name, configurations, key):
    """The register bindings whose locator names this configuration key, for information only. A locator is a source reference and no identity of a parameter."""
    verification, found = {rule["id"]: rule["verification"] for rule in register.get("rule", [])}, []
    for item in configurations:
        for parameter, binding in rules.bindings(register, name, item):
            place, _, setting = str(binding.get("locator", "")).rpartition(", ")
            if place.startswith(f"experiments/{name}/") and f"/{key}".endswith(f"/{setting}"):
                found.append({"configuration": item, "parameter": parameter["id"], "value": binding["value"], "rule": parameter.get("rule"), "verification": verification.get(parameter.get("rule")), "locator": binding["locator"]})
    return found
