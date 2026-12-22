"""Expectation records: load, register and evaluate one record against a capsule (docs/contracts/capsules.md).

The runner computes the expectation class from the register at evaluation time and never turns a simulator result into a pass or fail condition of its own.
"""
import hashlib
import importlib.util
import json
import operator
import re
import tomllib
from datetime import datetime
from pathlib import Path

import capsule
import evidence
import measures
import rules
from evidence import EvidenceError

ROOT = Path(__file__).resolve().parents[1]
EVALUATIONS = ROOT / "runs" / "evaluations"
BASES = ("verified", "secondary", "implementation", "derived")
REGISTRATIONS = ("retrospective", "prospective")
VERDICTS = ("satisfied_in_scope", "violated_in_run", "inconclusive", "not_supported")
CLASSES = ("independent", "implementation_consistency", "diagnostic")
COMPARATORS = {"equals": operator.eq, "at_least": operator.ge, "at_most": operator.le, "in": lambda found, allowed: found in allowed}
# Analysis parameters each definition's instance carries; a record that uses the definition declares them (docs/contracts/capsules.md).
ANALYSIS = {"abo_storm": ("G",), "mitigation_work": ("G",), "refresh_collision": ("W",)}
# A scope names an observed resource and interval; these words name mechanism outputs and may not define it.
OUTPUT_WORDS = re.compile(r"alert|crossing|target|recover|episode|storm|abo|rfm|mitigat", re.I)
MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class RecordError(EvidenceError):
    pass


def default_definitions():
    """Every definition a record may name, by the name its capsule instances carry."""
    import abo_analysis as a
    import episodes as e
    return {"abo_storm": a.STORM, "mitigation_work": a.MITIGATION_WORK, "stimulus_rows": a.STIMULUS_ROWS, "mapping_support": a.MAPPING_SUPPORT, "act_row_containment": a.ACT_ROW_CONTAINMENT,
            "ordered_input": a.ORDERED_INPUT, "bank_exclusivity": a.BANK_EXCLUSIVITY, "abo_delay": a.ABO_DELAY, "rank_offsets": a.RANK_OFFSETS, "refresh_phase": a.REFRESH_PHASE,
            "refab_rank_offset": a.REFAB_RANK_OFFSET, "refresh_collision": a.REFRESH_COLLISION, "recovery_classification": a.RECOVERY_CLASSIFICATION,
            "recovery_latency": e.RECOVERY_LATENCY, "alert_latency": e.ALERT_LATENCY}


