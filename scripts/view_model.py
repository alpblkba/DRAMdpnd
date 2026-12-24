"""Build and validate the view model of one sealed capsule (docs/contracts/view-model.md). It reads stored outputs and contracts and computes no measure. The episodes of a few alerts come from scripts/reconstruction.py and are marked as recomputed."""
import getpass
import json
import platform
import re
import socket
import tomllib
from collections import Counter
from datetime import datetime, timezone
from decimal import ROUND_HALF_EVEN, Decimal
from itertools import combinations
from pathlib import Path

import capsule
import evidence
import reconstruction
from evidence import EvidenceError

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "content"
VIEW_MODEL_VERSION = "0.3"
# What a caller lets a document leave out. The caller names the profile, and the document's own `omitted` list only describes what is missing.
PROFILES = {"page": (), "terminal_report": ("episodes",)}
NOT_RECONSTRUCTED = "The episodes are recomputed from native evidence, which a terminal report does not do."


class ViewModelError(EvidenceError):
    pass


# Every value an axis may take in a document; content/vocabulary.toml holds an entry for each.
ENUMS = {
    "capsule_status": ("VALID",), "evidence_status": ("VALID", "UNVERIFIED", "INVALID", "INCOMPLETE", "UNSUPPORTED"), "native_verification": ("verified", "unavailable"),
    "documentation": ("complete", "incomplete", "malformed"), "basis": ("checked", "declared", "unknown"), "assessment": ("satisfied", "violated", "inconclusive", "not_applicable"),
    "status": ("observed", "not_observed", "inconclusive", "not_modeled"),
    "reason_class": ("capability_absent", "parameter_missing", "evidence_insufficient", "data_unavailable", "not_applicable", "unclassified"),
    "provenance": ("sealed_capsule", "reconstructed_native", "schematic"),
    "evidence_class": ("simulation", "fault_injection", "analytic", "cited_reference", "config_derived", "assumption"), "parameter_class": ("P0", "P1"),
    "claim_level": ("exploratory", "controlled"), "verification": ("verified", "derived", "pending", "not_in_source", "conflicting"),
    "statement_kind": ("background", "observation", "derived", "interpretation", "limitation"),
    "origin": ("sealed_observation", "author_annotation", "generation_check", "presentation_content"), "relation": ("observed", "derived", "associated"),
    "renderer_state": ("current", "stale"), "equality": ("identical", "different", "not_recorded"), "statistic": ("min", "median", "mean", "max", "count"),
    "contract_field": ("intervention", "controlled_variables", "workload_equivalence", "observation_window", "observation_equivalence", "measurement_equivalence", "termination_condition", "known_limitations"),
    "reconstruction": ("available", "data_unavailable", "definition_mismatch"), "episode_group": ("clean", "not_clean"), "command_link": ("issue", "computed_from", "same_cycle"),
    "kind": ("duration", "count", "setting", "ratio"), "scope": ("run", "pair", "capsule"), "review": ("draft", "reviewed"),
}
# Fields of a document that carry technical identifiers rather than vocabulary values.
UNLABELLED = ("kind", "scope", "review")
CLAIM_ORDER = ("exploratory", "controlled")

# The engine's reasons as they are recorded, by output, status and text. A reason that is not listed is `unclassified` and shown verbatim.
REASONS = {
    ("refresh_collision", "not_modeled", "no window length W was supplied"): "parameter_missing",
    ("mitigation_work.bank_exclusivity", "inconclusive", "no other stimulus maps to the bank; requests beyond the listed stimuli (cache evictions, prefetches) are not established for this frontend, so exclusivity stays unknown"): "evidence_insufficient",
    ("mitigation_work.per_storm", "inconclusive", "the storm segmentation does not separate the alert gaps"): "evidence_insufficient",
    ("storms", "inconclusive", None): "evidence_insufficient",
}
NO_REASON = "The engine recorded no reason for this status."
DEFINITION_UNAVAILABLE = "definition text unavailable for this version"
# Analysis parameters change by re-analysis, run parameters only by new runs (docs/contracts/view-model.md).
PARAMETER_CLASS = {"G": "P0", "W": "P0", "warmup": "P0", "R": "P1", "workload": "P1"}

DISTRIBUTION = [("value.count", "count", "episode"), ("value.min", "min", "cycle"), ("value.median", "median", "cycle"), ("value.mean", "mean", "cycle"), ("value.max", "max", "cycle")]
CLEAN = [("value.clean", "clean", "episode")] + [(f"value.latency.{name}", name, unit) for _, name, unit in DISTRIBUTION[1:]]
STORM_COLUMNS = [("abo_count", "episode"), ("N_cross", "row"), ("N_tgt", "row"), ("M_ops", "operation"), ("M_rep", "operation"), ("below_threshold", "operation")]
# The measures shown in detail: key pattern, name in the pair contracts, population, window, fields, record columns and glossary terms.
DETAILS = [
    (r"recovery_latency\..+", "recovery_latency", "episodes_by_backoff_start", "warmup_to_end", DISTRIBUTION, None, ("maintenance_pause", "back_off", "maintenance_operation", "recovery_episode", "prea", "rfmab", "trfm", "rank", "channel")),
    (r"alert_latency\..+", "alert_latency", "episodes_by_alert", "warmup_to_end", DISTRIBUTION, None, ("alert", "recovery_episode", "maintenance_operation", "trfm", "channel")),
    (r"recovery_classification\.derived_end", "recovery_classification", "clean_episodes", "whole_run", CLEAN, None, ("maintenance_pause", "recovery_episode", "refresh", "maintenance_operation", "channel")),
    (r"mitigation_work\.per_storm", "mitigation_work", "complete_storms", "whole_run", [("threshold", "threshold", "activation"), ("N_stim", "N_stim", "row")], STORM_COLUMNS, ("storm", "alert", "maintenance_operation", "bank", "activation")),
]
CHARTED = "recovery_latency.derived_end"


def reason(output_key, status, text):
    """The reason object of a result that is not observed, or None."""
    if status == "observed":
        return None
    return {"reason_class": REASONS.get((output_key, status, text), "unclassified"), "text": text if text is not None else NO_REASON, "engine_recorded": text is not None}


def rounded(value):
    """One decimal, half-even, from the exact decimal text of a stored number; integers stay integers."""
    return str(value) if isinstance(value, int) else str(Decimal(repr(value)).quantize(Decimal("0.1"), ROUND_HALF_EVEN))


def nanoseconds(cycles, tck_ps):
    return str((Decimal(repr(cycles)) * Decimal(tck_ps) / 1000).quantize(Decimal("0.1"), ROUND_HALF_EVEN))


def display(value, unit, tck_ps):
    """Cycles first and nanoseconds second; the factor comes from the output's own tCK_ps and is absent where the output stores none."""
    if value is None:
        return {"primary": None, "secondary": None, "conversion": None, "note": None}
    if unit != "cycle":
        return {"primary": rounded(value), "secondary": None, "conversion": None, "note": None}
    if tck_ps is None:
        return {"primary": f"{rounded(value)} cycles", "secondary": None, "conversion": None, "note": "This output stores no clock period, so it is not converted to nanoseconds."}
    return {"primary": f"{rounded(value)} cycles", "secondary": f"{nanoseconds(value, tck_ps)} ns", "conversion": {"factor_ps": tck_ps, "factor_source": "value.tCK_ps of the same output"}, "note": None}


def walk(data, path):
    """The value at a dotted path, or a KeyError; list positions are numbers."""
    for part in path.split("."):
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def quantity_id(key):
    return "/".join(["+".join(key["runs"]), key["output_key"], key["field"], key["population"], key["display"]])


def weakest(levels):
    return min(levels, key=CLAIM_ORDER.index, default=None)


def load_content(directory=CONTENT):
    """The content package: both files with their versions and hashes."""
    package = {}
    for name in ("vocabulary", "glossary"):
        path = Path(directory) / f"{name}.toml"
        package[name] = tomllib.loads(path.read_text()) | {"file": f"content/{path.name}", "sha256": evidence.sha256(path)}
    return package


