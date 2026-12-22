"""Compare two recorded runs under the comparison contract (docs/contracts/comparison-contract.md).

Every contract field carries `basis` (how it was established) and `assessment` (what the check found)
separately. Fields are filled only from recorded evidence or explicit user declarations.

Command-level measure dependencies (set on 2026-12-10). All command-level measures count whole runs:

| Measure | Depends on |
| --- | --- |
| command_counts | intervention, controlled_variables, workload_equivalence, observation_equivalence, measurement_equivalence, termination_condition |
| command_type_distribution | intervention, controlled_variables, workload_equivalence, observation_equivalence, measurement_equivalence, termination_condition |
| resource_counts | intervention, controlled_variables, workload_equivalence, observation_equivalence, measurement_equivalence, termination_condition |
| command_alignment | intervention, controlled_variables, observation_equivalence, measurement_equivalence |
"""

import bisect
import hashlib
import inspect
import json
import re
from collections import Counter

import evidence
from evidence import EvidenceError
from measures import QUANTILE_RULE, quantile, ratio, result, shown, spec_hash

SCHEMA_VERSION = 1
CONTRACT_VERSION = "0.6"
BASES = ("checked", "declared", "unknown")
ASSESSMENTS = ("satisfied", "violated", "inconclusive", "not_applicable")
FIELDS = ("intervention", "controlled_variables", "workload_equivalence", "observation_window", "observation_equivalence", "measurement_equivalence", "termination_condition", "known_limitations")
REFUSED = ("INVALID", "INCOMPLETE", "UNSUPPORTED")
# Dependency sets follow the "Contract dependencies" table of docs/contracts/measures.md; a test parses that table.
BASE_DEPENDENCIES = ("intervention", "controlled_variables", "observation_equivalence", "measurement_equivalence")
WORK_DEPENDENCIES = BASE_DEPENDENCIES + ("workload_equivalence", "termination_condition")
LATENCY_DEPENDENCIES = BASE_DEPENDENCIES + ("observation_window",)
INTERRUPTION_DEPENDENCIES = ("intervention", "controlled_variables", "observation_window", "observation_equivalence")
# The bounds of each window kind a measure declares; observation_window reports them with the values of both runs.
WINDOWS = {"whole_run": "every record of the run, whatever warm-up is declared; such measures do not depend on observation_window",
           "warmup_to_end": "from the declared warm-up end to MemorySystem/memory_system_cycles, the end cycle interruption and the abo_recovery latencies use (episodes.run_episodes)",
           "core_logging_prefix": "the logged prefix of one core's requests, per core; its population is assessed by that core's scoped workload_equivalence",
           "stimulus": "the stimulus files of the run, read through the address mapping; no cycle window applies",
           "declared_input_window": "the input window [start, end) the caller declares for the ordered-input measure, or the whole run; it is a parameter of the definition instance, not observation_window"}
# Command-level measures count whole runs; they are not window-bounded even when a warm-up is declared.
MEASURES = {
    "command_counts": {"window": "whole_run", "version": "0.1", "role": "output", "depends_on": WORK_DEPENDENCIES, "definition": "Number of native command records per command type in each run and their difference (B minus A)"},
    "command_type_distribution": {"window": "whole_run", "version": "0.2", "role": "output", "depends_on": WORK_DEPENDENCIES, "definition": "Share of each command type among all records of a run, with the record count as denominator"},
    "resource_counts": {"window": "whole_run", "version": "0.1", "role": "output", "depends_on": WORK_DEPENDENCIES, "definition": "Records per logical channel, rank, bank group and bank, only when both runs share an address-vector schema"},
    "command_alignment": {"window": "whole_run", "version": "0.1", "role": "output", "depends_on": BASE_DEPENDENCIES, "definition": "Common prefix of the two command streams by exact (cycle, command, address) equality and the first divergence or early end"},
}
# Measures added by --episodes. Episode and request-level definitions are in episodes.py and latency_log.py.
EPISODE_MEASURES = {
    "episode_counts": {"window": "whole_run", "version": "0.1", "role": "output", "depends_on": WORK_DEPENDENCIES, "definition": "refresh, periodic_rfm and abo_recovery episodes per run, with right-censoring counts"},
    "interruption": {"window": "warmup_to_end", "version": "0.1", "role": "output", "depends_on": INTERRUPTION_DEPENDENCIES, "definition": "per rank, the share of the window covered by REFab and RFMab intervals"},
    "alert_latency": {"window": "warmup_to_end", "version": "0.4", "role": "output", "statistics": QUANTILE_RULE, "depends_on": LATENCY_DEPENDENCIES, "definition": "abo_recovery episodes, per boundary pair: alert to the channel's derived completion, and alert to the delay end"},
    "recovery_latency": {"window": "warmup_to_end", "version": "0.4", "role": "output", "statistics": QUANTILE_RULE, "depends_on": LATENCY_DEPENDENCIES, "definition": "per boundary pair from the provisional back-off start: to the channel's derived completion, to each rank's derived completion, and to the back-off end"},
}
# Request-level measures are scoped to one logged core; workload_equivalence is assessed over that scope (comparison contract, scoped populations).
REQUEST_MEASURES = {
    "request_latency": {"window": "core_logging_prefix", "version": "0.3", "role": "output", "statistics": QUANTILE_RULE, "scope": "requests of one logged core", "depends_on": WORK_DEPENDENCIES, "definition": "per logged BHO3 core: count, mean, p99 as sorted[min(n-1, floor(0.99 n))], and max of the logged latency"},
    "rfm_overlap": {"window": "core_logging_prefix", "version": "0.2", "role": "output", "scope": "requests of one logged core", "depends_on": WORK_DEPENDENCIES, "relation": "associated", "definition": "share of logged requests whose lifetime [memory_cycle(arrive - latency), memory_cycle(arrive)] intersects an RFMab interval [issue, issue + tRFM), and the mean latency of each group"},
}
# Analysis measures of scripts/abo_analysis.py, one row per definition. Inputs observe the stimulus and the ACT stream; outputs are computed from mechanism events, episodes or storms.
# Their versions and roles are the abo_analysis definitions' own; definitions() hashes them.
def analysis_measures():
    import abo_analysis
    rows = {"stimulus_rows": (abo_analysis.STIMULUS_ROWS, "stimulus", BASE_DEPENDENCIES), "mapping_support": (abo_analysis.MAPPING_SUPPORT, "stimulus", BASE_DEPENDENCIES),
            "act_row_containment": (abo_analysis.ACT_ROW_CONTAINMENT, "whole_run", BASE_DEPENDENCIES), "ordered_input": (abo_analysis.ORDERED_INPUT, "declared_input_window", BASE_DEPENDENCIES),
            "bank_exclusivity": (abo_analysis.BANK_EXCLUSIVITY, "stimulus", BASE_DEPENDENCIES), "storms": (abo_analysis.STORM, "whole_run", WORK_DEPENDENCIES),
            "mitigation_work": (abo_analysis.MITIGATION_WORK, "whole_run", BASE_DEPENDENCIES), "abo_delay": (abo_analysis.ABO_DELAY, "whole_run", BASE_DEPENDENCIES),
            "recovery_classification": (abo_analysis.RECOVERY_CLASSIFICATION, "whole_run", BASE_DEPENDENCIES), "rank_offsets": (abo_analysis.RANK_OFFSETS, "whole_run", BASE_DEPENDENCIES),
            "refresh_phase": (abo_analysis.REFRESH_PHASE, "whole_run", BASE_DEPENDENCIES), "refab_rank_offset": (abo_analysis.REFAB_RANK_OFFSET, "whole_run", BASE_DEPENDENCIES),
            "refresh_collision": (abo_analysis.REFRESH_COLLISION, "whole_run", BASE_DEPENDENCIES)}
    return {name: {"window": window, "version": spec["version"], "role": spec["role"], "depends_on": depends, "definition": f"abo_analysis {name}"} for name, (spec, window, depends) in rows.items()}