def timestamp(value, what):
    """An offset-aware datetime from a TOML datetime or an ISO 8601 string."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError as error:
            raise RecordError(f"{what} is not an ISO 8601 time: {error}") from error
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise RecordError(f"{what} needs a date, a time and a UTC offset")
    return value


def load(path, definitions=None, register=None):
    """Parse and check one record; every problem is reported together, and an applicability condition that reads an output is rejected here."""
    path = Path(path)
    defs = definitions or default_definitions()
    register = register if register is not None else rules.load()
    try:
        record = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise RecordError(f"{path.name}: unreadable record: {error}") from error
    problems = []
    need = {"id": str, "version": int, "statement": str, "diagnostic": bool, "registration": str, "experiment": str, "configurations": list, "rests_on": list, "measure": list, "predicate": str, "tolerance": dict, "failure_interpretation": str}
    problems += [f"{key} is missing or not a {kind.__name__}" for key, kind in need.items() if not isinstance(record.get(key), kind) or isinstance(record.get(key), bool) != (kind is bool)]
    if problems:
        raise RecordError(f"{path.name}: " + "; ".join(problems))
    if record["registration"] not in REGISTRATIONS:
        problems.append(f"registration must be one of {', '.join(REGISTRATIONS)}")
    try:
        timestamp(record.get("registered_at"), "registered_at")
    except RecordError as error:
        problems.append(str(error))
    if not record["configurations"] or not all(isinstance(item, str) for item in record["configurations"]):
        problems.append("configurations names at least one experiment configuration")
    if not {"kind", "justification"} <= set(record["tolerance"]):
        problems.append("tolerance needs a kind and a justification")
    rule_ids = {rule["id"]: rule for rule in register.get("rule", [])}
    sources = {source["id"]: source for source in register.get("source", [])}
    parameters = {item["id"] for item in register.get("parameter", [])}
    if not record["rests_on"]:
        problems.append("rests_on names at least one rule; an empty declaration cannot establish any class")
    for number, entry in enumerate(record["rests_on"], 1):
        where = f"rests_on {number}"
        if entry.get("rule") not in rule_ids:
            problems.append(f"{where}: {entry.get('rule')!r} is not a registered rule")
            continue
        if not isinstance(entry.get("answer"), str) or not entry["answer"].strip():
            problems.append(f"{where}: the assumed answer is missing")
        if entry.get("basis") not in BASES:
            problems.append(f"{where}: basis must be one of {', '.join(BASES)}")
        verification = rule_ids[entry["rule"]]["verification"]
        if entry.get("basis") == "verified" and verification != "verified":
            problems.append(f"{where}: a verified basis needs a verified rule; {entry['rule']} is {verification}")
        if entry.get("basis") == "derived" and verification != "derived":
            problems.append(f"{where}: a derived basis needs a rule whose derivation the register records; {entry['rule']} is {verification}")
        if entry.get("basis") == "implementation" and (sources.get(entry.get("tree"), {}).get("kind") != "simulator_tree" or entry.get("tree") not in {item.get("tree") for item in rule_ids[entry["rule"]].get("implementation", [])}):
            problems.append(f"{where}: an implementation basis names a registered simulator tree with an implementation record of that rule")
        if entry.get("basis") == "secondary" and entry.get("source") not in {item.get("source") for item in rule_ids[entry["rule"]].get("secondary", [])}:
            problems.append(f"{where}: a secondary basis names a secondary source of that rule")
    for item in record.get("parameter", []):
        if item.get("name") not in parameters:
            problems.append(f"parameter {item.get('name')!r} is not a registered parameter")
        if ("value" in item) == bool(item.get("binding")):
            problems.append(f"parameter {item.get('name')!r} has either a value or binding = true")
        if not str(item.get("justification", "")).strip():
            problems.append(f"parameter {item.get('name')!r} has no justification")
    analysis = record.get("analysis", {})
    for name, item in analysis.items():
        if name not in ("G", "W"):
            problems.append(f"analysis parameter {name!r} is neither G nor W")
            continue
        default = name == "G" and item.get("basis") == "default_tREFI"
        if not default and (not isinstance(item.get("value"), int) or isinstance(item.get("value"), bool) or item["value"] < 1):
            problems.append(f"analysis {name} has a positive integer value" + (" or basis = \"default_tREFI\"" if name == "G" else "; W has no default"))
        if not str(item.get("justification", "")).strip():
            problems.append(f"analysis {name} has no justification")
    keys = {}
    for item in record["measure"]:
        name, key = item.get("name"), item.get("key")
        if not isinstance(key, str) or key in keys:
            problems.append(f"measure key {key!r} is missing or repeated")
            continue
        keys[key] = item
        if name not in defs:
            problems.append(f"measure {key}: {name!r} is not a known definition")
            continue
        if not isinstance(item.get("version"), str) or not isinstance(item.get("parameters", {}), dict):
            problems.append(f"measure {key}: version is a string and parameters a table")
        if set(item.get("parameters", {})) & {"G", "G_basis", "W"}:
            problems.append(f"measure {key}: G and W come from the record's analysis declaration")
        problems += [f"measure {key}: {name} depends on {needed}, which the record does not declare" for needed in ANALYSIS.get(name, ()) if needed not in analysis]
    for number, condition in enumerate(record.get("applicability", []), 1):
        problems += [f"applicability {number}: {problem}" for problem in condition_problems(condition, keys, defs)]
    if record["registration"] == "prospective" and analysis.get("G", {}).get("basis") == "default_tREFI":
        problems.append("a prospective record declares G; the tREFI default is exploratory and never registered")
    pairs = record.get("pairs")
    if len(record["configurations"]) > 1 and pairs is None:
        problems.append("a record over several configurations declares the pairs that connect them")
    if pairs is not None:
        import compare
        covered = {name for pair in pairs.get("configurations", []) if isinstance(pair, list) for name in pair}
        if covered != set(record["configurations"]):
            problems.append(f"pairs leave configurations without a comparison: {', '.join(sorted(set(record['configurations']) - covered))}")
        if not all(isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1] and set(pair) <= set(record["configurations"]) for pair in pairs.get("configurations", [])) or not pairs.get("configurations"):
            problems.append("pairs.configurations lists pairs of two different configurations of the record")
        listed = [tuple(pair) for pair in pairs.get("configurations", []) if isinstance(pair, list)]
        problems += [f"pair {a}:{b} is declared twice" for a, b in sorted({pair for pair in listed if listed.count(pair) > 1})]
        problems += [f"pairs.depends_on: {item!r} is not a comparison contract field" for item in pairs.get("depends_on", []) if item not in compare.FIELDS]
    module, _, function = record["predicate"].partition(":")
    if not MODULE.fullmatch(module) or not MODULE.fullmatch(function) or not (path.parent / f"{module}.py").is_file():
        problems.append("predicate is module:function with module.py beside the record")
    if problems:
        raise RecordError(f"{path.name}: " + "; ".join(problems))
    return record | {"_path": str(path)}


def condition_problems(condition, keys, defs):
    """An applicability condition reads an input measure or declared configuration, with a scope that no output defines."""
    problems = []
    reads, scope = condition.get("reads"), condition.get("scope")
    if condition.get("comparator") not in COMPARATORS or "value" not in condition:
        problems.append(f"comparator is one of {', '.join(COMPARATORS)} with a value")
    if not isinstance(scope, dict) or not isinstance(scope.get("resource"), str) or not scope["resource"].strip():
        return problems + ["scope declares a resource and an interval"]
    interval = scope.get("interval")
    if not (interval in ("whole_run", "stimulus") or (isinstance(interval, list) and len(interval) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in interval) and 0 <= interval[0] < interval[1])):
        problems.append("scope.interval is whole_run, stimulus or [start, end) in controller cycles")
    outputs = {name for name, spec in defs.items() if spec.get("role") == "output"}
    if OUTPUT_WORDS.search(scope["resource"]) or any(name in scope["resource"] for name in outputs):
        problems.append(f"scope resource {scope['resource']!r} is defined through a mechanism output")
    if reads == "configuration":
        if not isinstance(condition.get("key"), str):
            problems.append("a configuration condition names its flattened key")
        return problems
    if reads != "measure":
        return problems + ["reads is measure or configuration"]
    measure = keys.get(condition.get("measure"))
    if measure is None:
        return problems + [f"measure {condition.get('measure')!r} is not one of the record's measures"]
    spec = defs.get(measure.get("name"), {})
    if spec.get("role") != "input":
        problems.append(f"reads {measure.get('name')}, an output; applicability reads only inputs and declared configuration")
    if measure.get("name") == "bank_exclusivity":
        problems.append("workload-level bank exclusivity is a reported fact, never an applicability condition")
    window = measure.get("parameters", {}).get("window")
    if window is not None and window != interval:
        problems.append(f"scope interval {interval!r} differs from the measure's window {window!r}")
    if not isinstance(condition.get("field"), (str, list)):
        problems.append("a measure condition names the field it reads")
    return problems


def closure(rule_id, rule_ids):
    """The rule and every rule it reaches over depends_on."""
    seen, todo = [], [rule_id]
    while todo:
        current = todo.pop()
        if current in seen or current not in rule_ids:
            continue
        seen.append(current)
        todo += rule_ids[current].get("depends_on", [])
    return seen


def trees_of(manifest, register):
    """T: the registered simulator trees whose runs the capsule contains, matched by revision prefix."""
    found = {}
    for run in manifest["runs"]:
        revision = run.get("simulator_revision") or ""
        found[run["run_id"]] = next((source["id"] for source in register.get("source", []) if source.get("kind") == "simulator_tree" and rules.known(source.get("revision", "")) and revision.startswith(source["revision"])), None)
    return found


def resolve_parameters(record, register, runs, tree_of):
    """Each record parameter per run: its value, or the one register binding for the run's tree, experiment and configuration. No fallback."""
    declared = {item["id"]: item for item in register.get("parameter", [])}
    out, bindings = {}, []
    for run in runs:
        configuration = run["experiment"]["configuration"]
        values = {}
        for item in record.get("parameter", []):
            if "value" in item:
                values[item["name"]] = item["value"]
                continue
            matches = [binding for binding in declared[item["name"]].get("binding", []) if binding.get("tree") == tree_of[run["run_id"]] and binding.get("experiment") == run["experiment"]["name"] and configuration in binding.get("configurations", [])]
            if len(matches) != 1:
                raise RecordError(f"parameter {item['name']} has {'no' if not matches else 'an ambiguous'} binding for {tree_of[run['run_id']]}, {run['experiment']['name']}, {configuration} ({len(matches)} matches)")
            values[item["name"]] = matches[0]["value"]
            bindings.append({"parameter": item["name"], "configuration": configuration} | matches[0])
        out[configuration] = values
    return out, bindings