def setting_key(config, path):
    """The sealed configuration key that a contract path names; contract paths name a plugin by its implementation, sealed keys by its position."""
    from compare import plugin_keys
    wanted = path.removeprefix("config/")
    names = {key: value for key, value in config.items() if key.endswith("/impl")}
    for key, value in config.items():
        if wanted in plugin_keys(names | {key: value}):
            return key
    raise ViewModelError(f"the sealed configuration has no key for {path}")


def register_binding(register, run, setting):
    """The registered parameter bound to a setting for this run's tree, experiment and configuration, or None."""
    import rules
    return next(({"parameter": parameter["id"], "value": binding["value"]} for parameter, binding in rules.bindings(register, run["experiment"]["name"], run["experiment"]["configuration"], run["simulator_revision"]) if str(binding.get("locator", "")).endswith(setting)), None)


def quantity(manifest_sha, run_id, source_file, output_key, instance_sha, field, value, unit, kind, population, window, resource, label, status="observed", why=None, n=None, excluded=(), tck_ps=None, evidence_class="simulation", parameter_class=None):
    shown = display(value, unit, tck_ps)
    key = {"capsule_manifest_sha256": manifest_sha, "scope": "run", "runs": [run_id], "output_key": output_key, "instance_sha256": instance_sha, "field": field, "population": population, "display": "cycles_ns" if shown["conversion"] else "cycles" if unit == "cycle" else "plain"}
    return {"id": quantity_id(key), "key": key, "kind": kind, "label": label, "value": value, "unit": unit, "denominator": None, "display": shown,
            "scope": {"population": population, "window": window, "resource": resource, "n": n, "excluded": [{"exclusion": name, "count": count} for name, count in excluded]},
            "status": status, "reason": why, "provenance": "sealed_capsule", "evidence_class": evidence_class, "parameter_class": parameter_class,
            "source": {"file": source_file, "key": output_key, "run_id": run_id}}


def boundaries(instance, texts):
    """Start and end of a latency instance with the relation and wording of episodes.BOUNDARIES; None for other measures."""
    pair = instance["parameters"].get("pair")
    if pair is None:
        return None
    start, end = ("alert", pair.removeprefix("alert_to_")) if pair.startswith("alert_to_") else ("backoff_start", pair)
    out = {}
    for side, name in (("start", start), ("end", end)):
        row = "derived_end_rank" if name.startswith("derived_end_rank") else name
        relation, _, text = texts[row].partition(": ")
        out[side] = {"name": name, "boundary": row, "relation": relation, "text": text, "provisional": "provisional" in text}
    return out


def definition_text(name, manifest, current, specs):
    """The definition's own wording, only when the current definition hashes to the one the capsule recorded."""
    recorded = manifest["definitions"]["components"].get(name)
    if name not in specs or recorded is None or current.get(name) != recorded:
        return {"component_sha256": recorded, "text": None, "note": DEFINITION_UNAVAILABLE}
    rows = []
    for key, value in specs[name].items():
        if key in ("version", "role"):
            continue
        rows += [{"name": f"{key}: {inner}", "text": str(text)} for inner, text in value.items()] if isinstance(value, dict) else [{"name": key, "text": ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)}]
    return {"component_sha256": recorded, "text": rows, "note": None}


def equality(rows):
    return "not_recorded" if not rows else "identical" if all(row["a"] == row["b"] for row in rows) else "different"


def paired(a, b):
    """Rows over the union of two mappings; a missing side stays None."""
    return [{"name": name, "a": a.get(name), "b": b.get(name)} for name in [*a, *(key for key in b if key not in a)]]


def evidence_rows(field, record):
    """A short summary of a contract field's stored evidence, as labelled lists of stored values."""
    first = record["evidence"][0] if record["evidence"] else {}
    both = lambda a, b: f"{a} and {b}"
    if field == "intervention":
        return [{"label": "Declared change", "values": first.get("declared", [])}, {"label": "Other differences", "values": [str(item) for item in first.get("other_differences", [])]}]
    if field == "controlled_variables":
        covered = [f"{item['path']}: {both(item['a'], item['b'])}" for item in first.get("covered_by_intervention", [])]
        return [{"label": "Covered by the declared change", "values": covered}, {"label": "Unexpected differences", "values": [str(item) for item in first.get("unexpected_differences", [])]}, {"label": "Identity not recorded", "values": [str(item) for item in first.get("unrecorded_identity", [])]}]
    if field == "measurement_equivalence":
        return [{"label": "Definitions compared by hash", "values": sorted(first.get("definitions", {}))}]
    if field == "observation_equivalence" and "a" in first:
        return [{"label": "Recorder", "values": [both(first["a"]["recorder"], first["b"]["recorder"])]}, {"label": "Trace format", "values": [both(first["a"]["trace_format"], first["b"]["trace_format"])]}]
    if field == "termination_condition" and "a" in first:
        return [{"label": "Execution status", "values": [both(first["a"]["execution_status"], first["b"]["execution_status"])]}, {"label": "Instruction target per core", "values": [both(*(first[side]["end_condition"]["num_expected_insts"] for side in "ab"))]}]
    return []


def comparison(record, runs):
    """One stored pair: contract fields, inputs apart from completed work, and the validity each measure was given."""
    import compare
    names = {run["run_id"]: run["configuration"] for run in runs}
    work = (record["contract"]["workload_equivalence"]["evidence"] or [{}])[0]
    inputs = paired(dict(work.get("workloads_a", [])), dict(work.get("workloads_b", [])))
    completed = paired(work.get("completed_work_a") or {}, work.get("completed_work_b") or {})
    accepted = paired(work.get("accepted_requests_a") or {}, work.get("accepted_requests_b") or {})
    validity = []
    specs = compare.MEASURES | compare.EPISODE_MEASURES | compare.REQUEST_MEASURES | compare.ANALYSIS_MEASURES
    for table in ("measures", "analysis_measures"):
        for name, row in record[table].items():
            parsed = [re.fullmatch(r"(\w+): basis (\w+), (\w+)", text) for text in row["reasons"]]
            blocking = [{"field": m[1], "basis": m[2], "assessment": m[3]} for m in parsed if m]
            blocked = {item["field"] for item in blocking}
            base = name.partition("[")[0]
            validity.append({"measure": base, "name": name, "table": table, "claim_level": row["claim_level"], "version": row["version"], "window": row["window"], "scope": row.get("scope"),
                             "relation": specs[base].get("relation") if base in specs and specs[base]["version"] == row["version"] else None,
                             "depends_on": row["depends_on"], "checked": [field for field in row["depends_on"] if field not in blocked and field not in row["assumptions"]],
                             "declared": [field for field in row["depends_on"] if field not in blocked and field in row["assumptions"]], "blocking": blocking, "other_reasons": [text for text, m in zip(row["reasons"], parsed) if not m]})
    return {"id": f"{record['a']}:{record['b']}", "a": record["a"], "b": record["b"], "configuration_a": names[record["a"]], "configuration_b": names[record["b"]], "contract_version": record["contract_version"],
            "source": {"file": f"pairs/{record['a']}__{record['b']}.json", "key": "contract", "run_id": None}, "intervention": record["intervention"],
            "fields": [{"field": field, "basis": item["basis"], "assessment": item["assessment"], "note": item["note"], "evidence": evidence_rows(field, item)} for field, item in record["contract"].items()],
            "inputs": {"equality": equality(inputs), "meaning": "SHA-256 of each input program", "rows": inputs},
            "completed_work": {"equality": equality(completed), "meaning": work.get("completed_work_meaning", ""), "rows": completed},
            "accepted_requests": {"equality": equality(accepted), "meaning": work.get("accepted_requests_meaning", ""), "rows": accepted},
            "validity": validity, "known_limitations": record["known_limitations"]}