ANALYSIS_MEASURES = analysis_measures()
# Event kinds each measure observes (observation_equivalence is assessed over them) and the definitions whose hashes its measurement_equivalence covers.
OBSERVES = {name: ("commands",) for name in MEASURES} | {"episode_counts": ("commands", "mechanism"), "interruption": ("commands",), "alert_latency": ("commands", "mechanism"), "recovery_latency": ("commands", "mechanism"), "request_latency": ("requests",), "rfm_overlap": ("requests", "commands")} | {name: () for name in ("stimulus_rows", "mapping_support", "bank_exclusivity")} | {name: ("commands",) for name in ("act_row_containment", "ordered_input", "refab_rank_offset")} | {name: ("commands", "mechanism") for name in ("storms", "mitigation_work", "abo_delay", "recovery_classification", "rank_offsets", "refresh_phase", "refresh_collision")}
USES = {name: ("command_parser",) for name in MEASURES} | {
    "episode_counts": ("command_parser", "timing", "episode:refresh", "episode:periodic_rfm", "episode:abo_recovery", "prac_event_parser"),
    "interruption": ("command_parser", "timing", "interruption"),
    "alert_latency": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "alert_latency"),
    "recovery_latency": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "recovery_latency"),
    "request_latency": ("latency_log_parser",),
    "rfm_overlap": ("latency_log_parser", "command_parser", "timing"),
    "stimulus_rows": ("stimulus_reader", "mapping_support", "stimulus_rows"), "mapping_support": ("mapping_support",), "bank_exclusivity": ("stimulus_reader", "mapping_support", "bank_exclusivity"),
    "act_row_containment": ("command_parser", "stimulus_reader", "mapping_support", "act_row_containment"), "ordered_input": ("command_parser", "stimulus_reader", "mapping_support", "ordered_input"),
    "storms": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "abo_storm"),
    "mitigation_work": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "abo_storm", "stimulus_reader", "mapping_support", "mitigation_work"),
    "abo_delay": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "episode:abo_delay", "abo_delay"),
    "recovery_classification": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "recovery_classification"),
    "rank_offsets": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "rank_offsets"), "refresh_phase": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "refresh_phase"),
    "refab_rank_offset": ("command_parser", "refab_rank_offset"), "refresh_collision": ("command_parser", "timing", "prac_event_parser", "episode:abo_recovery", "refresh_collision"),
}
# Verified from source: BHO3Core::tick copies s_insts_retired into s_insts_recorded until the core reaches
# num_expected_insts or the cycle limit (wmb PRACLeak/ramulator2/src/frontend/impl/processor/bhO3/bhcore.cpp:145
# @c4809a8, qprac perf_analysis/.../bhcore.cpp @6fd217e, chronus src/.../bhcore.cpp @881a097).
COMPLETED_WORK = {artifact: {"scope": "Frontend", "key": r"insts_recorded_core_(\d+)", "meaning": "instructions retired per core until the core reached num_expected_insts or the cycle limit"} for artifact in ("wmb", "qprac", "chronus")}
# Verified only for PRACLeak @c4809a8: incremented when send succeeds (accepted, not completed).
ACCEPTED_REQUESTS = {"wmb": {"scope": "MemorySystem", "key": r"total_num_(read|write)_requests", "meaning": "requests accepted by the memory system (send succeeded); not completed work"}}


PARSER_VERSION = spec_hash(inspect.getsource(evidence.text_events) + inspect.getsource(evidence._text_trace) + inspect.getsource(evidence.binary_events))


def field(basis, assessment, evidence_items, note=""):
    # The contract invariants live here so no caller can build an inconsistent field.
    if basis not in BASES or assessment not in ASSESSMENTS:
        raise ValueError(f"unknown basis or assessment: {basis}, {assessment}")
    if basis == "unknown" and assessment in ("satisfied", "violated"):
        raise ValueError("a field with basis unknown is never satisfied or violated")
    return {"basis": basis, "assessment": assessment, "evidence": evidence_items, "note": note}


YAML_SUBSET = ("block mappings and block sequences indented with spaces; plain or single-line quoted scalars; '#' comment lines; one document. "
               "Refused: tabs in indentation, flow collections, block scalars, anchors, aliases, tags, document markers, multi-line scalars, duplicate keys, "
               "keys containing '/' or '[', and two paths that flatten to the same key.")


def flatten_yaml(text):
    """Flatten the block-style YAML subset (YAML_SUBSET) used by the copied configurations into path -> scalar; anything else raises."""
    out, stack, counters, scalar_indent, opened = {}, [], {}, None, set()

    def put(path, value, number):
        if path in out:
            raise EvidenceError(f"configuration line {number}: key path {path} appears twice")
        if path in opened:
            raise EvidenceError(f"configuration line {number}: key path {path} is both a mapping and a scalar")
        if value[:1] in ("'", '"') and (len(value) < 2 or value[-1] != value[0]):
            raise EvidenceError(f"configuration line {number}: quoted scalar does not close on its line")
        if value[:1] in ("{", "[", "|", ">", "&", "*", "!"):
            raise EvidenceError(f"configuration line {number} uses YAML outside the supported block subset")
        out[path] = value

    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if line[indent] == "\t":
            raise EvidenceError(f"configuration line {number}: tab in indentation")
        if scalar_indent is not None and indent > scalar_indent:
            raise EvidenceError(f"configuration line {number}: indented under a scalar value (multi-line scalar)")
        body = line.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        scalar_indent = None
        if body.startswith("- "):
            prefix = "/".join(key for _, key in stack)
            counters[prefix] = counters.get(prefix, -1) + 1
            stack.append((indent, f"[{counters[prefix]}]"))
            body = body[2:].strip()
            if ":" not in body or body[:1] in ("{", "["):
                put("/".join(key for _, key in stack), body, number)
                scalar_indent = indent
                continue
            indent += 2
        match = re.fullmatch(r"([^:\s&*!{\[/][^:/\[]*):(?:\s+(.*))?", body)
        if not match:
            raise EvidenceError(f"configuration line {number} uses YAML outside the supported block subset")
        if match[2]:
            put("/".join([*(key for _, key in stack), match[1]]), match[2], number)
            scalar_indent = indent
        else:
            path = "/".join([*(key for _, key in stack), match[1]])
            if path in opened:
                raise EvidenceError(f"configuration line {number}: mapping {path} appears twice")
            if path in out:
                raise EvidenceError(f"configuration line {number}: key path {path} is both a scalar and a mapping")
            opened.add(path)
            stack.append((indent, match[1]))
    return out