def classify(record, register, trees, bindings, unregistered=()):
    """Expectation classes (docs/contracts/capsules.md): implementation_consistency when the record rests on the tested trees, or when a run's tree is unknown; otherwise independent. Diagnostic records are declared."""
    rule_ids = {rule["id"]: rule for rule in register.get("rule", [])}
    reasons, qualifiers, jedec = [], [], {}
    reasons += [f"run {run}: its simulator revision matches no registered tree, so independence of it cannot be established" for run in unregistered]
    for entry in record["rests_on"]:
        rule = rule_ids[entry["rule"]]
        if entry["basis"] == "implementation" and entry.get("tree") in trees:
            reasons.append(f"{entry['rule']}: the assumed answer rests on the implementation of {entry['tree']}")
        if entry["basis"] == "secondary" and trees:
            # Only "independent: ..." naming every tree in T establishes independence; "dependent: ..." establishes dependence; anything else is unknown.
            relation = str(next((item.get("independent_of", "") for item in rule.get("secondary", []) if item.get("source") == entry.get("source")), ""))
            kind = relation.partition(":")[0].strip()
            unestablished = sorted(tree for tree in trees if kind != "independent" or tree not in relation)
            if kind == "dependent":
                reasons.append(f"{entry['rule']}: secondary source {entry['source']} depends on another source: {relation}")
            elif unestablished:
                reasons.append(f"{entry['rule']}: secondary source {entry['source']} has unknown independence of {', '.join(unestablished)}")
        for reached in closure(entry["rule"], rule_ids):
            item = rule_ids[reached]
            tested = (set(item.get("verified_against", [])) | {primary.get("source") for primary in item.get("primary", [])}) & trees
            if item["defined_by"] == "controller_policy" and tested:
                reasons.append(f"{reached}: a controller policy of {', '.join(sorted(tested))}" + ("" if reached == entry["rule"] else f", reached from {entry['rule']} through depends_on"))
            if item["defined_by"] == "experiment" and tested:
                qualifiers.append({"input_established_through": sorted(tested), "rule": reached})
            if item["defined_by"] == "jedec":
                jedec[reached] = item["verification"]
    for binding in bindings:
        if binding["tree"] in trees and set(binding.get("provenance", [])) & {"pinned_source", "run_output"}:
            reasons.append(f"parameter {binding['parameter']} for {binding['configuration']}: binding provenance {', '.join(sorted(set(binding['provenance']) & {'pinned_source', 'run_output'}))} from {binding['tree']}")
    unique = list(dict.fromkeys(reasons))
    computed = "implementation_consistency" if unique else "independent"
    return {"expectation_class": "diagnostic" if record["diagnostic"] else computed, "class_reasons": unique or ["no rests_on entry, closure rule, bound parameter or run rests on a tree in the capsule"],
            "would_be_class": computed, "qualifiers": qualifiers, "jedec_rules": dict(sorted(jedec.items()))}