def measure(entries, output_key, detail, runs, manifest, manifest_sha, current, specs, texts, vocabulary, comparisons):
    """One output shown in detail, with its values in every run."""
    _, contract_name, population, window, fields, columns, terms = detail
    instance = entries[runs[0]["run_id"]][output_key]["instance"]
    words = vocabulary["output"][output_key]
    per_run = []
    for run in runs:
        entry = entries[run["run_id"]][output_key]
        output, status = entry["output"], entry["output"]["status"]
        seen = status == "observed"
        why = reason(output_key, status, output.get("reason"))
        value = output["value"] if seen else None
        excluded = list(output["excluded"].items())
        n = None if not seen else len(value) if isinstance(value, list) else value.get("count", value.get("clean"))
        tck = value.get("tCK_ps") if isinstance(value, dict) else None
        source = f"outputs/{run['run_id']}.json"
        resource = entry["instance"]["parameters"].get("scope") or output.get("bank") or "channel"
        common = (manifest_sha, run["run_id"], source, output_key, entry["instance"]["hash"])
        quantities = []
        # Storm fields mix simulated counts with a configured threshold, and the capsule records no evidence class for them.
        for field, name, unit in fields:
            axis = "statistic" if name in vocabulary["statistic"] else "column"
            label = {"name": name, "plain": vocabulary[axis][name]["plain"], "technical": f"{words['technical']}, {name}", "terms": ["controller_cycle"] if unit == "cycle" else []}
            quantities.append(quantity(*common, field, walk(output, field) if seen else None, unit, "duration" if unit == "cycle" else "count", population, window, resource, label, status, why, n, excluded, tck, None if columns else "simulation"))
        table = None
        if columns and seen:
            table = {"field": "value", "source": {"file": source, "key": output_key, "run_id": run["run_id"]}, "columns": [{"name": name, "unit": unit} for name, unit in columns], "rows": [[row[name] for name, _ in columns] for row in value]}
        per_run.append({"run_id": run["run_id"], "configuration": run["configuration"], "status": status, "reason": why, "quantities": quantities, "records": table})
    return {"output_key": output_key, "family": contract_name, "plain": words["plain"], "technical": words["technical"], "explanation": words["explanation"], "terms": list(terms),
            "definition": {"name": instance["definition"], "version": instance["version"], "instance_sha256": instance["hash"]} | definition_text(instance["definition"], manifest, current, specs),
            "parameters": [{"name": name, "value": value, "parameter_class": PARAMETER_CLASS.get(name)} for name, value in instance["parameters"].items()],
            "boundaries": boundaries(instance, texts) if texts else None, "population": population, "window": window, "per_run": per_run,
            "validity": [{"comparison": item["id"], "claim_level": row["claim_level"], "blocking": row["blocking"], "checked": row["checked"], "declared": row["declared"], "other_reasons": row["other_reasons"]} for item in comparisons for row in item["validity"] if row["name"] == contract_name]}


def chart(shown, runs, coverage, vocabulary):
    """The stored summary of one measure per configuration, with the weakest claim level of its pairs."""
    series = []
    for run, item in zip(runs, shown["per_run"]):
        by_name = {q["label"]["name"]: q["id"] for q in item["quantities"]}
        series.append({"run_id": run["run_id"], "configuration": run["configuration"], "setting": run["settings"][0]["id"] if run["settings"] else None, "statistics": [{"statistic": name, "quantity": by_name[name]} for name in ("min", "median", "mean", "max", "count")]})
    setting = vocabulary["parameter"]["R"]["plain"] if all(item["setting"] for item in series) else None
    return {"id": f"summary/{shown['output_key']}", "measure": shown["output_key"], "title": f"{shown['plain']}, stored summary per configuration", "setting_label": setting, "unit": "cycle", "series": series,
            "claim_level": weakest([item["claim_level"] for item in shown["validity"]]), "comparisons": [item["comparison"] for item in shown["validity"]],
            "caption": ["Each panel shows the stored shortest, median, mean and longest value of one run; the values between them are not stored.", "One run per configuration, so no spread between runs is shown.", *(item["statement"] for item in coverage["pairs"] if item["comparison"] is None)]}


