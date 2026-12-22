"""Build, check and read capsules: sealed, versioned snapshots of run evidence and the outputs computed from it (docs/contracts/capsules.md)."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import evidence
import measures
from evidence import EvidenceError

ROOT = Path(__file__).resolve().parents[1]
CAPSULES = ROOT / "runs" / "capsules"
FORMAT_VERSION = "0.2"
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
CAPSULE_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{12}")
MANIFEST = "manifest.json"
# Human-written and outside the seal: editing it changes no capsule identity and no evidence status.
ANNOTATIONS = "annotations.json"
HEX64 = re.compile(r"[0-9a-f]{64}")
MANIFEST_FIELDS = {"format_version": str, "capsule_id": str, "name": str, "created_at": str, "runs": list, "pairs": list, "analysis_parameters": dict, "definitions": dict, "register": dict, "dramdpnd": dict, "files": dict}
RUN_FIELDS = {"run_id": str, "artifact": str, "evidence_status": str, "metadata_sha256": str, "output_manifest_sha256": str, "simulator_revision": str, "simulator_sha256": str, "configuration_sha256": str, "stimulus_sha256": dict, "started_at": str, "experiment": dict}
INSTANCE_FIELDS = {"definition": str, "version": str, "role": str, "parameters": dict, "hash": str}


class CapsuleError(EvidenceError):
    pass


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode()


def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def configuration_hash(run, metadata):
    """SHA-256 of the canonical flattened configuration (compare.flatten_yaml); it shows neither semantic equivalence nor unseen status."""
    from compare import flatten_yaml
    return digest(flatten_yaml(evidence.safe_file(run, metadata["configuration"]["file"]).read_text()))


def run_identity(run):
    """What a capsule records of one run, recomputed from the native evidence; evidence_status comes from evidence.verify."""
    check = evidence.verify(run)
    metadata = check["metadata"]
    if metadata is None:
        return {"run_id": run.name, "artifact": run.parent.name, "evidence_status": check["status"], "issues": check["issues"]}
    return {"run_id": run.name, "artifact": run.parent.name, "evidence_status": check["status"], "metadata_sha256": evidence.sha256(run / "metadata.json"),
            "output_manifest_sha256": metadata.get("output_manifest_sha256"), "simulator_revision": metadata.get("source_revision"), "simulator_sha256": metadata.get("simulator_sha256"),
            "configuration_sha256": configuration_hash(run, metadata), "stimulus_sha256": {item["file"]: item["sha256"] for item in metadata["workloads"]},
            "started_at": metadata.get("started_at"), "registration": metadata.get("registration"),
            "experiment": {key: (metadata.get("experiment") or {}).get(key) for key in ("name", "configuration")}}


def repository_state():
    """The DRAMdpnd revision, and whether the working tree differs from it (tracked changes and untracked files that are not ignored)."""
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    status = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True)
    paths = [line for line in status.stdout.splitlines() if line.strip()]
    return {"revision": head.stdout.strip() or None, "working_tree_differs": bool(paths) or status.returncode != 0, "differing_paths": len(paths)}


def register_state(path=None):
    import rules
    path = path or rules.REGISTER
    register = rules.load(path)
    return {"file": str(Path(path).relative_to(ROOT)) if Path(path).is_relative_to(ROOT) else str(path), "sha256": evidence.sha256(Path(path)), "version": register["register"]["version"],
            "contract": register["register"].get("contract"), "rules": {rule["id"]: rule["version"] for rule in register.get("rule", [])}}


def stored(value):
    """A stored output always has a status and a value: result-shaped outputs are kept, other dicts are wrapped as observed."""
    if isinstance(value, dict) and "status" in value and "value" in value:
        return value
    return {"status": value.get("status", "observed") if isinstance(value, dict) else "observed", "value": value, "excluded": value.get("excluded", {}) if isinstance(value, dict) else {}, "reason": None}


def run_outputs(run, storm_gap=None, window=None):
    """Every output a capsule stores for one run, each with the definition instance it was computed under, and the limitations they carry."""
    import abo_analysis
    import episodes
    from compare import flatten_yaml
    result = abo_analysis.summary(run, storm_gap, window)
    work = result["mitigation_work"]
    metadata = evidence.verify(run)["metadata"]
    unsupported = abo_analysis.mapping_unsupported(flatten_yaml(evidence.safe_file(run, metadata["configuration"]["file"]).read_text()), metadata.get("source_revision"))
    values = {"storms": result["storms"], "mitigation_work.per_storm": work["per_storm"], "mitigation_work.stimulus": work["stimulus"], "mitigation_work.act_row_containment": work["act_row_containment"],
              "mitigation_work.ordered_input": work["ordered_input"], "mitigation_work.bank_exclusivity": work["bank_exclusivity"],
              "mitigation_work.mapping_support": measures.result("observed", {"supported": unsupported is None, "reason": unsupported}, {}),
              "abo_delay": result["abo_delay"], "rank_offsets": result["rank_offsets"], "refresh_phase": result["refresh_phase"], "refab_rank_offset": result["refab_rank_offset"], "refresh_collision": result["refresh_collision"]}
    values |= {f"recovery_classification.{end}": item for end, item in result["recovery_classification"]["pairs"].items()}
    outputs = {key: {"instance": result["instances"][key], "output": stored(value)} for key, value in values.items()}
    recovery = episodes.run_abo_recovery(run)
    for end, item in recovery["recovery_latency"].items():
        scope = f"rank {end.removeprefix('derived_end_rank')}" if end.startswith("derived_end_rank") else "channel"
        outputs[f"recovery_latency.{end}"] = {"instance": measures.instance("recovery_latency", episodes.RECOVERY_LATENCY, pair=end, scope=scope), "output": stored(item)}
    for key, item in recovery["alert_latency"].items():
        outputs[f"alert_latency.{key}"] = {"instance": measures.instance("alert_latency", episodes.ALERT_LATENCY, pair=key, scope="channel"), "output": stored(item)}
    limitations = list(recovery.get("limitations", [])) + [f"{key}: {item['output']['status']} ({item['output']['reason']})" for key, item in outputs.items() if item["output"]["status"] in ("not_modeled", "inconclusive")]
    return outputs, limitations


def pair_record(run_a, run_b, intervention):
    """The comparison contract of one declared pair, with per-measure validity for the episode and analysis measures."""
    import compare
    result = compare.compare(run_a, run_b, intervention, with_episodes=True)
    statuses = (result["runs"]["a"]["evidence_status"], result["runs"]["b"]["evidence_status"])
    observed = {"a": compare.observed_kinds(compare.load(run_a)), "b": compare.observed_kinds(compare.load(run_b))}
    return {"a": run_a.name, "b": run_b.name, "intervention": intervention, "contract_version": result["contract_version"], "contract": result["contract"], "measures": result["measures"],
            "analysis_measures": compare.validity(result["contract"], statuses, compare.ANALYSIS_MEASURES, observed), "known_limitations": result["known_limitations"]}


def definitions():
    """Every definition with its version, role and hash, as compare.py hashes them for measurement equivalence."""
    import compare
    tables = compare.MEASURES | compare.EPISODE_MEASURES | compare.REQUEST_MEASURES | compare.ANALYSIS_MEASURES
    return {"measures": {name: {"version": spec["version"], "role": spec["role"], "hash": measures.spec_hash(spec)} for name, spec in sorted(tables.items())}, "components": compare.definitions()}


def capsule_id(manifest):
    """The identity a manifest's content implies: its creation time and the first 12 hexadecimal digits of the SHA-256 over every other manifest field, the file hashes included."""
    stamp = datetime.fromisoformat(manifest["created_at"]).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{digest({key: value for key, value in manifest.items() if key != 'capsule_id'})[:12]}"