def configuration(run, metadata):
    record = metadata.get("configuration") if isinstance(metadata.get("configuration"), dict) else {}
    text = evidence.safe_file(run, record.get("file", "")).read_text()
    if record.get("file", "").endswith(".py"):
        # shortcut: Python configurations are compared line by line; upgrade if they become comparison inputs.
        return {f"line {number}": line for number, line in enumerate(text.splitlines(), 1) if line.strip()}
    return plugin_keys(flatten_yaml(text))


def plugin_keys(config):
    """Key plugin-list entries by impl instead of position, so inserting a plugin is one change; the order is kept."""
    names, rename, out = {}, {}, {}
    for key, value in config.items():
        match = re.fullmatch(r"(.*/plugins)/\[(\d+)\]/[^/]+/impl", key)
        if match:
            names.setdefault(match[1], []).append((int(match[2]), value))
    for prefix, items in names.items():
        seen = Counter()
        for index, impl in sorted(items):
            seen[impl] += 1
            rename[(prefix, index)] = impl if seen[impl] == 1 else f"{impl}#{seen[impl]}"
        out[f"{prefix}/order"] = ", ".join(rename[(prefix, index)] for index, _ in sorted(items))
    for key, value in config.items():
        match = re.fullmatch(r"(.*/plugins)/\[(\d+)\]/(.*)", key)
        name = f"{match[1]}/{rename.get((match[1], int(match[2])), f'[{match[2]}]')}/{match[3]}" if match else key
        if name in out:
            raise EvidenceError(f"plugin keys collide after normalization: {name}")
        out[name] = value
    return out


def explained(item, intervention):
    """A difference is covered by a declared path, or is a plugin order change that vanishes without the declared plugins."""
    if covered(item["path"], intervention):
        return True
    if not item["path"].endswith("/plugins/order"):
        return False
    prefix = item["path"][:-len("order")]
    def keep(value):
        return [name for name in (value or "").split(", ") if name and not covered(prefix + name, intervention)]
    return keep(item["a"]) == keep(item["b"])


def identity(run, metadata):
    environment = metadata.get("environment") if isinstance(metadata.get("environment"), dict) else {}
    command = metadata.get("command") if isinstance(metadata.get("command"), list) else None
    workloads = metadata.get("workloads") if isinstance(metadata.get("workloads"), list) else None
    return {
        "source_repository": metadata.get("source_repository"),
        "source_revision": metadata.get("source_revision"),
        "simulator_sha256": metadata.get("simulator_sha256"),
        "image_id": environment.get("image_id"),
        "workloads": None if workloads is None else [[item.get("file"), item.get("sha256")] for item in workloads if isinstance(item, dict)],
        # The timeout is an execution bound, not a simulation parameter; it stays in provenance only.
        "invocation": None if command is None else ["<TIMEOUT>" if index and command[index - 1] == "timeout" else re.sub(rf"(?<=/){re.escape(run.name)}(?=[/,]|$)", "<RUN_ID>", str(item)) for index, item in enumerate(command)],
    }


def covered(path, intervention):
    return any(path == item or path.startswith(item + "/") for item in intervention)


def differences(a, b):
    return [{"path": key, "a": a.get(key), "b": b.get(key)} for key in sorted(set(a) | set(b)) if a.get(key) != b.get(key)]


def statistics(stats, rule):
    found = {}
    for item in stats if isinstance(stats, list) else []:
        match = re.fullmatch(rule["key"], item["key"])
        if item["scope"] == rule["scope"] and match:
            found[item["key"]] = item["value"]
    return dict(sorted(found.items()))


def end_condition(config, work):
    # BHO3::is_finished checks only the blocking cores (traces), not no_wait_traces
    # (wmb PRACLeak/ramulator2/src/frontend/impl/processor/bhO3/bhO3.cpp:129 @c4809a8); core IDs list blocking cores first.
    expected = config.get("Frontend/num_expected_insts")
    blocking = sum(1 for key in config if re.fullmatch(r"Frontend/traces/\[\d+\]", key))
    if expected is None or not work or not blocking:
        return None
    cores = {int(re.search(r"(\d+)$", key)[1]): value for key, value in work.items()}
    return {"num_expected_insts": int(expected), "blocking_cores_reached": {f"core_{core}": cores.get(core, -1) >= int(expected) for core in range(blocking)}, "no_wait_cores_retired": {f"core_{core}": value for core, value in sorted(cores.items()) if core >= blocking}}


def schema(side):
    if side["artifact"] == "ramulator":
        return {"artifact": "ramulator", "components": side["levels"]}
    return {"artifact": side["artifact"], "components": 6, "reconstructed_address": side["artifact"] == "wmb"}


def load(run):
    check = evidence.verify(run)
    if check["status"] in REFUSED:
        raise EvidenceError(f"{run.parent.name}/{run.name} evidence is {check['status']}: " + "; ".join(check["issues"]))
    metadata = check["metadata"]
    if metadata is None:
        raise EvidenceError(f"{run.parent.name}/{run.name} has no metadata.json; its inputs and identity are not recorded")
    summary = evidence.analyze(run)
    events = [{"index": index, "cycle": item["cycle"], "command": item["command"], "address": list(item["address"]), **({"reconstructed_address": item["reconstructed_address"]} if item.get("reconstructed_address") is not None else {}), "source": item["source"], "source_line": item.get("source_line", item.get("entry_index"))} for index, item in enumerate(evidence.events(run, run.parent.name))]
    levels = next((item["levels"] for item in evidence.events(run, run.parent.name)), []) if run.parent.name == "ramulator" else None
    try:
        config, config_problem = configuration(run, metadata), None
    except (EvidenceError, OSError, UnicodeError) as error:
        config, config_problem = None, str(error)
    artifact = run.parent.name
    return {
        "run": run, "artifact": artifact, "metadata": metadata, "evidence_status": check["status"], "evidence_issues": check["issues"],
        "summary": summary, "events": events, "levels": levels, "config": config, "config_problem": config_problem,
        "identity": identity(run, metadata),
        "completed_work": statistics(summary["native_statistics"], COMPLETED_WORK[artifact]) if artifact in COMPLETED_WORK else None,
        "accepted_requests": statistics(summary["native_statistics"], ACCEPTED_REQUESTS[artifact]) if artifact in ACCEPTED_REQUESTS else None,
    }