def build(folder, check=None, content=None, renderer=None, page_directory=None, now=None, profile="page"):
    """The view model of a capsule that checks VALID; raises on any problem and returns only a document that passes both validation layers under the caller's profile."""
    import atlas
    import compare
    import episodes
    import rules
    folder = Path(folder)
    checked_at = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    check = check or capsule.check(folder)
    if check["status"] != "VALID":
        raise ViewModelError(f"capsule is {check['status']}: " + "; ".join(check["issues"]))
    manifest, manifest_sha = capsule.load_manifest(folder), capsule.manifest_hash(folder)
    package = content or load_content()
    vocabulary = package["vocabulary"]["axis"]
    read = lambda relative: json.loads((folder / relative).read_text())
    register, at_seal = rules.load(), manifest["register"]
    register_sha = evidence.sha256(rules.REGISTER)
    verification = {rule["id"]: rule["verification"] for rule in register["rule"]}
    entries = {run["run_id"]: read(f"outputs/{run['run_id']}.json") for run in manifest["runs"]}

    paths = list(dict.fromkeys(path for pair in manifest["pairs"] for path in pair["intervention"]))
    runs = []
    for item in manifest["runs"]:
        config = read(f"configuration/{item['run_id']}.json")
        settings = []
        for path in paths:
            key, name = setting_key(config, path), path.rsplit("/", 1)[1]
            if not re.fullmatch(r"\d+", config[key]):
                raise ViewModelError(f"{item['run_id']}: {path} is {config[key]!r}, not a whole number")
            bound = register_binding(register, item, name)
            if bound and bound["value"] != int(config[key]):
                raise ViewModelError(f"{item['run_id']}: the sealed configuration sets {name} to {config[key]}, the register's {bound['parameter']} binding says {bound['value']}")
            parameter = bound["parameter"] if bound else None
            label = {"name": parameter or name, "plain": vocabulary["parameter"][parameter]["plain"] if parameter in vocabulary["parameter"] else name, "technical": path, "terms": []}
            settings.append(quantity(manifest_sha, item["run_id"], f"configuration/{item['run_id']}.json", key, None, "value", int(config[key]), "operation_per_alert" if parameter == "R" else "configured_value", "setting", "run_configuration", "whole_run", "controller", label, evidence_class="config_derived", parameter_class=PARAMETER_CLASS.get(parameter)))
        try:
            directory = str(evidence.run_path(item["run_id"]).relative_to(ROOT))
        except EvidenceError:
            directory = None
        runs.append({"run_id": item["run_id"], "configuration": item["experiment"]["configuration"], "experiment": item["experiment"]["name"], "artifact": item["artifact"], "simulator_revision": item["simulator_revision"], "evidence_status": item["evidence_status"],
                     "started_at": item["started_at"], "directory": directory, "stimuli": [{"file": name, "sha256": value} for name, value in item["stimulus_sha256"].items()], "settings": settings})

    comparisons = [comparison(read(f"pairs/{pair['a']}__{pair['b']}.json"), runs) for pair in manifest["pairs"]]
    stored = {frozenset((item["a"], item["b"])): item["id"] for item in comparisons}
    pairs = []
    for a, b in combinations(runs, 2):
        found = stored.get(frozenset((a["run_id"], b["run_id"])))
        text = f"{a['configuration']} and {b['configuration']}"
        pairs.append({"a": a["run_id"], "b": b["run_id"], "comparison": found, "statement": f"Comparison contract stored for {text}" if found else f"No comparison contract for {text}"})
    coverage = {"runs": [run["run_id"] for run in runs], "pairs": pairs}

    current, specs = compare.definitions(), atlas.default_definitions()
    texts = episodes.BOUNDARIES if current.get("episode:abo_recovery") == manifest["definitions"]["components"].get("episode:abo_recovery") else None
    measures, inventory = [], []
    for output_key in entries[runs[0]["run_id"]]:
        detail = next((item for item in DETAILS if re.fullmatch(item[0], output_key)), None)
        if detail:
            measures.append(measure(entries, output_key, detail, runs, manifest, manifest_sha, current, specs, texts, vocabulary, comparisons))
    order = [item[1] for item in DETAILS]
    measures.sort(key=lambda item: (order.index(item["family"]), item["output_key"] != CHARTED, item["output_key"]))
    shown = {item["output_key"] for item in measures}
    for run in runs:
        for output_key, entry in entries[run["run_id"]].items():
            output = entry["output"]
            inventory.append({"run_id": run["run_id"], "output_key": output_key, "definition": entry["instance"]["definition"], "version": entry["instance"]["version"], "instance_sha256": entry["instance"]["hash"], "status": output["status"],
                              "reason": reason(output_key, output["status"], output.get("reason")), "detail": output_key in shown, "source": {"file": f"outputs/{run['run_id']}.json", "key": output_key, "run_id": run["run_id"]}})
    charted = next((item for item in measures if item["output_key"] == CHARTED), None)

    statements = []
    for scope, notes in read("limitations.json").items():
        limited = scope.split(":")
        statements += [{"kind": "limitation", "text": text, "scope": "pair" if len(limited) == 2 else "run", "runs": limited, "source": {"file": "limitations.json", "key": f"{scope}.{index}", "run_id": None}} for index, text in enumerate(notes)]

    notes = capsule.annotations(folder)
    written = read(capsule.ANNOTATIONS) if notes["annotations_sha256"] and notes["documentation"] != "malformed" else {}
    reference = f"{manifest['name']}/{manifest['capsule_id']}"
    legacy = ROOT / "runs" / "workbench" / "index.html"
    page = Path(page_directory) if page_directory else ROOT / "runs" / "workbench" / "capsules" / manifest["capsule_id"]
    commands = [{"command": f"dramdpnd capsule check {reference}", "purpose": "Checks every sealed file and every run's original output again", "run_id": None}]
    commands += [{"command": f"dramdpnd {verb} {run['run_id']}", "purpose": purpose, "run_id": run["run_id"]} for run in runs for verb, purpose in (("inspect", "Shows the run's recorded identity and files"), ("verify", "Checks the run's recorded files against their hashes"))]
    commands.append({"command": f"dramdpnd open capsule {reference}", "purpose": "Makes this page again", "run_id": None})
    recomputes, found = "episodes" not in PROFILES[profile], {}
    try:
        if recomputes:
            found = reconstruction.established(manifest, check["native_verification"], entries, {run["run_id"]: read(f"configuration/{run['run_id']}.json") for run in runs}, current)
        episode_section = reconstruction.section(manifest, check["native_verification"], entries, current, register, found) if recomputes else None
    except EvidenceError as error:
        raise ViewModelError(f"the episodes could not be recomputed: {error}") from error
    state = capsule.repository_state()
    document = {
        "view_model_version": VIEW_MODEL_VERSION, "generated_at": now or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": {"revision": state["revision"], "working_tree_differs": state["working_tree_differs"]},
        "sources": {
            "capsule": {"origin": "sealed_observation", "name": manifest["name"], "capsule_id": manifest["capsule_id"], "format_version": manifest["format_version"], "manifest_sha256": manifest_sha, "created_at": manifest["created_at"], "directory": f"runs/capsules/{reference}"},
            "register_at_capsule_time": {"origin": "sealed_observation", "file": at_seal["file"], "version": at_seal["version"], "sha256": at_seal["sha256"]},
            "register_current": {"origin": "presentation_content", "file": str(rules.REGISTER.relative_to(ROOT)), "version": register["register"]["version"], "sha256": register_sha, "differs_from_capsule_time": register_sha != at_seal["sha256"],
                                 "rules": [{"verification": name, "count": count} for name, count in sorted(Counter(verification.values()).items())]},
            "content": [{"origin": "presentation_content", "file": package[name]["file"], "version": package[name]["version"], "sha256": package[name]["sha256"]} for name in ("vocabulary", "glossary")],
            "renderer": renderer},
        "check": {"origin": "generation_check", "status": check["status"], "documentation": check["documentation"], "native_verification": [{"run_id": run, "state": value} for run, value in check["native_verification"].items()], "limitations": check["limitations"],
                  "checked_at": checked_at, "platform": f"{platform.system()} {platform.machine()}"},
        "annotations": {"origin": "author_annotation", "present": notes["annotations_sha256"] is not None, "documentation": notes["documentation"], "sha256": notes["annotations_sha256"], "intent": written.get("intent") or None, "findings": written.get("findings") or None},
        "runs": runs, "comparisons": comparisons, "coverage": coverage, "measures": measures, "charts": [chart(charted, runs, coverage, vocabulary)] if charted else [], "episodes": episode_section, "omitted": [] if recomputes or not reconstruction.applies(entries) else [{"section": "episodes", "reason": NOT_RECONSTRUCTED}], "outputs": inventory, "statements": statements,
        "expectations": {"message": "No expectation evaluations exist for this capsule yet", "command": f"dramdpnd atlas check RECORD --capsule {reference}"},
        "handoff": {"commands": commands, "legacy_page": "../../index.html" if legacy.is_file() and page.parent.parent == legacy.parent else None},
        "vocabulary": vocabulary,
        "glossary": [{"id": name, "technical": item["technical"], "plain": item["plain"], "definition": item["definition"], "rules": [{"rule": rule, "verification": verification[rule]} for rule in item["rules"]], "review": item["review"]} for name, item in package["glossary"]["term"].items()],
    }
    wrong = problems(document, profile) + binding_problems(document, folder, page, check, found, profile)
    if wrong:
        raise ViewModelError("the view model is not valid: " + "; ".join(wrong))
    return document


# Document structure. A string names a scalar type, a trailing ? allows null, "@axis" is a value of ENUMS, a one-element list is a list, a dict is an object with exactly these fields and MAP(x) is an object with free keys.
class Map:
    def __init__(self, spec):
        self.spec = spec


class Maybe:
    def __init__(self, spec):
        self.spec = spec


SOURCE = {"file": "str", "key": "str", "run_id": "str?"}
REASON = Maybe({"reason_class": "@reason_class", "text": "str", "engine_recorded": "bool"})
BLOCKING = [{"field": "@contract_field", "basis": "@basis", "assessment": "@assessment"}]
QUANTITY = {
    "id": "str", "key": {"capsule_manifest_sha256": "str", "scope": "@scope", "runs": ["str"], "output_key": "str", "instance_sha256": "str?", "field": "str", "population": "str", "display": "str"}, "kind": "@kind",
    "label": {"name": "str", "plain": "str", "technical": "str", "terms": ["str"]}, "value": "number?", "unit": "str?", "denominator": "number?",
    "display": {"primary": "str?", "secondary": "str?", "conversion": Maybe({"factor_ps": "number", "factor_source": "str"}), "note": "str?"},
    "scope": {"population": "str", "window": "str", "resource": "str", "n": "int?", "excluded": [{"exclusion": "str", "count": "int"}]},
    "status": "@status", "reason": REASON, "provenance": "@provenance", "evidence_class": "@evidence_class?", "parameter_class": "@parameter_class?", "source": SOURCE}
BOUNDARY = {"name": "str", "boundary": "str", "relation": "@relation", "text": "str", "provisional": "bool"}
SIDES = {"equality": "@equality", "meaning": "str", "rows": [{"name": "str", "a": "scalar?", "b": "scalar?"}]}
ENTRY = {"technical": "str", "plain": "str", "explanation": "str", "review": "@review"}
RECONSTRUCTED = {"provenance": "@provenance"}
EPISODE = {"id": "str", "index": "int", "group": "@episode_group", "start": "int", "end": "int", "lanes": [{"id": "str", "name": "str"}],
           "boundaries": [{"id": "str", "boundary": "str", "relation": "@relation", "provisional": "bool", "text": "str", "lane": "str", "cycle": "int", "command": "str?", "command_link": "@command_link?"} | RECONSTRUCTED],
           "overlaps": [{"id": "str", "kind": "str", "relation": "@relation", "lane": "str", "start": "int", "end": "int", "command": "str?"} | RECONSTRUCTED],
           "commands": {"total": "int", "rows": [{"id": "str", "cycle": "int", "command": "str", "lane": "str", "address": ["str"], "source_file": "str", "source_line": "int"} | RECONSTRUCTED]}} | RECONSTRUCTED