def assumed_answers(record, register):
    rule_ids = {rule["id"]: rule for rule in register.get("rule", [])}
    return [{"rule": entry["rule"], "answer": entry["answer"], "basis": entry["basis"], "verification": rule_ids[entry["rule"]]["verification"],
             "presented_as": "assumed and pending; not a fact" if rule_ids[entry["rule"]]["verification"] == "pending" else "assumed"} | {key: entry[key] for key in ("tree", "source") if key in entry} for entry in record["rests_on"]]


def expected_parameters(record, item):
    """The parameters a record measure's instance carries: its own, plus G and G_basis or W from the analysis declaration."""
    out = dict(item.get("parameters", {}))
    analysis = record.get("analysis", {})
    if "G" in ANALYSIS.get(item["name"], ()):
        default = analysis["G"].get("basis") == "default_tREFI"
        out |= {"G": None if default else analysis["G"]["value"], "G_basis": "default_tREFI" if default else "explicit"}
    if "W" in ANALYSIS.get(item["name"], ()):
        out["W"] = analysis["W"]["value"]
    return out


def environment():
    """Where the snapshot reads experiments and the simulator; tests replace it."""
    import workspace
    return {"experiments": ROOT / "experiments", "root": ROOT, "sources": workspace.SOURCES}


def snapshot(record, definitions=None, register=None, register_path=None, env=None, comparisons=None):
    """The registration snapshot's elements and their SHA-256. G under the tREFI default enters by name, since its value is only known from a run."""
    from compare import flatten_yaml
    defs = definitions or default_definitions()
    register_path = Path(register_path or rules.REGISTER)
    register = register if register is not None else rules.load(register_path)
    env = env or environment()
    path = Path(record["_path"])
    folder = env["experiments"] / record["experiment"]
    try:
        experiment = json.loads((folder / "experiment.json").read_text())
        configurations = {name: capsule.digest(flatten_yaml((folder / f"{name}.yaml").read_text())) for name in record["configurations"]}
        stimuli = {name: evidence.sha256(env["root"] / experiment["workload_dir"] / name) for name in experiment["workloads"]}
        source = env["sources"][experiment["artifact"]]
        simulator = {"artifact": experiment["artifact"], "revision": source["revision"], "executable_sha256": evidence.sha256(env["root"] / source["binary"])}
        predicate_source = evidence.sha256(path.parent / f"{record['predicate'].partition(':')[0]}.py")
    except (OSError, KeyError, json.JSONDecodeError) as error:
        raise RecordError(f"snapshot inputs of experiment {record['experiment']} are unreadable: {error}") from error
    comparisons = comparisons if comparisons is not None else default_comparisons()
    rule_ids = {rule["id"]: rule for rule in register.get("rule", [])}
    cited = sorted({reached for entry in record["rests_on"] for reached in closure(entry["rule"], rule_ids)})
    instances = {}
    for item in record["measure"]:
        parameters = expected_parameters(record, item)
        if parameters.get("G_basis") == "default_tREFI":
            parameters["G"] = "default_tREFI"
        instances[item["key"]] = measures.instance(item["name"], defs[item["name"]], **parameters)
    elements = {"record": capsule.digest({key: value for key, value in record.items() if not key.startswith("_")}), "identity": {"id": record["id"], "version": record["version"]},
                "predicate_source": predicate_source, "configurations": configurations, "stimuli": stimuli, "simulator": simulator, "definitions": instances,
                "analysis": {name: item.get("value", item.get("basis")) for name, item in sorted(record.get("analysis", {}).items())},
                "components": {item["key"]: component_identity(comparisons.get(item["name"])) for item in record["measure"]},
                "register": {"sha256": evidence.sha256(register_path), "version": register["register"]["version"], "rules": {rule: rule_ids[rule]["version"] for rule in cited}}}
    return {"record": record["id"], "record_version": record["version"], "registered_at": str(record["registered_at"]), "elements": elements, "snapshot_sha256": capsule.digest(elements)}