def contract(a, b, intervention, warmup, user_limitations):
    fields, limitations = {}, []
    config_diff = None if a["config"] is None or b["config"] is None else differences(a["config"], b["config"])
    identity_diff = [dict(item, path="run/" + item["path"]) for item in differences(a["identity"], b["identity"])]
    unknown_identity = sorted(key for key in a["identity"] if a["identity"][key] is None or b["identity"][key] is None)
    all_diff = None if config_diff is None else [dict(item, path="config/" + item["path"]) for item in config_diff] + identity_diff

    if intervention is None:
        fields["intervention"] = field("unknown", "inconclusive", [], "no intervention declared; use --intervention PATH or --intervention none")
    elif all_diff is None:
        fields["intervention"] = field("declared", "inconclusive", [{"declared": intervention}], "configuration diff unavailable, declaration not checked")
    else:
        # Checked when the diff shows the declared change; declared when the recorded evidence cannot show it.
        absent = [path for path in intervention if not any(covered(item["path"], [path]) for item in all_diff)]
        extra = [item["path"] for item in all_diff if not explained(item, intervention)]
        record = [{"declared": intervention, "absent_from_diff": absent, "other_differences": extra}]
        if absent:
            fields["intervention"] = field("declared", "inconclusive", record, "the declared change is not visible in the recorded configuration or identity")
        else:
            fields["intervention"] = field("checked", "violated" if extra else "satisfied", record, ("the diff shows more than the declared change" if extra else "the diff shows exactly the declared change") if intervention else ("declared no intervention, but the runs differ" if extra else "declared no intervention; no differences"))

    if all_diff is None:
        fields["controlled_variables"] = field("unknown", "inconclusive", [{"configuration_problem": a["config_problem"] or b["config_problem"]}], "configuration could not be diffed")
    else:
        unexpected = [item for item in all_diff if not explained(item, intervention or [])]
        state = "violated" if unexpected else "inconclusive" if unknown_identity else "satisfied"
        fields["controlled_variables"] = field("checked", state, [{"unexpected_differences": unexpected, "covered_by_intervention": [item for item in all_diff if explained(item, intervention or [])], "unrecorded_identity": unknown_identity}])

    same_stimuli = a["identity"]["workloads"] is not None and a["identity"]["workloads"] == b["identity"]["workloads"]
    work_evidence = {"workloads_a": a["identity"]["workloads"], "workloads_b": b["identity"]["workloads"], "completed_work_a": a["completed_work"], "completed_work_b": b["completed_work"], "completed_work_meaning": COMPLETED_WORK.get(a["artifact"], {}).get("meaning"), "accepted_requests_a": a["accepted_requests"], "accepted_requests_b": b["accepted_requests"], "accepted_requests_meaning": ACCEPTED_REQUESTS.get(a["artifact"], {}).get("meaning")}
    # identity.md: ReadWriteTrace maps a stimulus to zero or one request, so equal work also needs equal dropped-stimulus sets, which no adapter observes yet.
    frontends = {(item["config"] or {}).get("Frontend/impl") for item in (a, b)}
    dropping = "ReadWriteTrace" in frontends
    work_evidence["dropped_stimuli"] = {"assessment": "inconclusive", "reason": "the frontend maps zero_or_one and dropped stimuli are not observed"} if dropping else {"assessment": "not_applicable", "reason": "no zero_or_one frontend"}
    if a["identity"]["workloads"] is None or b["identity"]["workloads"] is None:
        fields["workload_equivalence"] = field("unknown", "inconclusive", [work_evidence], "workload hashes not recorded")
    elif not same_stimuli:
        fields["workload_equivalence"] = field("checked", "violated", [work_evidence], "workload hashes differ")
    elif not a["completed_work"] or not b["completed_work"] or a["artifact"] != b["artifact"]:
        fields["workload_equivalence"] = field("checked", "inconclusive", [work_evidence], "identical stimuli; no completed-work statistic verified for this tree")
    elif a["completed_work"] != b["completed_work"]:
        fields["workload_equivalence"] = field("checked", "violated", [work_evidence], "identical stimuli; completed work compared per core")
    else:
        fields["workload_equivalence"] = field("checked", "inconclusive" if dropping else "satisfied", [work_evidence], "identical stimuli; completed work compared per core" + ("; dropped-stimulus sets not observed" if dropping else ""))

    if warmup is None:
        fields["observation_window"] = field("unknown", "inconclusive", [], "no warm-up declared in the run records")
    else:
        # The evidence names the bounds each window kind actually uses (WINDOWS); only warmup_to_end measures depend on this field.
        ends = [statistics(side["summary"]["native_statistics"], {"scope": "MemorySystem", "key": "memory_system_cycles"}).get("memory_system_cycles") for side in (a, b)]
        evidence_rows = [{"window": "warmup_to_end", "measures": sorted(name for name, spec in (MEASURES | EPISODE_MEASURES).items() if spec["window"] == "warmup_to_end"), "rule": WINDOWS["warmup_to_end"],
                          "start_cycle": warmup, "end_cycle_a": ends[0], "end_cycle_b": ends[1], "clock_domain": "controller cycles", "end_source": "MemorySystem/memory_system_cycles",
                          "window_length_a": None if ends[0] is None else ends[0] - warmup, "window_length_b": None if ends[1] is None else ends[1] - warmup, "equal_length_required": False},
                         {"window": "whole_run", "measures": sorted(name for name, spec in (MEASURES | EPISODE_MEASURES | ANALYSIS_MEASURES).items() if spec["window"] == "whole_run"), "rule": WINDOWS["whole_run"],
                          "first_recorded_cycle_a": a["summary"]["first_cycle"], "last_recorded_cycle_a": a["summary"]["last_cycle"], "first_recorded_cycle_b": b["summary"]["first_cycle"], "last_recorded_cycle_b": b["summary"]["last_cycle"]},
                         {"window": "core_logging_prefix", "measures": sorted(REQUEST_MEASURES), "rule": WINDOWS["core_logging_prefix"]}]
        assessment = "inconclusive" if None in ends else "satisfied" if all(warmup < end for end in ends) else "violated"
        fields["observation_window"] = field("declared", assessment, evidence_rows, "declared by the user; checked against the end of the window the windowed measures use" + ("; memory_system_cycles is not recorded for both runs" if None in ends else "") + "; equal lengths are required only for protection coverage, which is not implemented")

    observation = {side: observed_kinds(item)["commands"] for side, item in (("a", a), ("b", b))}
    fields["observation_equivalence"] = field("checked", "satisfied" if observation["a"] == observation["b"] else "violated", [observation], "command trace only; each measure is assessed over the event kinds it observes")
    fields["measurement_equivalence"] = field("checked", "satisfied", [{"measures": {name: spec_hash(spec) for name, spec in sorted((MEASURES | EPISODE_MEASURES | REQUEST_MEASURES | ANALYSIS_MEASURES).items())}, "definitions": definitions()}], "both runs measured by the same definitions in one invocation; each measure lists the definition hashes it uses")

    ends = {}
    for side, item in (("a", a), ("b", b)):
        metadata = item["metadata"]
        ends[side] = {"exit_status": metadata.get("exit_status"), "execution_status": metadata.get("execution_status"), "evidence_status": item["evidence_status"], "end_condition": end_condition(item["config"] or {}, item["completed_work"])}
    ok = all(end["exit_status"] == 0 and end["execution_status"] == "SUCCESS" and end["evidence_status"] == "VALID" and end["end_condition"] and all(end["end_condition"]["blocking_cores_reached"].values()) for end in ends.values())
    known_bad = any(end["exit_status"] not in (0, None) or end["execution_status"] in ("FAILED",) or (end["end_condition"] and not all(end["end_condition"]["blocking_cores_reached"].values())) for end in ends.values())
    conditions = [ends[side]["end_condition"] for side in ("a", "b")]
    same_condition = all(conditions) and conditions[0]["num_expected_insts"] == conditions[1]["num_expected_insts"] and conditions[0]["blocking_cores_reached"].keys() == conditions[1]["blocking_cores_reached"].keys()
    # No-wait progress is recorded here as evidence; its assessment effect belongs to workload_equivalence alone.
    cut_off = same_condition and conditions[0]["no_wait_cores_retired"] != conditions[1]["no_wait_cores_retired"]
    note = "same end rule reached in both runs" + ("; no-wait cores were cut off at different progress (assessed under workload_equivalence)" if cut_off else "")
    fields["termination_condition"] = field("checked", "violated" if known_bad or (ok and not same_condition) else "satisfied" if ok and same_condition else "inconclusive", [ends], note)

    limitations.append("Command records are selected commands immediately before device issue, not accepted or completed requests.")
    limitations.append("Address-vector components are logical coordinates and do not establish physical adjacency.")
    if any(side["artifact"] not in ACCEPTED_REQUESTS for side in (a, b)):
        limitations.append("Accepted-request statistics are not reported for trees where their meaning has not been verified from source.")
    if any(side["evidence_status"] != "VALID" for side in (a, b)):
        limitations.append("At least one run has UNVERIFIED evidence; every result is exploratory.")
    limitations.append("Dropped stimuli are not observed by the native traces.")
    fields["known_limitations"] = field("declared" if user_limitations else "checked", "not_applicable", [{"engine": limitations, "user": list(user_limitations)}])
    return fields, limitations + list(user_limitations)