DURATION = {"name": "str", "cycles": "int", "evidence_class": "@evidence_class", "source": "str", "printed_by_run": "int?", "register_binding": Maybe({"value": "int", "unit": "str", "tree": "str"}), "rule": Maybe({"rule": "str", "verification": "@verification"}), "note": "str?"}
SCHEMA = {
    "view_model_version": "str", "generated_at": "str", "generator": {"revision": "str?", "working_tree_differs": "bool"},
    "sources": {"capsule": {"origin": "@origin", "name": "str", "capsule_id": "str", "format_version": "str", "manifest_sha256": "str", "created_at": "str", "directory": "str"},
                "register_at_capsule_time": {"origin": "@origin", "file": "str", "version": "int", "sha256": "str"},
                "register_current": {"origin": "@origin", "file": "str", "version": "int", "sha256": "str", "differs_from_capsule_time": "bool", "rules": [{"verification": "@verification", "count": "int"}]},
                "content": [{"origin": "@origin", "file": "str", "version": "str", "sha256": "str"}], "renderer": Maybe({"origin": "@origin", "sha256": "str", "css_sha256": "str", "state": "@renderer_state"})},
    "check": {"origin": "@origin", "status": "@capsule_status", "documentation": "@documentation", "native_verification": [{"run_id": "str", "state": "@native_verification"}], "limitations": ["str"], "checked_at": "str", "platform": "str"},
    "annotations": {"origin": "@origin", "present": "bool", "documentation": "@documentation", "sha256": "str?", "intent": "str?", "findings": "str?"},
    "runs": [{"run_id": "str", "configuration": "str", "experiment": "str", "artifact": "str", "simulator_revision": "str", "evidence_status": "@evidence_status", "started_at": "str", "directory": "str?", "stimuli": [{"file": "str", "sha256": "str"}], "settings": [QUANTITY]}],
    "comparisons": [{"id": "str", "a": "str", "b": "str", "configuration_a": "str", "configuration_b": "str", "contract_version": "str", "source": SOURCE, "intervention": ["str"],
                     "fields": [{"field": "@contract_field", "basis": "@basis", "assessment": "@assessment", "note": "str", "evidence": [{"label": "str", "values": ["str"]}]}], "inputs": SIDES, "completed_work": SIDES, "accepted_requests": SIDES,
                     "validity": [{"measure": "str", "name": "str", "table": "str", "claim_level": "@claim_level", "version": "str", "window": "str", "scope": "str?", "relation": "@relation?", "depends_on": ["@contract_field"], "checked": ["@contract_field"], "declared": ["@contract_field"], "blocking": BLOCKING, "other_reasons": ["str"]}],
                     "known_limitations": ["str"]}],
    "coverage": {"runs": ["str"], "pairs": [{"a": "str", "b": "str", "comparison": "str?", "statement": "str"}]},
    "measures": [{"output_key": "str", "family": "str", "plain": "str", "technical": "str", "explanation": "str", "terms": ["str"],
                  "definition": {"name": "str", "version": "str", "instance_sha256": "str", "component_sha256": "str?", "text": Maybe([{"name": "str", "text": "str"}]), "note": "str?"},
                  "parameters": [{"name": "str", "value": "scalar?", "parameter_class": "@parameter_class?"}], "boundaries": Maybe({"start": BOUNDARY, "end": BOUNDARY}), "population": "str", "window": "str",
                  "per_run": [{"run_id": "str", "configuration": "str", "status": "@status", "reason": REASON, "quantities": [QUANTITY], "records": Maybe({"field": "str", "source": SOURCE, "columns": [{"name": "str", "unit": "str"}], "rows": [["number?"]]})}],
                  "validity": [{"comparison": "str", "claim_level": "@claim_level", "blocking": BLOCKING, "checked": ["@contract_field"], "declared": ["@contract_field"], "other_reasons": ["str"]}]}],
    "charts": [{"id": "str", "measure": "str", "title": "str", "setting_label": "str?", "unit": "str", "series": [{"run_id": "str", "configuration": "str", "setting": "str?", "statistics": [{"statistic": "@statistic", "quantity": "str"}]}],
                "claim_level": "@claim_level?", "comparisons": ["str"], "caption": ["str"]}],
    "episodes": Maybe({"episode_type": "str", "version": "str", "classification": "str", "rule": "str", "per_group": "int", "address_levels": ["str"], "terms": ["str"],
                       "runs": [{"run_id": "str", "configuration": "str", "state": "@reconstruction", "differing_definitions": ["str"], "durations": [DURATION], "episodes": [EPISODE]}]} | RECONSTRUCTED),
    "omitted": [{"section": "str", "reason": "str"}],
    "outputs": [{"run_id": "str", "output_key": "str", "definition": "str", "version": "str", "instance_sha256": "str", "status": "@status", "reason": REASON, "detail": "bool", "source": SOURCE}],
    "statements": [{"kind": "@statement_kind", "text": "str", "scope": "@scope", "runs": ["str"], "source": SOURCE}],
    "expectations": {"message": "str", "command": "str"}, "handoff": {"commands": [{"command": "str", "purpose": "str", "run_id": "str?"}], "legacy_page": "str?"},
    "vocabulary": Map(Map(ENTRY)), "glossary": [{"id": "str", "technical": "str", "plain": "str", "definition": "str", "rules": [{"rule": "str", "verification": "@verification"}], "review": "@review"}],
}
SCALARS = {"str": lambda v: isinstance(v, str), "bool": lambda v: isinstance(v, bool), "int": lambda v: isinstance(v, int) and not isinstance(v, bool), "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
           "scalar": lambda v: isinstance(v, (str, int, float)) and not isinstance(v, bool)}


def structure_problems(value, spec=None, path="document"):
    """Every place where a value does not have the shape of SCHEMA."""
    spec = SCHEMA if spec is None else spec
    if isinstance(spec, Maybe):
        return [] if value is None else structure_problems(value, spec.spec, path)
    if isinstance(spec, str):
        name = spec.removesuffix("?")
        if value is None and spec.endswith("?"):
            return []
        if name.startswith("@"):
            return [] if isinstance(value, str) and value in ENUMS[name[1:]] else [f"{path}: {value!r} is not a known {name[1:]}"]
        return [] if SCALARS[name](value) else [f"{path}: is not {spec}"]
    if isinstance(spec, list):
        return [problem for index, item in enumerate(value) for problem in structure_problems(item, spec[0], f"{path}[{index}]")] if isinstance(value, list) else [f"{path}: is not a list"]
    if not isinstance(value, dict):
        return [f"{path}: is not an object"]
    if isinstance(spec, Map):
        return [problem for key, item in value.items() for problem in structure_problems(item, spec.spec, f"{path}.{key}")]
    out = [f"{path}.{key}: is missing" for key in spec if key not in value] + [f"{path}.{key}: is not a field of this object" for key in value if key not in spec]
    return out + [problem for key, item in spec.items() if key in value for problem in structure_problems(value[key], item, f"{path}.{key}")]