def snapshot_path(record):
    path = Path(record["_path"])
    return path.with_name(f"{path.stem}.v{record['version']}.snapshot.json")


def register_record(record, **options):
    """Write the snapshot beside the record; an existing snapshot is never overwritten."""
    target = snapshot_path(record)
    if target.exists():
        raise RecordError(f"{target.name} exists; a registration is never overwritten, so increment the record version")
    data = snapshot(record, **options)
    target.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    return target, data


def registration_entry(path):
    """The run metadata field --registration writes: the snapshot's hash and record, read from a snapshot file."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise RecordError(f"registration snapshot unreadable: {error}") from error
    if not re.fullmatch(r"[0-9a-f]{64}", str(data.get("snapshot_sha256"))) or not isinstance(data.get("record"), str):
        raise RecordError("registration snapshot lacks a SHA-256 and a record id")
    return {"snapshot_sha256": data["snapshot_sha256"], "record": data["record"], "record_version": data.get("record_version")}


def run_index():
    """Every recorded run's start, canonical configuration hash and stimulus hashes, from metadata only."""
    out = []
    for run in evidence.discover():
        metadata, error = evidence.load_metadata(run)
        if error or not isinstance(metadata, dict) or not metadata.get("started_at"):
            continue
        try:
            out.append({"run_id": run.name, "started_at": metadata["started_at"], "configuration_sha256": capsule.configuration_hash(run, metadata), "stimulus_sha256": {item["file"]: item["sha256"] for item in metadata.get("workloads", [])}})
        except (EvidenceError, OSError, KeyError, TypeError):
            continue
    return out


def stored_snapshot(record):
    """The snapshot written at registration and the problems with it: absent, unreadable, not matching its own hash, or registered for another record or version."""
    path = snapshot_path(record)
    if not path.is_file():
        return None, ["no registration snapshot beside the record"]
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        return None, [f"registration snapshot unreadable: {error}"]
    if not isinstance(data, dict) or not isinstance(data.get("elements"), dict) or data.get("snapshot_sha256") != capsule.digest(data["elements"]):
        return None, ["registration snapshot does not match its own SHA-256"]
    if (data.get("record"), data.get("record_version")) != (record["id"], record["version"]) or data["elements"].get("identity") != {"id": record["id"], "version": record["version"]}:
        return None, [f"registration snapshot belongs to {data.get('record')} version {data.get('record_version')}"]
    return data, []


def prospective_problems(record, stored, runs, index):
    """Prospective registration: each run names this record's snapshot, matches its revision, executable, configuration and stimuli, started after registered_at, and no earlier run had the same configuration and stimuli."""
    problems = []
    registered = timestamp(record["registered_at"], "registered_at")
    elements = stored["elements"]
    for run in runs:
        name, configuration = run["run_id"], run["experiment"]["configuration"]
        entry = run.get("registration") or {}
        if entry.get("snapshot_sha256") != stored["snapshot_sha256"] or (entry.get("record"), entry.get("record_version")) != (record["id"], record["version"]):
            problems.append(f"run {name}: metadata does not name snapshot {stored['snapshot_sha256'][:12]} of {record['id']} version {record['version']}")
        if timestamp(run.get("started_at"), f"started_at of {name}") <= registered:
            problems.append(f"run {name} started at {run.get('started_at')}, not after registered_at")
        if not str(run.get("simulator_revision", "")).startswith(elements["simulator"]["revision"]) or run.get("simulator_sha256") != elements["simulator"]["executable_sha256"]:
            problems.append(f"run {name}: simulator revision or executable differs from the snapshot")
        if run.get("configuration_sha256") != elements["configurations"].get(configuration) or run.get("stimulus_sha256") != elements["stimuli"]:
            problems.append(f"run {name}: configuration or stimuli differ from the snapshot")
        earlier = [item["run_id"] for item in index if item["run_id"] != name and item["configuration_sha256"] == run.get("configuration_sha256") and item["stimulus_sha256"] == run.get("stimulus_sha256") and timestamp(item["started_at"], "started_at") < registered]
        if earlier:
            problems.append(f"run {name}: runs with the same configuration and stimuli started before registered_at: {', '.join(sorted(earlier))}")
    return problems


def field(value, path):
    for part in [path] if isinstance(path, str) else path:
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def predicate(record):
    module, _, function = record["predicate"].partition(":")
    location = Path(record["_path"]).parent / f"{module}.py"
    spec = importlib.util.spec_from_file_location(f"atlas_predicate_{hashlib.sha256(str(location).encode()).hexdigest()[:12]}", location)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return getattr(loaded, function)


def component_identity(comparison):
    """What the snapshot binds of one measure's comparison definition: its measure, specification hash and the parser, timing, episode and definition hashes it uses."""
    return None if comparison is None else {"measure": comparison["measure"], "spec": measures.spec_hash(comparison["spec"]), "hashes": comparison["hashes"]}