def bank_addressed(event):
    return len(event["address"]) >= 4 and all(value >= 0 for value in event["address"][:4])


def resource_counts(events, upto=None):
    counts = Counter("/".join(map(str, event["address"][:4])) for event in events[:upto] if bank_addressed(event))
    return dict(sorted(counts.items()))


def observed(total):
    return "observed" if total else "not_observed"


def key(event):
    return (event["cycle"], event["command"], event["address"], event.get("reconstructed_address"))


def streams(a, b, context):
    counts_a, counts_b = Counter(e["command"] for e in a["events"]), Counter(e["command"] for e in b["events"])
    commands = sorted(set(counts_a) | set(counts_b))
    total_a, total_b = len(a["events"]), len(b["events"])
    out = {
        "command_counts": {"a": result(observed(total_a), dict(sorted(counts_a.items())), {}), "b": result(observed(total_b), dict(sorted(counts_b.items())), {}), "difference_b_minus_a": {c: counts_b[c] - counts_a[c] for c in commands}, "total_a": total_a, "total_b": total_b},
        "command_type_distribution": {side: result(observed(len(item["events"])), {c: ratio(counts[c], len(item["events"])) for c in commands}, {}) for side, item, counts in (("a", a, counts_a), ("b", b, counts_b))},
    }
    same_schema = schema(a) == schema(b)
    out["resource_counts"] = {"coordinates": "logical (channel/rank/bank group/bank)", **{side: result(observed(sum(map(bank_addressed, item["events"]))), resource_counts(item["events"]), {"records_without_bank_coordinates": sum(not bank_addressed(event) for event in item["events"])}) for side, item in (("a", a), ("b", b))}} if same_schema else {"status": "not_compared", "reason": "the runs expose different address-vector schemas"}
    tck = (a["summary"]["tCK_ps"], b["summary"]["tCK_ps"])
    alignable = a["artifact"] == b["artifact"] and a["summary"]["trace_format"] == b["summary"]["trace_format"] and same_schema and tck[0] is not None and tck[0] == tck[1]
    if not alignable:
        out["command_alignment"] = {"level": "count", "status": "not_aligned", "reason": "exact alignment needs the same artifact, trace format, address-vector schema and a known, equal clock", "tCK_ps": list(tck)}
        return out, alignable
    prefix = 0
    while prefix < min(total_a, total_b) and key(a["events"][prefix]) == key(b["events"][prefix]):
        prefix += 1
    window = lambda events: events[max(0, prefix - context):prefix + context + 1]
    alignment = {"level": "command", "common_prefix_length": prefix, "tCK_ps": tck[0], "clock_domain": "controller cycles"}
    if prefix == total_a == total_b:
        alignment["outcome"] = "identical"
    elif prefix < min(total_a, total_b):
        alignment.update(outcome="diverged", index=prefix, record_a=a["events"][prefix], record_b=b["events"][prefix], cycle_difference_b_minus_a=b["events"][prefix]["cycle"] - a["events"][prefix]["cycle"])
    else:
        longer = "a" if total_a > total_b else "b"
        alignment.update(outcome="early_end", index=prefix, ended="b" if longer == "a" else "a", continues=longer, next_record=(a if longer == "a" else b)["events"][prefix])
    if alignment["outcome"] != "identical":
        alignment["context"] = {"records": context, "a": window(a["events"]), "b": window(b["events"]), "resource_counts_before_index": resource_counts(a["events"], prefix)}
    out["command_alignment"] = alignment
    return out, alignable