def reference_problems(document):
    """References inside the document that a reader follows: unique identities, runs, comparisons and the quantities a chart draws."""
    out = []
    runs, compared = [run["run_id"] for run in document["runs"]], [item["id"] for item in document["comparisons"]]
    quantities = {item["id"]: item for item in all_quantities(document)}
    for what, values in (("run", runs), ("comparison", compared), ("measure", [item["output_key"] for item in document["measures"]]), ("quantity", [item["id"] for item in all_quantities(document)]), ("glossary term", [item["id"] for item in document["glossary"]])):
        out += [f"{what} {value} appears twice" for value, count in Counter(values).items() if count > 1]
    if not runs:
        out.append("the document has no run")
    for item in document["comparisons"]:
        out += [f"comparison {item['id']} names an unknown run {item[side]}" for side in "ab" if item[side] not in runs]
    for item in document["coverage"]["pairs"]:
        out += [f"coverage names an unknown run {item[side]}" for side in "ab" if item[side] not in runs]
        if item["comparison"] is not None and item["comparison"] not in compared:
            out.append(f"coverage names an unknown comparison {item['comparison']}")
    for item in document["measures"]:
        out += [f"measure {item['output_key']} names an unknown run {row['run_id']}" for row in item["per_run"] if row["run_id"] not in runs]
        out += [f"measure {item['output_key']} names an unknown comparison {row['comparison']}" for row in item["validity"] if row["comparison"] not in compared]
        out += [f"measure {item['output_key']}: a record has {len(cells)} values for {len(row['records']['columns'])} columns" for row in item["per_run"] if row["records"] for cells in row["records"]["rows"] if len(cells) != len(row["records"]["columns"])]
    for item in document["charts"]:
        if item["measure"] not in [m["output_key"] for m in document["measures"]]:
            out.append(f"chart {item['id']} names an unknown measure {item['measure']}")
        out += [f"chart {item['id']} names an unknown comparison {name}" for name in item["comparisons"] if name not in compared]
        out += [f"chart {item['id']} names an unknown quantity {name}" for row in item["series"] for name in [row["setting"], *(s["quantity"] for s in row["statistics"])] if name is not None and name not in quantities]
    for row, item in all_episodes(document):
        out += [f"episode {item['id']} names an unknown run {row['run_id']}"] if row["run_id"] not in runs else []
        lanes, commands = [lane["id"] for lane in item["lanes"]], [command["id"] for command in item["commands"]["rows"]]
        ids = [*lanes, *commands, *(part["id"] for part in item["boundaries"] + item["overlaps"])]
        out += [f"episode {item['id']}: {value} appears twice" for value, count in Counter(ids).items() if count > 1]
        out += [f"episode {item['id']}: {part['id']} names an unknown lane {part['lane']}" for part in item["boundaries"] + item["overlaps"] + item["commands"]["rows"] if part["lane"] not in lanes]
        out += [f"episode {item['id']}: {part['id']} names an unknown command {part['command']}" for part in item["boundaries"] + item["overlaps"] if part["command"] is not None and part["command"] not in commands]
        out += [f"episode {item['id']}: {command['id']} has {len(command['address'])} address parts for {len(document['episodes']['address_levels'])} levels" for command in item["commands"]["rows"] if len(command["address"]) != len(document["episodes"]["address_levels"])]
    out += [f"episode {value} appears twice" for value, count in Counter(item["id"] for _, item in all_episodes(document)).items() if count > 1]
    return out


def all_quantities(document):
    return [q for run in document["runs"] for q in run["settings"]] + [q for item in document["measures"] for row in item["per_run"] for q in row["quantities"]]


def all_episodes(document):
    """Every reconstructed episode with the run it belongs to."""
    return [(row, item) for row in (document["episodes"] or {"runs": []})["runs"] for item in row["episodes"]]


def episode_problems(document):
    """The invariants of the reconstructed episodes: marked as recomputed, chosen by the stated rule, and every link consistent with the cycles it joins."""
    section = document["episodes"]
    if section is None:
        return []
    out = []
    if [row["run_id"] for row in section["runs"]] != [run["run_id"] for run in document["runs"]]:
        out.append("the reconstructed episodes do not list every run once")
    for row in section["runs"]:
        if (row["state"] == "available") != bool(row["episodes"]) or (row["state"] == "definition_mismatch") != bool(row["differing_definitions"]):
            out.append(f"episodes of {row['run_id']}: state {row['state']} does not fit what is shown")
        for group in ENUMS["episode_group"]:
            indices = [item["index"] for item in row["episodes"] if item["group"] == group]
            if len(indices) > section["per_group"] or indices != sorted(set(indices)):
                out.append(f"episodes of {row['run_id']}: the {group} episodes do not follow the stated rule")
        for item in row["durations"]:
            if (item["register_binding"] is None) != (item["note"] is not None):
                out.append(f"episodes of {row['run_id']}: {item['name']} has neither a register binding nor the statement that there is none, or both")
            if any(other is not None and other != item["cycles"] for other in (item["printed_by_run"], (item["register_binding"] or {"value": None})["value"])):
                out.append(f"episodes of {row['run_id']}: {item['name']} disagrees with its register binding or with the value the run printed")
        lengths = {item["cycles"] for item in row["durations"]}
        for item in row["episodes"]:
            name, commands = f"episode {item['id']}", {command["id"]: command for command in item["commands"]["rows"]}
            if item["id"] != f"{row['run_id']}:{item['index']}":
                out.append(f"{name}: its id does not follow from its run and index")
            if any(part["cycle"] < item["start"] or part["cycle"] > item["end"] for part in item["boundaries"] + item["commands"]["rows"]) or any(part["start"] > item["end"] or part["end"] <= item["start"] for part in item["overlaps"]):
                out.append(f"{name}: something lies outside its cycles")
            if any([part["cycle"] for part in rows] != sorted(part["cycle"] for part in rows) for rows in (item["boundaries"], item["commands"]["rows"])):
                out.append(f"{name}: boundaries or commands are not in the order of their cycles")
            if item["commands"]["total"] < len(commands):
                out.append(f"{name}: shows more commands than it counts")
            for part in item["boundaries"]:
                command = commands.get(part["command"])
                if (command is None) != (part["command_link"] is None) or part["relation"] == "associated" or (part["relation"] == "derived") != (part["command_link"] == "computed_from"):
                    out.append(f"{name}: the link of {part['id']} does not fit its relation")
                elif command and (part["cycle"] - command["cycle"] not in lengths if part["command_link"] == "computed_from" else part["cycle"] != command["cycle"]):
                    out.append(f"{name}: {part['id']} does not fit the cycle of its command")
            for part in item["overlaps"]:
                if part["relation"] != "associated":
                    out.append(f"{name}: {part['id']} is an overlap and has relation {part['relation']}")
                if part["end"] - part["start"] not in lengths or (part["command"] is not None and commands[part["command"]]["cycle"] != part["start"]):
                    out.append(f"{name}: {part['id']} does not fit its command and duration")
    marked = [("the section", section), *((part.get("id", ""), part) for _, item in all_episodes(document) for part in [item, *item["boundaries"], *item["overlaps"], *item["commands"]["rows"]])]
    return out + [f"reconstructed episodes: {name} is marked {part['provenance']}" for name, part in marked if part["provenance"] != "reconstructed_native"]


def omission_problems(document, profile):
    """What the document leaves out, against what it says and what the caller's profile allows. A capsule without the stored classification has no episodes to leave out."""
    allowed = PROFILES[profile]
    classified = {row["run_id"] for row in document["outputs"] if row["output_key"] == reconstruction.CLASSIFICATION and row["status"] == "observed"}
    missing = ["episodes"] if document["episodes"] is None and classified >= {run["run_id"] for run in document["runs"]} else []
    stated = [item["section"] for item in document["omitted"]]
    out = [f"the document leaves out {name}, which the {profile} profile does not allow" for name in dict.fromkeys(missing + stated) if name not in allowed]
    return out + ([] if stated == missing else [f"the document leaves out {', '.join(missing) or 'nothing'} and states that it leaves out {', '.join(stated) or 'nothing'}"])


CAUSAL = re.compile(r"\b(caus(?:e|es|ed|ing)|delayed by|because of|due to|led to|leads to|results? in)\b", re.I)
AGGREGATE_FIELDS = {"score", "rating", "grade", "health"}