def seal(parent, manifest, files):
    """Write files and a manifest that hashes every one of them into a new directory under `parent`, named by the identity the content implies; refuses an existing one."""
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".building-", dir=parent))
    try:
        for relative, data in files.items():
            path = staging / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(canonical(data) + b"\n")
        manifest = dict(manifest, files={relative: evidence.sha256(staging / relative) for relative in sorted(files)})
        manifest["capsule_id"] = capsule_id(manifest)
        target = parent / manifest["capsule_id"]
        if target.exists():
            raise CapsuleError(f"{target} exists; a capsule is never modified")
        (staging / MANIFEST).write_bytes(canonical(manifest) + b"\n")
        staging.rename(target)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return target


def build(name, runs, pairs=(), intervention=(), storm_gap=None, window=None, root=None):
    """Assemble a capsule NAME from existing run evidence through the uncached path. Returns the new capsule directory; annotations are written afterwards, outside the seal."""
    if not NAME.fullmatch(name):
        raise CapsuleError("capsule name must be lowercase letters, digits and hyphens")
    evidence.CACHE.update(enabled=False, reads=[])
    paths = {run_id: evidence.run_path(run_id) for run_id in runs}
    identities = [run_identity(path) for path in paths.values()]
    invalid = [f"{item['run_id']}: {item['evidence_status']}" for item in identities if item["evidence_status"] != "VALID"]
    if invalid:
        raise CapsuleError("every run's native evidence must be VALID: " + "; ".join(invalid))
    from compare import flatten_yaml
    files, limitations, instances = {}, {}, {}
    for run_id, path in paths.items():
        outputs, notes = run_outputs(path, storm_gap, window)
        files[f"outputs/{path.name}.json"] = outputs
        files[f"configuration/{path.name}.json"] = flatten_yaml(evidence.safe_file(path, evidence.verify(path)["metadata"]["configuration"]["file"]).read_text())
        limitations[path.name] = notes
        instances |= {item["instance"]["hash"]: item["instance"] for item in outputs.values()}
    for a, b in pairs:
        if a not in paths or b not in paths:
            raise CapsuleError(f"pair {a}:{b} names a run outside --runs")
        record = pair_record(paths[a], paths[b], list(intervention))
        files[f"pairs/{paths[a].name}__{paths[b].name}.json"] = record
        limitations[f"{paths[a].name}:{paths[b].name}"] = record["known_limitations"]
    files["limitations.json"] = limitations
    manifest = {"format_version": FORMAT_VERSION, "name": name, "created_at": datetime.now(timezone.utc).isoformat(), "runs": identities,
                "pairs": [{"a": paths[a].name, "b": paths[b].name, "intervention": list(intervention)} for a, b in pairs],
                "analysis_parameters": {"storm_gap": storm_gap, "window": window}, "definitions": definitions() | {"instances": dict(sorted(instances.items()))},
                "register": register_state(), "dramdpnd": repository_state()}
    return seal((Path(root) if root else CAPSULES) / name, manifest, files)