def definitions():
    """Hashes of every parser, timing rule, episode and measure definition a measure can use."""
    import abo_analysis
    import episodes
    import latency_log
    import prac_events
    source = lambda *objects: spec_hash("".join(inspect.getsource(item) for item in objects))
    analysis = {"stimulus_reader": source(abo_analysis.trace_addresses, abo_analysis.rocorabach, abo_analysis.flat_bank, abo_analysis.stimuli), "mapping_support": spec_hash(abo_analysis.MAPPING_SUPPORT),
                "stimulus_rows": spec_hash(abo_analysis.STIMULUS_ROWS), "act_row_containment": spec_hash(abo_analysis.ACT_ROW_CONTAINMENT), "ordered_input": spec_hash(abo_analysis.ORDERED_INPUT),
                "bank_exclusivity": spec_hash(abo_analysis.BANK_EXCLUSIVITY), "abo_storm": spec_hash(abo_analysis.STORM), "mitigation_work": spec_hash(abo_analysis.MITIGATION_WORK), "abo_delay": spec_hash(abo_analysis.ABO_DELAY),
                "recovery_classification": spec_hash(abo_analysis.RECOVERY_CLASSIFICATION), "rank_offsets": spec_hash(abo_analysis.RANK_OFFSETS), "refresh_phase": spec_hash(abo_analysis.REFRESH_PHASE),
                "refab_rank_offset": spec_hash(abo_analysis.REFAB_RANK_OFFSET), "refresh_collision": spec_hash(abo_analysis.REFRESH_COLLISION)}
    return {"command_parser": PARSER_VERSION, "prac_event_parser": source(prac_events), "latency_log_parser": source(latency_log), "timing": source(episodes.timing),
            "interruption": spec_hash(episodes.INTERRUPTION), "alert_latency": spec_hash(episodes.ALERT_LATENCY), "recovery_latency": spec_hash(episodes.RECOVERY_LATENCY)} | {f"episode:{name}": spec_hash(spec) for name, spec in episodes.EPISODES.items()} | analysis


def observed_kinds(item):
    """Per event kind, what this run records and under which capability declaration; None when the kind is not recorded."""
    import latency_log
    import prac_events
    config, artifact = item["config"] or {}, item["artifact"]
    commands = {"artifact": artifact, "trace_format": item["summary"]["trace_format"], "recorder": "RAM2BIN recorder" if artifact == "ramulator" else "TraceRecorder controller plugin", "address_schema": schema(item), "parser_version": PARSER_VERSION}
    debug = any(key.endswith("/plugins/PRAC/ControllerPlugin/debug") and value == "true" for key, value in config.items())
    mechanism = {"artifact": artifact, "source": "PRAC plugin debug lines in stdout.txt", "capabilities": spec_hash(prac_events.CAPABILITIES)} if artifact == "wmb" and debug else None
    logged = config.get("Frontend/impl") == "BHO3" and config.get("Frontend/latency_path")
    requests = {"artifact": artifact, "source": "BHO3 latency_path log", "capability": spec_hash(latency_log.CAPABILITY), "mapping_rule": latency_log.MAPPING_RULE} if artifact == "wmb" and logged else None
    return {"commands": commands, "mechanism": mechanism, "requests": requests}


def observation_field(kinds, observed):
    """observation_equivalence over the event kinds one measure needs."""
    pairs = {kind: {"a": observed["a"][kind], "b": observed["b"][kind]} for kind in kinds}
    missing = [f"{kind} not recorded in {side}" for kind, pair in pairs.items() for side, value in pair.items() if value is None]
    if missing:
        return field("checked", "inconclusive", [pairs], "; ".join(missing))
    return field("checked", "satisfied" if all(pair["a"] == pair["b"] for pair in pairs.values()) else "violated", [pairs], "over " + ", ".join(kinds))


def validity(fields, statuses, specs=MEASURES, observed=None):
    gated = any(status != "VALID" for status in statuses)
    hashes = definitions()
    out = {}
    for name, spec in specs.items():
        own = dict(fields, observation_equivalence=observation_field(OBSERVES[name], observed)) if observed else fields
        blocking = [f"{dep}: basis {own[dep]['basis']}, {own[dep]['assessment']}" for dep in spec["depends_on"] if own[dep]["assessment"] != "satisfied"]
        reasons = blocking + (["run evidence is not VALID for both runs"] if gated else [])
        out[name] = {"claim_level": "exploratory" if reasons else "controlled", "depends_on": list(spec["depends_on"]), "reasons": reasons, "assumptions": [dep for dep in spec["depends_on"] if own[dep]["basis"] == "declared"], "window": spec["window"], "version": spec["version"], "version_hash": spec_hash(spec),
                     "observation_equivalence": own["observation_equivalence"], "definition_hashes": {key: hashes[key] for key in USES[name]}}
    return out


def gate_on_status(measure, results):
    """A result that is not_modeled or inconclusive in either run has no claim level (contract 0.5); observed and not_observed keep the field rules."""
    # A latency with two ends is a dict of results per end; any unavailable end removes the claim level.
    parts = [(label, part) for side, item in results for label, part in ([(side, item)] if "status" in item else [(f"{side} {end}", item[end]) for end in sorted(item)])]
    unavailable = [f"{label}: {item['status']}" + (f" ({item['reason']})" if item.get("reason") else "") for label, item in parts if item["status"] in ("not_modeled", "inconclusive")]
    if unavailable:
        measure.update(claim_level=None, reasons=measure["reasons"] + unavailable)
    return measure


def absent(error):
    # Parsers word a missing observation as "absent"; any other refusal is an evidence inconsistency.
    return result("not_modeled" if "absent" in str(error) else "inconclusive", None, {}, str(error))


def overlap_counter(issues, trfm, frontend_ratio, memory_ratio):
    """True when a request's lifetime intersects an RFMab interval [issue, issue + tRFM) in memory cycles."""
    from latency_log import memory_cycle
    def overlaps(arrive, latency):
        start, end = memory_cycle(arrive - latency, frontend_ratio, memory_ratio), memory_cycle(arrive, frontend_ratio, memory_ratio)
        i = bisect.bisect_right(issues, start - trfm)
        return i < len(issues) and issues[i] <= end
    return overlaps