def strings(value, path="document"):
    """Every string of a document, object keys included, with its place."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield f"{path} (key)", str(key)
            yield from strings(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from strings(item, f"{path}[{index}]")


def objects(value):
    if isinstance(value, dict):
        yield value
    for item in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from objects(item)


def privacy_problems(document):
    """Strings that name this machine, its user or private records. The offending text itself is not repeated."""
    patterns = {"an absolute path": r"(?:^|[\s\"'(=:,;])(?:file://)?/(?:Users|home|root|private|tmp|var|opt|etc|usr|mnt|Volumes|Library|Applications)(?:/|\b)|\b[A-Za-z]:\\", "a home directory": r"(?:^|\s)~/|" + re.escape(str(Path.home())), "a private path": r"\bprivate/", "a work log": r"\btracelog\b"}
    for name, value in (("a user name", getpass.getuser()), ("a host name", socket.gethostname()), ("a host name", socket.gethostname().partition(".")[0])):
        if len(value) > 3 and value.lower() not in ("localhost", "root", "user"):
            patterns[f"{name}"] = "|".join(filter(None, [patterns.get(name), rf"\b{re.escape(value)}\b"]))
    return [f"{path}: contains {what}" for path, text in strings(document) for what, pattern in patterns.items() if re.search(pattern, text, re.I)]


def problems(document, profile="page"):
    """Every problem a document shows on its own: structure, then references, then the contract's invariants. The caller's profile says what the document may leave out."""
    if not isinstance(document, dict):
        return ["the document is not an object"]
    if document.get("view_model_version") != VIEW_MODEL_VERSION:
        return [f"view model version {document.get('view_model_version')!r} is not the expected {VIEW_MODEL_VERSION}"]
    out = structure_problems(document)
    if out:
        return out
    out = reference_problems(document)
    if out:
        return out
    terms, vocabulary = {item["id"] for item in document["glossary"]}, document["vocabulary"]
    comparisons = {item["id"]: item for item in document["comparisons"]}
    for item in all_quantities(document):
        name, seen = item["id"], item["status"] == "observed"
        if item["id"] != quantity_id(item["key"]):
            out.append(f"quantity {name}: its id does not follow from its key")
        if seen and (item["value"] is None or item["unit"] is None or not item["scope"]["population"] or item["display"]["primary"] is None):
            out.append(f"quantity {name}: an observed value needs a value, a unit, a population and a displayed form")
        if seen and item["kind"] == "duration" and item["scope"]["n"] is None:
            out.append(f"quantity {name}: an observed duration needs its n")
        if not seen and (item["value"] is not None or item["display"]["primary"] is not None or item["display"]["secondary"] is not None):
            out.append(f"quantity {name}: a result that is {item['status']} carries a value")
        if (item["reason"] is None) != seen:
            out.append(f"quantity {name}: a reason is required exactly when the status is not observed")
        if item["kind"] == "ratio" and not item["denominator"]:
            out.append(f"quantity {name}: a ratio needs its denominator")
        if item["provenance"] == "schematic" and item["value"] is not None:
            out.append(f"quantity {name}: a schematic item carries a measured number")
        if item["display"]["secondary"] is not None and item["display"]["conversion"] is None:
            out.append(f"quantity {name}: a converted value needs its factor")
        out += [f"quantity {name}: term {term} is not in the glossary" for term in item["label"]["terms"] if term not in terms]
        if item["label"]["name"] in ENUMS["statistic"] and item["label"]["name"] in vocabulary.get("statistic", {}) and item["label"]["plain"] != vocabulary["statistic"][item["label"]["name"]]["plain"]:
            out.append(f"quantity {name}: statistic {item['label']['name']} is labelled {item['label']['plain']!r}")
    for item in document["measures"]:
        out += [f"measure {item['output_key']}: term {term} is not in the glossary" for term in item["terms"] if term not in terms]
        for row in item["per_run"]:
            if (row["reason"] is None) != (row["status"] == "observed") or (row["status"] != "observed" and row["records"] is not None):
                out.append(f"measure {item['output_key']} in {row['run_id']}: a result that is not observed needs a reason and holds no records")
        for row in item["validity"]:
            stated = [other for other in comparisons[row["comparison"]]["validity"] if other["name"] == item["family"]]
            if not stated or any(row[key] != stated[0][key] for key in ("claim_level", "blocking", "checked", "declared", "other_reasons")):
                out.append(f"measure {item['output_key']}: its claim for {row['comparison']} is not the pair's validity for {item['family']}")
        if {row["comparison"] for row in item["validity"]} != {key for key, other in comparisons.items() if any(v["name"] == item["family"] for v in other["validity"])}:
            out.append(f"measure {item['output_key']}: a stored pair's validity is left out")
    for item in document["comparisons"]:
        fields = {row["field"]: row for row in item["fields"]}
        for row in item["validity"]:
            where = f"comparison {item['id']}, {row['name']}"
            if sorted(row["checked"] + row["declared"] + [b["field"] for b in row["blocking"]]) != sorted(row["depends_on"]):
                out.append(f"{where}: checked, declared and blocking conditions do not add up to the conditions it depends on")
            out += [f"{where}: {field} is declared by the author and listed as checked" for field in row["checked"] if field in fields and fields[field]["basis"] == "declared"]
            if (row["claim_level"] == "controlled") != (not row["blocking"] and not row["other_reasons"]):
                out.append(f"{where}: claim level {row['claim_level']} does not fit its blocking conditions")
        out += [f"comparison {item['id']}, {name}: states {item[name]['equality']}, its rows show {equality(item[name]['rows'])}" for name in ("inputs", "completed_work", "accepted_requests") if item[name]["equality"] != equality(item[name]["rows"])]
    covered, runs = document["coverage"]["pairs"], [run["run_id"] for run in document["runs"]]
    if sorted(sorted((p["a"], p["b"])) for p in covered) != sorted(sorted(pair) for pair in combinations(runs, 2)) or document["coverage"]["runs"] != runs:
        out.append("coverage does not list every pair of runs once")
    for pair in covered:
        found = [key for key, item in comparisons.items() if {item["a"], item["b"]} == {pair["a"], pair["b"]}]
        if pair["comparison"] != (found[0] if found else None):
            out.append(f"coverage of {pair['a']} and {pair['b']} does not match the stored pairs")
        if pair["comparison"] is None and not pair["statement"].startswith("No comparison contract for "):
            out.append(f"coverage of {pair['a']} and {pair['b']}: a pair without a contract needs the statement that none exists")
    for item in document["charts"]:
        shown = next(m for m in document["measures"] if m["output_key"] == item["measure"])
        if item["claim_level"] != weakest([row["claim_level"] for row in shown["validity"]]) or item["comparisons"] != [row["comparison"] for row in shown["validity"]]:
            out.append(f"chart {item['id']}: its claim level is not the weakest of its pairs")
        drawn = {row["run_id"] for row in item["series"]}
        out += [f"chart {item['id']}: its caption leaves out: {pair['statement']}" for pair in covered if pair["comparison"] is None and {pair["a"], pair["b"]} <= drawn and pair["statement"] not in item["caption"]]
    out += omission_problems(document, profile) + episode_problems(document) + [f"reconstructed episodes: term {term} is not in the glossary" for term in (document["episodes"] or {"terms": []})["terms"] if term not in terms]
    sources = document["sources"]
    expected = [(sources["capsule"], "sealed_observation"), (sources["register_at_capsule_time"], "sealed_observation"), (sources["register_current"], "presentation_content"), (document["check"], "generation_check"), (document["annotations"], "author_annotation"), *((item, "presentation_content") for item in sources["content"])]
    expected += [(sources["renderer"], "presentation_content")] if sources["renderer"] else []
    out += [f"origin {item['origin']} where {origin} is required" for item, origin in expected if item["origin"] != origin]
    if sources["register_current"]["differs_from_capsule_time"] != (sources["register_current"]["sha256"] != sources["register_at_capsule_time"]["sha256"]):
        out.append("the difference between the current register and the one at capsule time is not stated correctly")
    if not document["annotations"]["present"] and any(document["annotations"][key] is not None for key in ("sha256", "intent", "findings")):
        out.append("annotations are absent and still carry content")
    out += [f"statement {index}: kind {item['kind']} is not produced by this version" for index, item in enumerate(document["statements"]) if item["kind"] != "limitation"]
    for item in objects(document):
        out += [f"field {key} suggests one combined number" for key in item if key.lower() in AGGREGATE_FIELDS]
        if item.get("relation") == "associated":
            out += [f"{path.removeprefix('document')}: an associated relation is worded as a cause" for path, text in strings(item) if CAUSAL.search(text)]
    out += [f"{path}: merges input programs and completed work into one statement" for path, text in strings(document) if re.search(r"\bsame workload\b", text, re.I)]
    labelled = [("contract_field", row["field"]) for item in document["comparisons"] for row in item["fields"]] + [("measure", row["measure"]) for item in document["comparisons"] for row in item["validity"]]
    labelled += [(axis, value) for item in all_quantities(document) for axis, value in (("population", item["scope"]["population"]), ("window", item["scope"]["window"]), ("unit", item["unit"])) if value is not None]
    labelled += [("exclusion", row["exclusion"]) for item in all_quantities(document) for row in item["scope"]["excluded"]] + [("output", item["output_key"]) for item in document["outputs"]]
    labelled += [("column", column["name"]) for item in document["measures"] for row in item["per_run"] if row["records"] for column in row["records"]["columns"]]
    labelled += [("parameter", row["name"]) for item in document["measures"] for row in item["parameters"]] + [("boundary", side["boundary"]) for item in document["measures"] if item["boundaries"] for side in item["boundaries"].values()]
    labelled += [(axis, value) for _, item in all_episodes(document) for axis, value in [*(("boundary", part["boundary"]) for part in item["boundaries"]), *(("overlap", part["kind"]) for part in item["overlaps"])]]
    labelled += [(axis, value) for axis, values in ENUMS.items() if axis not in UNLABELLED for value in values]
    out += [f"vocabulary has no entry for {axis} {value}" for axis, value in dict.fromkeys(labelled) if value not in vocabulary.get(axis, {})]
    return out + privacy_problems(document)


def same(a, b):
    """Equality that keeps 1, 1.0 and true apart."""
    return type(a) is type(b) and a == b


def binding_problems(document, folder, page_directory, check, recomputed, profile="page"):
    """Every place where a document differs from the capsule it cites, and every source reference that does not resolve. The capsule check, the recomputed episodes and the profile come from the caller, never from the document."""
    import rules
    folder, out, files = Path(folder), [], {}
    manifest = capsule.load_manifest(folder)

    def read(relative):
        if relative not in files:
            path = folder / relative
            files[relative] = json.loads(path.read_text()) if relative in manifest["files"] and path.is_file() else None
            if files[relative] is None:
                out.append(f"source {relative} is not a sealed file of the capsule")
        return files[relative]

    def differ(what, stated, stored):
        if stated != stored:
            out.append(f"{what} differs from the capsule")

    sources = document["sources"]
    differ("capsule identity", [sources["capsule"][key] for key in ("name", "capsule_id", "format_version", "created_at", "manifest_sha256")], [manifest["name"], manifest["capsule_id"], manifest["format_version"], manifest["created_at"], capsule.manifest_hash(folder)])
    differ("register at capsule time", {key: sources["register_at_capsule_time"][key] for key in ("file", "version", "sha256")}, {key: manifest["register"][key] for key in ("file", "version", "sha256")})
    differ("the recorded check", [document["check"][key] for key in ("status", "documentation", "limitations")] + [{row["run_id"]: row["state"] for row in document["check"]["native_verification"]}], [check[key] for key in ("status", "documentation", "limitations", "native_verification")])
    if sources["register_current"]["sha256"] != evidence.sha256(rules.REGISTER):
        out.append("the current register is not the one the document names")
    if [run["run_id"] for run in document["runs"]] != [run["run_id"] for run in manifest["runs"]]:
        return out + ["the runs differ from the capsule"]
    for run, item in zip(document["runs"], manifest["runs"]):
        differ(f"run {run['run_id']}", [run["configuration"], run["experiment"], run["artifact"], run["simulator_revision"], run["evidence_status"], run["started_at"], {s["file"]: s["sha256"] for s in run["stimuli"]}],
               [item["experiment"]["configuration"], item["experiment"]["name"], item["artifact"], item["simulator_revision"], item["evidence_status"], item["started_at"], item["stimulus_sha256"]])
        if run["directory"] is not None and not (capsule.safe_relative(run["directory"]) and (ROOT / run["directory"]).is_dir()):
            out.append(f"run {run['run_id']}: its directory does not exist")
    for item in all_quantities(document):
        name, stored = item["id"], read(item["source"]["file"])
        if item["key"]["capsule_manifest_sha256"] != sources["capsule"]["manifest_sha256"] or [item["source"]["run_id"]] != item["key"]["runs"] or item["source"]["key"] != item["key"]["output_key"] or not item["source"]["file"].endswith(f"/{item['source']['run_id']}.json"):
            out.append(f"quantity {name}: its source does not match its key")
        if stored is None or item["source"]["key"] not in stored:
            out.append(f"quantity {name}: its source key does not exist")
            continue
        entry = stored[item["source"]["key"]]
        if item["kind"] == "setting":
            if item["value"] is None or str(item["value"]) != entry:
                out.append(f"quantity {name}: differs from the sealed configuration")
            continue
        output = entry["output"]
        if item["key"]["instance_sha256"] != entry["instance"]["hash"] or item["status"] != output["status"] or item["reason"] != reason(item["source"]["key"], output["status"], output.get("reason")):
            out.append(f"quantity {name}: instance, status or reason differs from the sealed output")
        if {row["exclusion"]: row["count"] for row in item["scope"]["excluded"]} != output["excluded"]:
            out.append(f"quantity {name}: exclusions differ from the sealed output")
        if item["status"] == "observed":
            try:
                if not same(item["value"], walk(output, item["key"]["field"])):
                    out.append(f"quantity {name}: value differs from the sealed output")
            except (KeyError, IndexError, TypeError, ValueError):
                out.append(f"quantity {name}: field {item['key']['field']} does not exist in the sealed output")
            value = output["value"]
            n, tck = (len(value), None) if isinstance(value, list) else (value.get("count", value.get("clean")), value.get("tCK_ps"))
            if item["scope"]["n"] != n or item["display"] != display(item["value"], item["unit"], tck):
                out.append(f"quantity {name}: n or displayed form does not follow from the sealed output")
    for item in document["measures"]:
        for row in item["per_run"]:
            entry = (read(f"outputs/{row['run_id']}.json") or {}).get(item["output_key"])
            if entry is None or row["status"] != entry["output"]["status"]:
                out.append(f"measure {item['output_key']} in {row['run_id']}: status differs from the sealed output")
            elif row["records"] is not None and [[record.get(column["name"]) for column in row["records"]["columns"]] for record in entry["output"]["value"]] != row["records"]["rows"]:
                out.append(f"measure {item['output_key']} in {row['run_id']}: records differ from the sealed output")
    listed = {(row["run_id"], row["output_key"]): row for row in document["outputs"]}
    for run in manifest["runs"]:
        for key, entry in (read(f"outputs/{run['run_id']}.json") or {}).items():
            row = listed.pop((run["run_id"], key), None)
            if row is None or [row["instance_sha256"], row["status"], row["reason"]] != [entry["instance"]["hash"], entry["output"]["status"], reason(key, entry["output"]["status"], entry["output"].get("reason"))]:
                out.append(f"output list: {key} of {run['run_id']} is missing or differs from the sealed output")
    out += [f"output list: {key} of {run} is not a sealed output" for run, key in listed]
    differ("the set of pairs", [(item["a"], item["b"]) for item in document["comparisons"]], [(item["a"], item["b"]) for item in manifest["pairs"]])
    for item in document["comparisons"]:
        record = read(item["source"]["file"])
        if record is not None:
            differ(f"comparison {item['id']}", item, comparison(record, document["runs"]))
    outputs = {run["run_id"]: read(f"outputs/{run['run_id']}.json") or {} for run in manifest["runs"]}
    if document["episodes"] is not None:
        import compare
        out += reconstruction.binding_problems(document["episodes"], manifest, check["native_verification"], outputs, compare.definitions(), rules.load(), recomputed)
    elif reconstruction.applies(outputs) and "episodes" not in PROFILES[profile]:
        out.append("the reconstructed episodes are left out")
    notes = read("limitations.json") or {}
    differ("the limitation statements", [(item["source"]["key"], item["text"]) for item in document["statements"]], [(f"{scope}.{index}", text) for scope, texts in notes.items() for index, text in enumerate(texts)])
    out += [f"statement source {item['source']['file']} is not a sealed file" for item in document["statements"] if item["source"]["file"] not in manifest["files"]]
    now = capsule.annotations(folder)
    differ("the author's notes record", [document["annotations"]["documentation"], document["annotations"]["sha256"]], [now["documentation"], now["annotations_sha256"]])
    legacy = document["handoff"]["legacy_page"]
    if legacy is not None and (Path(page_directory) / legacy).resolve() != (ROOT / "runs" / "workbench" / "index.html").resolve():
        out.append("the link to the run-level page does not resolve to it")
    return out