def resolve(reference, root=None):
    """NAME or NAME/CAPSULE_ID under runs/capsules; NAME alone names its newest capsule."""
    base = Path(root) if root else CAPSULES
    parts = reference.split("/")
    if len(parts) not in (1, 2) or not NAME.fullmatch(parts[0]) or (len(parts) == 2 and not CAPSULE_ID.fullmatch(parts[1])):
        raise CapsuleError(f"capsule reference {reference!r} is not NAME or NAME/CAPSULE_ID")
    if len(parts) == 2:
        target = base / parts[0] / parts[1]
        if not (target / MANIFEST).is_file():
            raise CapsuleError(f"no capsule {reference}")
        return target
    found = sorted(path for path in (base / parts[0]).glob("*") if CAPSULE_ID.fullmatch(path.name) and (path / MANIFEST).is_file()) if (base / parts[0]).is_dir() else []
    if not found:
        raise CapsuleError(f"no capsule named {reference}")
    return found[-1]


def manifest_hash(folder):
    return evidence.sha256(Path(folder) / MANIFEST)


def read_manifest(folder):
    """The parsed manifest, or a CapsuleError naming why it cannot be read."""
    try:
        manifest = json.loads((Path(folder) / MANIFEST).read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise CapsuleError(f"manifest unreadable: {error}") from error
    if not isinstance(manifest, dict):
        raise CapsuleError("manifest is not a JSON object")
    return manifest


def load_manifest(folder):
    manifest = read_manifest(folder)
    if manifest.get("format_version") != FORMAT_VERSION:
        raise CapsuleError(f"capsule format {manifest.get('format_version')!r} is not the expected {FORMAT_VERSION}")
    return manifest


def safe_relative(path):
    parts = Path(path).parts
    return bool(parts) and not Path(path).is_absolute() and ".." not in parts and path not in (MANIFEST, ANNOTATIONS)


def instance_problem(instance):
    """Why a definition instance cannot be read, or None; readers index by its hash and iterate its parameters."""
    if not isinstance(instance, dict) or any(key not in instance for key in INSTANCE_FIELDS):
        return "incomplete definition instance"
    if not isinstance(instance["hash"], str) or not HEX64.fullmatch(instance["hash"]):
        return "definition instance hash is not a SHA-256"
    wrong = [key for key, kind in INSTANCE_FIELDS.items() if not isinstance(instance[key], kind)]
    return f"definition instance {', '.join(wrong)} is not {'an object' if wrong == ['parameters'] else 'of its type'}" if wrong else None


def manifest_problems(manifest, folder):
    """Structural checks of a manifest: required fields and types, run records, the file inventory each run and pair needs, definitions and identity."""
    problems = [f"manifest field {key} is missing or not a {kind.__name__}" for key, kind in MANIFEST_FIELDS.items() if not isinstance(manifest.get(key), kind)]
    if problems:
        return problems
    if manifest["format_version"] != FORMAT_VERSION:
        return [f"capsule format {manifest['format_version']!r} is not the expected {FORMAT_VERSION}"]
    try:
        implied = capsule_id(manifest)
    except (ValueError, TypeError) as error:
        return [f"created_at is not an ISO 8601 time: {error}"]
    if manifest["capsule_id"] != implied:
        problems.append(f"capsule_id {manifest['capsule_id']} is not the identity its content implies ({implied})")
    if manifest["capsule_id"] != Path(folder).name:
        problems.append(f"manifest capsule_id {manifest['capsule_id']!r} differs from the directory {Path(folder).name}")
    files = manifest["files"]
    problems += [f"file inventory entry {path!r} is not a safe relative path with a SHA-256" for path, value in files.items() if not safe_relative(path) or not isinstance(value, str) or not HEX64.fullmatch(value)]
    if not manifest["runs"]:
        problems.append("the manifest records no run")
    run_ids = []
    for number, run in enumerate(manifest["runs"], 1):
        if not isinstance(run, dict):
            problems.append(f"run record {number} is not an object")
            continue
        missing = [key for key, kind in RUN_FIELDS.items() if not isinstance(run.get(key), kind)]
        if missing:
            problems.append(f"run record {number} lacks {', '.join(missing)}")
            continue
        run_ids.append(run["run_id"])
        if run["evidence_status"] != "VALID":
            problems.append(f"run {run['run_id']}: recorded evidence status {run['evidence_status']}")
        if not all(isinstance(run["experiment"].get(key), str) for key in ("name", "configuration")):
            problems.append(f"run {run['run_id']}: experiment lacks a name and a configuration")
        if run.get("registration") is not None and not isinstance(run["registration"], dict):
            problems.append(f"run {run['run_id']}: registration is neither absent nor an object")
        problems += [f"run {run['run_id']}: {relative} is not in the file inventory" for relative in (f"outputs/{run['run_id']}.json", f"configuration/{run['run_id']}.json") if relative not in files]
    if len(set(run_ids)) != len(run_ids):
        problems.append("a run is recorded twice")
    seen = set()
    for pair in manifest["pairs"]:
        if not isinstance(pair, dict) or pair.get("a") not in run_ids or pair.get("b") not in run_ids:
            problems.append(f"pair {pair!r} names a run the manifest does not record")
            continue
        if pair["a"] == pair["b"]:
            problems.append(f"pair {pair['a']}:{pair['b']} compares a run with itself")
        if (pair["a"], pair["b"]) in seen:
            problems.append(f"pair {pair['a']}:{pair['b']} is recorded twice")
        seen.add((pair["a"], pair["b"]))
        if f"pairs/{pair['a']}__{pair['b']}.json" not in files:
            problems.append(f"pair {pair['a']}:{pair['b']} has no contract file in the inventory")
    if "limitations.json" not in files:
        problems.append("limitations.json is not in the file inventory")
    definitions = manifest["definitions"]
    if not all(isinstance(definitions.get(key), dict) and definitions[key] for key in ("measures", "components", "instances")):
        problems.append("definitions needs non-empty measures, components and instances")
    else:
        problems += [f"definitions.instances entry {str(key)[:12]}: {instance_problem(item) or 'is listed under another hash'}" for key, item in definitions["instances"].items() if instance_problem(item) or item["hash"] != key]
        problems += [f"definitions.components {key}: not a SHA-256" for key, value in definitions["components"].items() if not isinstance(value, str) or not HEX64.fullmatch(value)]
    if not isinstance(manifest["register"].get("sha256"), str) or not isinstance(manifest["register"].get("rules"), dict) or "version" not in manifest["register"]:
        problems.append("register needs its SHA-256, version and rule versions")
    return problems


def content_problems(folder, manifest):
    """The sealed files have the nested types their readers need: outputs with a complete listed instance and a known status, configuration objects and pair contracts."""
    problems = []
    instances = manifest["definitions"]["instances"]

    def read(relative):
        try:
            return json.loads((Path(folder) / relative).read_text())
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            problems.append(f"{relative}: unreadable: {error}")
            return None

    for run in manifest["runs"]:
        configuration = read(f"configuration/{run['run_id']}.json")
        if configuration is not None and not isinstance(configuration, dict):
            problems.append(f"configuration/{run['run_id']}.json: is not a JSON object")
        relative = f"outputs/{run['run_id']}.json"
        outputs = read(relative)
        if outputs is None:
            continue
        if not isinstance(outputs, dict) or not outputs:
            problems.append(f"{relative}: holds no outputs")
            continue
        for key, entry in outputs.items():
            instance = entry.get("instance") if isinstance(entry, dict) else None
            output = entry.get("output") if isinstance(entry, dict) else None
            if instance_problem(instance):
                problems.append(f"{relative} {key}: {instance_problem(instance)}")
            elif instances.get(instance["hash"]) != instance:
                problems.append(f"{relative} {key}: definition instance {str(instance['hash'])[:12]} is not the one the manifest lists")
            if not isinstance(output, dict) or output.get("status") not in measures.STATUSES:
                problems.append(f"{relative} {key}: stored result has no known status")
    for pair in manifest["pairs"]:
        relative = f"pairs/{pair['a']}__{pair['b']}.json"
        record = read(relative)
        if record is not None and (not isinstance(record, dict) or not isinstance(record.get("contract"), dict) or not all(isinstance(item, dict) for item in record["contract"].values()) or not all(isinstance(record.get(key, {}), dict) for key in ("measures", "analysis_measures"))):
            problems.append(f"{relative}: has no contract object of field objects, or its measures are not objects")
    return problems


def annotations(folder):
    """The human annotation beside the seal: complete, incomplete or malformed, with its hash when present."""
    path = Path(folder) / ANNOTATIONS
    if not path.is_file():
        return {"documentation": "incomplete", "annotations_sha256": None, "note": "no annotations.json; intent and findings are written by a person"}
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        return {"documentation": "malformed", "annotations_sha256": evidence.sha256(path), "note": f"annotations.json unreadable: {error}"}
    if not isinstance(data, dict) or not all(isinstance(data.get(key), str) for key in ("intent", "findings")):
        return {"documentation": "malformed", "annotations_sha256": evidence.sha256(path), "note": "annotations.json needs intent and findings as strings"}
    complete = all(data[key].strip() for key in ("intent", "findings"))
    return {"documentation": "complete" if complete else "incomplete", "annotations_sha256": evidence.sha256(path), "note": None if complete else "intent or findings is empty"}


def native_identity(run_id):
    """The run's identity from its native evidence, or None when the run directory is absent on this machine."""
    try:
        path = evidence.run_path(run_id)
    except EvidenceError as error:
        if "not found" in str(error):
            return None
        raise
    return run_identity(path)


def check(folder, identity=native_identity):
    """Evidence status (VALID or INVALID), native verification per run and documentation status, reported apart."""
    folder = Path(folder)
    out = {"status": "INVALID", "issues": [], "capsule": str(folder), "capsule_id": None, "manifest_sha256": None, "format_version": None, "native_verification": {}} | annotations(folder)
    try:
        manifest = read_manifest(folder)
    except CapsuleError as error:
        return out | {"issues": [str(error)]}
    out.update(capsule_id=manifest.get("capsule_id"), manifest_sha256=manifest_hash(folder), format_version=manifest.get("format_version"))
    problems = manifest_problems(manifest, folder)
    if problems:
        return out | {"issues": problems}
    issues = []
    listed = manifest["files"]
    present = {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()} - {MANIFEST, ANNOTATIONS}
    issues += [f"{relative}: not listed in the manifest" for relative in sorted(present - set(listed))]
    issues += [f"{relative}: missing" for relative in sorted(set(listed) - present)]
    issues += [f"{relative}: hash differs from the manifest" for relative in sorted(set(listed) & present) if evidence.sha256(folder / relative) != listed[relative]]
    if not issues:
        issues += content_problems(folder, manifest)
    previous = evidence.CACHE.get("enabled")
    evidence.CACHE.update(enabled=False)
    try:
        for recorded in manifest["runs"]:
            try:
                now = identity(recorded["run_id"])
            except EvidenceError as error:
                issues.append(f"run {recorded['run_id']}: {error}")
                out["native_verification"][recorded["run_id"]] = "failed"
                continue
            if now is None:
                out["native_verification"][recorded["run_id"]] = "unavailable"
                continue
            differences = [f"run {recorded['run_id']}: {key} differs from the capsule" for key in sorted(recorded) if key != "evidence_status" and now.get(key) != recorded[key]]
            if now.get("evidence_status") != "VALID":
                differences.insert(0, f"run {recorded['run_id']}: native evidence is {now.get('evidence_status')}")
            issues += differences
            out["native_verification"][recorded["run_id"]] = "failed" if differences else "verified"
    finally:
        evidence.CACHE.update(enabled=previous)
    unavailable = sorted(run for run, state in out["native_verification"].items() if state == "unavailable")
    limitations = [f"native evidence of {run} is not on this machine; its stored outputs were checked against the seal only" for run in unavailable]
    return out | {"status": "INVALID" if issues else "VALID", "issues": issues, "limitations": limitations}


def read_output(folder, run_id, key, expected):
    """One stored output, refused unless its definition version and instance hash equal `expected` ({"version", "hash"})."""
    manifest = load_manifest(folder)
    relative = f"outputs/{run_id}.json"
    if relative not in manifest["files"] or evidence.sha256(Path(folder) / relative) != manifest["files"][relative]:
        raise CapsuleError(f"{relative} is missing or differs from the manifest")
    outputs = json.loads((Path(folder) / relative).read_text())
    if key not in outputs:
        raise CapsuleError(f"{run_id} stores no output {key}")
    found = outputs[key]["instance"]
    if found["version"] != expected["version"] or found["hash"] != expected["hash"]:
        raise CapsuleError(f"{key} of {run_id} was computed under {found['definition']} {found['version']} ({found['hash'][:12]}); the reader expects {expected['version']} ({expected['hash'][:12]})")
    return outputs[key]["output"]