def default_comparisons():
    """Per record definition: the comparison measure that carries its pair validity, that measure's specification and the component hashes it uses."""
    import compare
    tables = compare.MEASURES | compare.EPISODE_MEASURES | compare.REQUEST_MEASURES | compare.ANALYSIS_MEASURES
    hashes = compare.definitions()
    names = {name: {"abo_storm": "storms"}.get(name, name) for name in default_definitions()}
    return {name: {"measure": measure, "spec": tables[measure], "hashes": {key: hashes[key] for key in compare.USES[measure]}} for name, measure in names.items() if measure in tables}


def assessment(item):
    return item.get("assessment") if isinstance(item, dict) else None


def pair_problems(record, pair, comparisons):
    """Per record measure, the stored pair validity: present, computed under the current comparison definitions, controlled, and consistent with the stored contract over the measure's own depends_on. Returns (verdict, reason, details) or None."""
    stored = pair.get("analysis_measures", {}) | pair.get("measures", {})
    contract = pair["contract"]
    evidence_items = contract.get("measurement_equivalence", {}).get("evidence")
    equivalence = evidence_items[0].get("measures", {}) if isinstance(evidence_items, list) and evidence_items and isinstance(evidence_items[0], dict) else {}
    mismatch, open_measures = [], []
    for item in record["measure"]:
        current = comparisons.get(item["name"])
        if current is None:
            return "not_supported", "comparison_unavailable", [f"{item['name']} has no comparison definition, so no pair validity applies"]
        validity = stored.get(current["measure"])
        if not isinstance(validity, dict):
            return "inconclusive", "pair_measure_not_controlled", [f"{pair['a']}:{pair['b']} stores no validity for {current['measure']}"]
        spec_hash = measures.spec_hash(current["spec"])
        if validity.get("version_hash") != spec_hash or validity.get("definition_hashes") != current["hashes"] or equivalence.get(current["measure"]) != spec_hash:
            mismatch.append(f"{pair['a']}:{pair['b']} {current['measure']}: stored measurement equivalence or definition hashes differ from the current definitions")
        elif validity.get("claim_level") != "controlled":
            open_measures.append(f"{pair['a']}:{pair['b']} {current['measure']}: claim level {validity.get('claim_level')}; " + "; ".join(validity.get("reasons", [])))
        else:
            # observation_equivalence is assessed per measure over the event kinds it observes (compare.validity), so the measure's own record decides it.
            own = contract | ({"observation_equivalence": validity["observation_equivalence"]} if isinstance(validity.get("observation_equivalence"), dict) else {})
            blocking = [f"{name}: {assessment(own.get(name))}" for name in current["spec"].get("depends_on", []) if assessment(own.get(name)) != "satisfied"]
            if blocking:
                open_measures.append(f"{pair['a']}:{pair['b']} {current['measure']}: stored claim level controlled contradicts " + "; ".join(blocking))
    if mismatch:
        return "not_supported", "definition_mismatch", mismatch
    if open_measures:
        return "inconclusive", "pair_measure_not_controlled", open_measures
    extra = [f"{pair['a']}:{pair['b']} {name}: {assessment(contract.get(name))}" for name in (record.get("pairs") or {}).get("depends_on", []) if assessment(contract.get(name)) != "satisfied"]
    return ("inconclusive", "pair_field_not_satisfied", extra) if extra else None