def request_level(run, timing):
    """request_latency and rfm_overlap per logged BHO3 core."""
    import latency_log
    try:
        log = latency_log.run_log(run)
    except EvidenceError as error:
        return {"request_latency": absent(error), "rfm_overlap": absent(error)}
    modeled = "not_modeled" not in timing
    core_ps = timing["tRFC"]["inputs"]["tCK_ps"] * log["memory_clock_ratio"] / log["frontend_clock_ratio"] if modeled else None
    ns = (lambda cycles: cycles * core_ps / 1000) if modeled else (lambda cycles: None)
    if modeled:
        issues = sorted(item["cycle"] for item in evidence.events(run, run.parent.name) if item["command"] == "RFMab")
        overlaps = overlap_counter(issues, timing["tRFM"]["cycles"], log["frontend_clock_ratio"], log["memory_clock_ratio"])
    latency, overlap, scopes = {}, {}, {}
    for name, core in log["cores"].items():
        rows = core["records"]
        scope = {"core_id": core["core_id"], "logged_until_core_cycle": core["logged_until_core_cycle"], "reached_expected_insts": core["reached_expected_insts"]}
        if not rows:
            latency[name] = overlap[name] = result("not_observed", {"count": 0} | scope, {})
            continue
        values = sorted(row[1] for row in rows)
        n, mean = len(values), sum(values) / len(values)
        p99 = quantile(values, 0.99)
        scopes[name] = {"mapping": core["stimulus_mapping"], "completed": n, "completed_set_sha256": hashlib.sha256(",".join(map(str, sorted(row[2] for row in rows))).encode()).hexdigest()}
        latency[name] = result("observed", scope | {"count": n, "mean": mean, "p99": p99, "max": values[-1], "unit": "core cycles", "core_tck_ps": core_ps, "mean_ns": ns(mean), "p99_ns": ns(p99), "max_ns": ns(values[-1]), "repeated_lines": n - len(set(rows))}, {})
        if not modeled:
            overlap[name] = result("not_modeled", None, {}, timing["not_modeled"])
            continue
        hit = [row[1] for row in rows if overlaps(row[0], row[1])]
        other = sum(values) - sum(hit)
        mean_hit, mean_other = (sum(hit) / len(hit) if hit else None), (other / (n - len(hit)) if n > len(hit) else None)
        overlap[name] = result("observed", ratio(len(hit), n) | {"relation": "associated", "label": "overlaps an RFMab", "mean_overlapping": mean_hit, "mean_other": mean_other, "mean_overlapping_ns": ns(mean_hit) if hit else None, "mean_other_ns": ns(mean_other) if mean_other is not None else None, "unit": "core cycles", "rule": REQUEST_MEASURES["rfm_overlap"]["definition"]}, {})
    return {"request_latency": result("observed", latency, {}), "rfm_overlap": result("observed", overlap, {}), "request_scope": scopes, "capability": log["capability"]}


def scoped_workload(a, b, scope_a, scope_b, core):
    """workload_equivalence over one core's requests: its stimuli, its completed set, and every co-runner's stimulus hash."""
    wa, wb = a["identity"]["workloads"], b["identity"]["workloads"]
    if wa is None or wb is None:
        return field("unknown", "inconclusive", [], "workload hashes not recorded")
    own = [[item for item in w if item[0] == core] for w in (wa, wb)]
    others = [sorted(item for item in w if item[0] != core) for w in (wa, wb)]
    exact = scope_a["mapping"]["mapping"] == scope_b["mapping"]["mapping"] == "one_to_one"
    same_set = scope_a["completed_set_sha256"] == scope_b["completed_set_sha256"]
    record = [{"scope": f"requests of {core}", "scope_stimuli_identical": bool(own[0]) and own[0] == own[1], "co_runner_stimuli_identical": others[0] == others[1], "completed_a": scope_a["completed"], "completed_b": scope_b["completed"], "completed_set_identical": same_set, "stimulus_mapping_a": scope_a["mapping"], "stimulus_mapping_b": scope_b["mapping"],
               "co_runner_completed_work": {"a": a["completed_work"], "b": b["completed_work"], "role": "outcome of the intervention, not a precondition"}}]
    if not record[0]["scope_stimuli_identical"] or not record[0]["co_runner_stimuli_identical"]:
        return field("checked", "violated", record, "stimulus hashes differ")
    if not exact:
        return field("checked", "inconclusive", record, "the stimulus mapping is not verified one_to_one, so the completed set cannot be compared by stimulus")
    return field("checked", "satisfied" if same_set else "violated", record, "scoped: same stimuli completed; co-runner progress is an outcome" if same_set else "a different set of stimuli completed")


def run_level(run, warmup):
    """Episode and request-level results of one run for --episodes."""
    import episodes
    record = episodes.run_episodes(run, warmup)
    out = {"timing": record["timing"], "window_basis": record.get("window_basis"), "episode_counts": record["episodes"], "interruption": record["interruption"]}
    try:
        recovery = episodes.run_abo_recovery(run, warmup)
        found = recovery["episode_records"]
        counts = out["episode_counts"]["value"]
        if counts:  # run_episodes does not build abo_recovery; take the count from the mechanism events
            counts["counts"]["abo_recovery"] = len(found)
            counts["right_censored"] += sum(1 for item in found if item["censoring"] != "none")
            out["episode_counts"]["excluded"]["right_censored"] = counts["right_censored"]
        out |= {"alert_latency": recovery["alert_latency"], "recovery_latency": recovery["recovery_latency"], "provisional": recovery.get("provisional", []), "recovery_limitations": recovery.get("limitations", [])}
    except EvidenceError as error:
        if out["episode_counts"]["value"]:
            out["episode_counts"]["value"]["counts"]["abo_recovery"] = "not_modeled"
        out |= {"alert_latency": absent(error), "recovery_latency": absent(error)}
    return out | request_level(run, record["timing"])


def compare(run_a, run_b, intervention=None, warmup=None, context=3, limitations=(), with_episodes=False):
    """Return a deterministic comparison record, or raise EvidenceError when the evidence refuses it."""
    evidence.CACHE["reads"] = []
    a, b = load(run_a), load(run_b)
    fields, all_limitations = contract(a, b, intervention, warmup, limitations)
    commands, alignable = streams(a, b, context)
    if not alignable:
        all_limitations.append("Exact command alignment is not possible for this pair; only count-level results are reported, and they stay exploratory.")
    observed = {"a": observed_kinds(a), "b": observed_kinds(b)}
    measures = validity(fields, (a["evidence_status"], b["evidence_status"]), observed=observed)
    if not alignable:
        measures["command_alignment"].update(claim_level="exploratory", reasons=measures["command_alignment"]["reasons"] + ["streams are not alignable"])
    missing = []
    for side, item in (("a", a), ("b", b)):
        if item["completed_work"] is None:
            missing.append(f"{side}: no completed-work statistic verified for {item['artifact']}")
        if item["accepted_requests"] is None:
            missing.append(f"{side}: accepted-request statistics not verified for {item['artifact']}")
    missing.append("observation window: no warm-up recorded" if warmup is None else None)
    levels, scoped = {}, {}
    if with_episodes:
        statuses = (a["evidence_status"], b["evidence_status"])
        measures |= validity(fields, statuses, EPISODE_MEASURES, observed)
        levels = {"a": run_level(run_a, warmup), "b": run_level(run_b, warmup)}
        for name in EPISODE_MEASURES:
            gate_on_status(measures[name], [(side, levels[side][name]) for side in ("a", "b")])
        for core in sorted(set(levels["a"].get("request_scope", {})) & set(levels["b"].get("request_scope", {}))):
            scoped[core] = scoped_workload(a, b, levels["a"]["request_scope"][core], levels["b"]["request_scope"][core], core)
            for name, spec in REQUEST_MEASURES.items():
                measure = validity(dict(fields, workload_equivalence=scoped[core]), statuses, {name: spec}, observed)[name] | {"scope": f"requests of {core}"}
                measures[f"{name}[{core}]"] = gate_on_status(measure, [(side, levels[side][name]["value"][core]) for side in ("a", "b")])
    runs = {side: {"run_id": item["run"].name, "artifact": item["artifact"], "evidence_status": item["evidence_status"], "evidence_issues": item["evidence_issues"], "schema_version": item["metadata"].get("schema_version", 1), "identity": item["identity"], "configuration_file": (item["metadata"].get("configuration") or {}).get("file"), "timeout_seconds": item["metadata"].get("timeout_seconds")} for side, item in (("a", a), ("b", b))}
    return {
        "schema_version": SCHEMA_VERSION,
        "contract_version": CONTRACT_VERSION,
        "comparison_class": "same tree" if a["artifact"] == b["artifact"] else "cross-tree",
        "comparison_level": "command" if alignable else "count",
        "runs": runs,
        "configuration_differences": fields["controlled_variables"]["evidence"][0] if fields["controlled_variables"]["evidence"] else {},
        "contract": fields,
        "commands": commands,
        "measures": measures,
        "missing_observations": [item for item in missing if item],
        "known_limitations": all_limitations,
    } | ({"episodes": levels, "scoped_workload_equivalence": scoped} if with_episodes else {}) | {"cache": evidence.cache_report()}