def evaluate(record, folder, definitions=None, register=None, register_path=None, identity=capsule.native_identity, index=None, env=None, comparisons=None):
    """Evaluate one loaded record against capsule `folder` in the order of the capsule contract; the first failing step decides the verdict."""
    defs = definitions or default_definitions()
    register_path = register_path or rules.REGISTER
    register = register if register is not None else rules.load(register_path)
    comparisons = comparisons if comparisons is not None else default_comparisons()
    folder = Path(folder)
    out = {"record": record["id"], "record_version": record["version"], "statement": record["statement"], "diagnostic": record["diagnostic"], "verdict": None, "reason": None, "detail": [],
           "registration": record["registration"], "registration_notes": [], "exploratory": False, "confirmatory": False, "claim_level": None, "limitations": [], "assumed_answers": assumed_answers(record, register)}

    def finish(verdict, reason, detail=()):
        if not out.get("registration_checked") and out["registration"] == "prospective":
            out.update(registration="retrospective", registration_notes=["prospective registration not verified: the evaluation stopped before step 2"])
        if record["diagnostic"] and verdict in ("satisfied_in_scope", "violated_in_run"):
            raise AssertionError("a diagnostic record never produces a verdict")
        out.update(verdict=verdict, reason=reason, detail=list(detail))
        if out["exploratory"] and out["registration"] == "prospective":
            out.update(registration="retrospective", registration_notes=out["registration_notes"] + ["demoted from prospective: the evaluation is exploratory"])
        out["claim_level"] = "exploratory" if out["exploratory"] or out["limitations"] else "controlled"
        out["confirmatory"] = out["registration"] == "prospective" and out["claim_level"] == "controlled" and verdict in ("satisfied_in_scope", "violated_in_run")
        return out

    # 1. Capsule and evidence, before any other input is read.
    state = capsule.check(folder, identity)
    out["capsule"] = {key: state.get(key) for key in ("status", "capsule_id", "manifest_sha256", "documentation", "annotations_sha256", "native_verification")}
    if state["status"] != "VALID":
        return finish("not_supported", "capsule_invalid", state["issues"])
    out["limitations"] += state.get("limitations", [])
    manifest = capsule.load_manifest(folder)
    current_register = capsule.register_state(register_path)
    out["register"] = {"capsule": {key: manifest["register"].get(key) for key in ("sha256", "version", "contract")}, "evaluation": {key: current_register.get(key) for key in ("sha256", "version", "contract")},
                       "same": manifest["register"].get("sha256") == current_register["sha256"], "rule_versions_changed": sorted(rule for rule, version in current_register["rules"].items() if manifest["register"]["rules"].get(rule, version) != version)}
    tree_of = trees_of(manifest, register)
    runs = [run for run in manifest["runs"] if run["experiment"].get("name") == record["experiment"] and run["experiment"].get("configuration") in record["configurations"]]
    selected = {name: [run["run_id"] for run in runs if run["experiment"]["configuration"] == name] for name in record["configurations"]}
    missing = [name for name, found in selected.items() if not found]
    if missing:
        return finish("not_supported", "run_absent", [f"the capsule has no run of {name}" for name in missing])
    # Values, statuses and parameters are indexed by configuration, so a second run of one configuration would replace the first.
    repeated = [f"{record['experiment']}/{name}: {len(found)} runs ({', '.join(found)}); exactly one run per experiment and configuration is evaluated" for name, found in selected.items() if len(found) > 1]
    if repeated:
        return finish("not_supported", "run_ambiguous", repeated)
    selected = {name: found[0] for name, found in selected.items()}
    trees = {tree_of[run["run_id"]] for run in runs if tree_of[run["run_id"]]}
    parameters, bindings = resolve_parameters(record, register, runs, tree_of)
    out |= classify(record, register, trees, bindings, [run["run_id"] for run in runs if not tree_of[run["run_id"]]])
    out["parameters"] = parameters
    absent_trees = [f"{entry['rule']}: implementation basis {entry['tree']} is not a tree of this capsule's runs" for entry in record["rests_on"] if entry["basis"] == "implementation" and entry.get("tree") not in trees]
    if absent_trees:
        return finish("not_supported", "source_mismatch", absent_trees)
    # 2. Registration: verified only for a prospective record; a retrospective record is evaluated from the stored evidence.
    stored, problems = stored_snapshot(record)
    out["registered_snapshot_sha256"] = stored["snapshot_sha256"] if stored else None
    try:
        current = snapshot(record, defs, register, register_path, env, comparisons)
        out["snapshot_sha256"] = current["snapshot_sha256"]
        if stored and current["snapshot_sha256"] != stored["snapshot_sha256"]:
            problems.append("snapshot changed since registration: " + ", ".join(sorted(key for key in current["elements"] if current["elements"][key] != stored["elements"].get(key))))
    except RecordError as error:
        out["snapshot_sha256"] = None
        problems.append(f"snapshot not recomputed: {error}")
    if record["registration"] == "prospective":
        problems += prospective_problems(record, stored, runs, run_index() if index is None else index) if stored else []
        if problems:
            out["registration"] = "retrospective"
            problems = ["demoted from prospective: " + "; ".join(problems)]
    out["registration_notes"] = problems
    out["registration_checked"] = True
    # 3. Definitions: the capsule-time components of each measure, then each measure of each run under the record's version and instance hash.
    components = manifest["definitions"]["components"]
    stale = []
    for item in record["measure"]:
        current_hashes = (comparisons.get(item["name"]) or {}).get("hashes")
        if current_hashes is None:
            stale.append(f"{item['key']}: no component definition is known for {item['name']}, so its capsule-time components cannot be checked")
        else:
            stale += [f"{item['key']}: component {key} was {str(components.get(key))[:12]} when the capsule was built and is {value[:12]} now" for key, value in sorted(current_hashes.items()) if components.get(key) != value]
    if stale:
        return finish("not_supported", "definition_mismatch", stale)
    values, statuses = {}, {}
    for run in runs:
        configuration = run["experiment"]["configuration"]
        stored_outputs = json.loads((folder / f"outputs/{run['run_id']}.json").read_text())
        values[configuration], statuses[configuration] = {}, {}
        for item in record["measure"]:
            wanted = expected_parameters(record, item)
            default = wanted.get("G_basis") == "default_tREFI"
            match = [key for key, entry in stored_outputs.items() if entry["instance"]["definition"] == item["name"] and {k: v for k, v in entry["instance"]["parameters"].items() if not (default and k == "G")} == {k: v for k, v in wanted.items() if not (default and k == "G")}]
            if len(match) != 1:
                return finish("not_supported", "definition_mismatch", [f"{configuration}: the capsule has {len(match)} instances of {item['name']} with parameters {wanted}"])
            if default:
                wanted["G"] = stored_outputs[match[0]]["instance"]["parameters"].get("G")
                out["exploratory"] = True
            spec = defs[item["name"]]
            if item["version"] != spec["version"]:
                return finish("not_supported", "definition_mismatch", [f"{item['key']}: the record names {item['name']} {item['version']}, the current definition is {spec['version']}"])
            try:
                output = capsule.read_output(folder, run["run_id"], match[0], measures.instance(item["name"], spec, **wanted))
            except capsule.CapsuleError as error:
                return finish("not_supported", "definition_mismatch", [str(error)])
            values[configuration][item["key"]], statuses[configuration][item["key"]] = output["value"], output
    # 4. Capability.
    absent = [f"{configuration} {key}: {output['reason']}" for configuration, items in statuses.items() for key, output in items.items() if output["status"] == "not_modeled"]
    if absent:
        return finish("not_supported", "capability_absent", absent)
    # 5. Pairs: every declared pair, with per-measure validity derived from the measures the record reads.
    if record.get("pairs"):
        declared = {(pair["a"], pair["b"]) for pair in manifest["pairs"]}
        for a, b in record["pairs"]["configurations"]:
            # The stored pair must join exactly the selected runs; the capsule check refuses repeated pairs and self-comparisons.
            if (selected[a], selected[b]) not in declared:
                return finish("not_supported", "pair_absent", [f"the capsule declares no pair {a}:{b} of runs {selected[a]}:{selected[b]}"])
            pair = json.loads((folder / f"pairs/{selected[a]}__{selected[b]}.json").read_text()) | {"a": selected[a], "b": selected[b]}
            failed = pair_problems(record, pair, comparisons)
            if failed:
                return finish(*failed)
    # 6. Applicability: inputs and declared configuration only; nothing defaults to true.
    results, unknown, false = [], [], []
    for number, condition in enumerate(record.get("applicability", []), 1):
        for run in runs:
            configuration = run["experiment"]["configuration"]
            if condition["reads"] == "configuration":
                found = json.loads((folder / f"configuration/{run['run_id']}.json").read_text()).get(condition["key"])
                status = "observed"
            else:
                output = statuses[configuration][condition["measure"]]
                status, found = output["status"], field(output["value"], condition["field"])
            if status == "inconclusive":
                result = "inconclusive"
            elif found is None:
                result = "unknown"
            else:
                result = "true" if COMPARATORS[condition["comparator"]](found, condition["value"]) else "false"
            results.append({"condition": number, "configuration": configuration, "result": result, "evidence": {"status": status, "read": found, "scope": condition["scope"], "reads": condition.get("measure", condition.get("key"))}})
            if result == "false":
                false.append(f"condition {number} on {configuration}: false")
            elif result != "true":
                unknown.append(f"condition {number} on {configuration}: {result}")
    out["applicability"] = results
    if false:
        return finish("not_supported", "applicability_false", false)
    if unknown:
        return finish("inconclusive", "applicability_unknown", unknown)
    # 7. Parameters: G under the tREFI default marked the evaluation exploratory in step 3.
    # 8. Predicate or residual.
    unavailable = [f"{configuration} {key}: {output['status']} ({output['reason']})" for configuration, items in statuses.items() for key, output in items.items() if output["status"] == "inconclusive"]
    if unavailable:
        return finish("inconclusive", "measure_inconclusive", unavailable)
    analysis = {name: (item.get("value") if name != "G" or item.get("basis") != "default_tREFI" else "default_tREFI") for name, item in record.get("analysis", {}).items()}
    returned = predicate(record)(values, out["parameters"], analysis, record["tolerance"])
    if record["diagnostic"]:
        if not isinstance(returned, dict) or "residual" not in returned or "status" not in returned:
            raise RecordError("a residual function returns a dict with residual and status")
        out["residual"] = returned
        return finish(None, "diagnostic_residual")
    if not isinstance(returned, bool):
        raise RecordError("a predicate returns True or False")
    # 9. Classification was computed in step 1 from the register at evaluation time.
    return finish("satisfied_in_scope" if returned else "violated_in_run", "predicate")


def tier(result):
    if result["diagnostic"]:
        return "diagnostic"
    if result["exploratory"] or result["claim_level"] == "exploratory":
        return "exploratory"
    return "confirmatory" if result["confirmatory"] else "retrospective"


def summary(evaluations):
    """Counts per tier (confirmatory, retrospective, exploratory, diagnostic) and per verdict, each kept apart."""
    out = {name: {verdict: 0 for verdict in VERDICTS} for name in ("confirmatory", "retrospective", "exploratory")} | {"diagnostic": {"residual": 0, "stopped": 0}}
    for result in evaluations:
        if result["diagnostic"]:
            out["diagnostic"]["residual" if "residual" in result else "stopped"] += 1
        else:
            out[tier(result)][result["verdict"]] += 1
    return out


def write(result, root=None):
    """Store an evaluation outside the capsule, named after the record and the capsule's manifest hash."""
    folder = (Path(root) if root else EVALUATIONS) / result["record"]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{datetime.now().astimezone().strftime('%Y%m%dT%H%M%S%z')}-{(result['capsule'].get('manifest_sha256') or 'none')[:12]}.json"
    target.write_text(json.dumps(result, indent=2, sort_keys=True, default=str) + "\n")
    return target