def describe(item, render):
    return render(item["value"]) if item["status"] == "observed" else item["status"] + (f" ({item['reason']})" if item.get("reason") else "")


def episode_lines(side, level):
    lines = [f"Episodes {side}: " + describe(level["episode_counts"], lambda v: ", ".join(f"{k} {n}" for k, n in v["counts"].items()) + f"; right-censored {v['right_censored']}")]
    lines.append(f"Interruption {side}: " + describe(level["interruption"], lambda v: ", ".join(f"channel/rank {r} {x['value']:.5f}" for r, x in sorted(v.items()))))
    for name in ("alert_latency", "recovery_latency"):
        item = level[name]
        if "status" in item:
            lines.append(f"{name} {side}: {describe(item, None)}")
            continue
        lines.append(f"{name} {side}: " + "; ".join(f"{end} " + describe(item[end], lambda v: f"n {v['count']}, median {shown(v['median'])}, max {shown(v['max'])} controller cycles") + f", excluded {item[end]['excluded']}" for end in item))
    observed = level["request_latency"]["status"] == "observed"
    for name, item in (level["request_latency"]["value"].items() if observed else ()):
        overlap = level["rfm_overlap"]["value"][name]
        text = describe(item, lambda v: f"n {v['count']}, mean {v['mean_ns']:.1f} ns, p99 {v['p99_ns']:.1f} ns, max {v['max_ns']:.1f} ns, logged until core cycle {v['logged_until_core_cycle']}")
        text += "; overlaps an RFMab: " + describe(overlap, lambda v: f"{v['numerator']}/{v['denominator']} ({100 * v['value']:.2f} %), mean {shown(v['mean_overlapping_ns'], '.1f')} ns overlapping vs {shown(v['mean_other_ns'], '.1f')} ns other")
        lines.append(f"Request latency {side} {name}: {text}")
    if not observed:
        lines.append(f"Request latency {side}: {describe(level['request_latency'], None)}")
    else:
        for name, scope in level["request_scope"].items():
            mapping = scope["mapping"]
            lines.append(f"Stimulus mapping {side} {name}: {mapping['mapping']} ({mapping['basis']}; {', '.join(f'{k} {v}' for k, v in mapping['evidence'].items())}); completion observation {level['capability']['observation']}")
    if level.get("provisional"):
        lines.append(f"Provisional rules {side}: " + ", ".join(level["provisional"]))
    return lines


def cache_line(report):
    if not report["enabled"]:
        return "Event cache: not used (--no-cache); every trace parsed from native evidence"
    statuses = Counter(item["status"] for item in report["entries"])
    return "Event cache: " + (", ".join(f"{n} {status}" for status, n in sorted(statuses.items())) or "no entries read") + "; results meant as evidence use --no-cache"


def to_json(result):
    return json.dumps(result, indent=2, sort_keys=True) + "\n"


def summary(result):
    a, b = result["runs"]["a"], result["runs"]["b"]
    lines = [f"Comparison ({result['comparison_class']}, {result['comparison_level']} level, contract {result['contract_version']})"]
    for side, run in (("A", a), ("B", b)):
        lines.append(f"{side}: {run['artifact']}/{run['run_id']} evidence {run['evidence_status']}, source {run['identity']['source_revision'] or 'unrecorded'}")
    diff = result["configuration_differences"]
    lines.append(f"Unexpected differences: {len(diff.get('unexpected_differences', []))}; covered by intervention: {len(diff.get('covered_by_intervention', []))}")
    for item in diff.get("unexpected_differences", [])[:10]:
        lines.append(f"  {item['path']}: A {item['a']!r}, B {item['b']!r}")
    lines.append(cache_line(result["cache"]))
    lines.append("Contract:")
    for name, value in result["contract"].items():
        lines.append(f"  {name}: basis {value['basis']}, {value['assessment']}" + (f" ({value['note']})" if value["note"] else ""))
    counts = result["commands"]["command_counts"]
    lines.append(f"Commands: A {counts['total_a']}, B {counts['total_b']}; " + ", ".join(f"{c} {counts['a']['value'].get(c, 0)}/{counts['b']['value'].get(c, 0)}" for c in counts["difference_b_minus_a"]))
    alignment = result["commands"]["command_alignment"]
    if alignment["level"] == "count":
        lines.append(f"Alignment: not aligned ({alignment['reason']})")
    elif alignment["outcome"] == "identical":
        lines.append(f"Alignment: identical, {alignment['common_prefix_length']} records")
    elif alignment["outcome"] == "diverged":
        lines.append(f"Alignment: diverged at index {alignment['index']} after a common prefix of {alignment['common_prefix_length']}; cycle difference {alignment['cycle_difference_b_minus_a']}")
        for side in ("a", "b"):
            record = alignment[f"record_{side}"]
            lines.append(f"  {side.upper()}: cycle {record['cycle']} {record['command']} {record['address']} ({record['source']}:{record['source_line']})")
    else:
        lines.append(f"Alignment: {alignment['ended'].upper()} ends at index {alignment['index']} while {alignment['continues'].upper()} continues")
    for side, level in result.get("episodes", {}).items():
        lines.extend(episode_lines(side.upper(), level))
    lines.append("Measures:")
    for name, measure in result["measures"].items():
        lines.append(f"  {name} ({measure['window'].replace('_', ' ')}): {measure['claim_level'] or 'no claim level'}" + (f" ({'; '.join(measure['reasons'])})" if measure["reasons"] else ""))
    lines.append("Missing observations: " + ("; ".join(result["missing_observations"]) or "none"))
    lines.append("Known limitations:")
    lines.extend(f"  {item}" for item in result["known_limitations"])
    return "\n".join(lines) + "\n"
