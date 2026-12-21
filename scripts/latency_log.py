"""Strict parser for the PRACLeak BHO3 per-request latency log (`Frontend/latency_path`)."""
import re
from pathlib import PurePosixPath

import evidence
from evidence import EvidenceError

REVISION = "c4809a8"
LINE = re.compile(r"(\d+) (\d+) (\d+)")
# Sources are under external/wmb/PRACLeak/ramulator2/src/ at REVISION.
CAPABILITY = {
    "event": "request_completion",
    "level": "request",
    "frontend": "BHO3, closed loop",
    "observation": "partial",
    "line": "core clock at completion, latency in core cycles, load address (bhcore.cpp:237)",
    "start": "core cycle at which the LLC accepted the load (bhcore.cpp:189-191)",
    "end": "core cycle of the core's receive callback; no return latency is modeled (bhO3.cpp:116-126, bhcore.cpp:223-225)",
    "clock": "BHO3 core clock; the main loop ticks the frontend memory_clock_ratio times per frontend_clock_ratio memory ticks (main.cpp:95-111)",
    "time": "observed in core cycles; the memory-cycle mapping is derived (latency_log.memory_cycle)",
    "llc_hits": "produce a line after llc_latency (bhllc.cpp:46-54, 83)",
    "mshr_merges": "every merged load produces its own line, timed from the oldest window entry with that address (bhllc.cpp:104-110, bhO3.cpp:120-125, bhcore.cpp:92-110)",
    "gaps": [
        "Blocking cores (Frontend/traces) are not logged (bhO3.cpp:66-67, bhcore.cpp:236).",
        "The last no-wait core only flushes and never logs (bhO3.cpp:68, bhcore.cpp:180-183).",
        "A core stops logging once it retires num_expected_insts, so its log covers only that prefix of the run (bhcore.cpp:143-148, 227).",
        "Writes produce no line.",
        "Lines carry no core id; a line is attributed to the core whose trace contains its address (derived).",
    ],
    "stimulus_identity": {"key": "line order of the core's trace", "label": "approximate", "reason": "the BHO3 op_seq definition is not decided yet (identity.md); MSHR merging makes the mapping many_to_one", "per_run": "stimulus_mapping verifies one_to_one for a core when its evidence holds"},
}


def parse(lines):
    """(arrive, latency, address) per line; any other line shape is rejected."""
    out = []
    for number, line in enumerate(lines, 1):
        match = LINE.fullmatch(line.rstrip("\n"))
        if not match:
            raise EvidenceError(f"latency log line {number} is not 'clk latency addr': {line[:80]!r}")
        out.append(tuple(map(int, match.groups())))
    return out


def memory_cycle(core_cycle, frontend_ratio, memory_ratio):
    """Memory-system cycle current at a core cycle, from the tick order of main.cpp:100-111 (derived)."""
    return memory_ratio * (core_cycle - 1) // frontend_ratio + 1


E1_PREFIX_RULE = ("E1-specific identity check, not a BHO3 request identity model. The core retired exactly n loads by trace arithmetic: each trace line is bubble_count "
                  "instructions and one load (bhcore.cpp:38-46, 154-163, 185-187), and insts_recorded_core_N counts the instructions retired until the core reached "
                  "num_expected_insts (bhcore.cpp:141-146). A load retires only after its completion, and every completion is logged while the core is below that count "
                  "(bhcore.cpp:223-237), so each of the n retired loads produced one line; a logged count equal to n leaves no line for a load that completed "
                  "without retiring. The n logged addresses are unique and equal the addresses of the first n trace lines, which are unique. Lines with a store "
                  "are outside this rule. The general BHO3 op_seq definition stays open.")
MAPPING_RULE = E1_PREFIX_RULE


def retired_loads(lines, retired_insts):
    """Loads among the first retired_insts instructions of (bubble_count, address, has_store) lines; None when a line holds a store or the trace would wrap."""
    total = loads = 0
    for bubbles, _, has_store in lines:
        if has_store:
            return None
        total += bubbles + 1
        if total > retired_insts:
            return loads
        loads += 1
    return loads if total == retired_insts else None


def stimulus_mapping(logged, lines, retired_insts):
    """one_to_one for this run only under E1_PREFIX_RULE; anything else is undeclared."""
    retired = None if retired_insts is None else retired_loads(lines, retired_insts)
    prefix = [address for _, address, _ in lines[:retired or 0]]
    unique = len(set(logged)) == len(logged)
    exact = retired is not None and len(logged) == retired and unique and len(set(prefix)) == len(prefix) and set(logged) == set(prefix)
    evidence_items = {"logged": len(logged), "retired_instructions": retired_insts, "retired_loads": retired, "retired_loads_source": "trace arithmetic from insts_recorded_core_N", "unique_addresses": unique, "equal_to_first_n_trace_lines": bool(prefix) and set(logged) == set(prefix), "prefix_unique": len(set(prefix)) == len(prefix)}
    return {"mapping": "one_to_one" if exact else "undeclared", "label": "exact" if exact else "approximate", "basis": "verified on this run" if exact else "not verified", "evidence": evidence_items, "rule": E1_PREFIX_RULE}


def core_names(no_wait):
    """Logged cores in configured order (the last no-wait core only flushes); two traces with one file name cannot be told apart in the run directory."""
    names = [PurePosixPath(path).name for path in no_wait[:-1]]
    if len(set(names)) != len(names) or PurePosixPath(no_wait[-1]).name in names:
        raise EvidenceError("two configured no-wait traces share a file name; core attribution is ambiguous")
    return names


def run_log(run):
    """Per-core request records of a recorded PRACLeak run with latency_path set."""
    from compare import flatten_yaml
    if run.parent.name != "wmb":
        raise EvidenceError("the BHO3 latency log is parsed only for the PRACLeak (wmb) tree")
    check = evidence.verify(run)
    if check["status"] != "VALID":
        raise EvidenceError(f"run evidence is {check['status']}")
    config = flatten_yaml(evidence.safe_file(run, check["metadata"]["configuration"]["file"]).read_text())
    if config.get("Frontend/impl") != "BHO3" or not config.get("Frontend/latency_path"):
        raise EvidenceError("the configuration has no BHO3 frontend with latency_path; request completions are absent")
    no_wait = [value for key, value in sorted(config.items()) if key.startswith("Frontend/no_wait_traces/")]
    blocking = sum(1 for key in config if key.startswith("Frontend/traces/"))
    owner, lines = {}, {}
    names = core_names(no_wait)
    for name in names:
        with evidence.safe_file(run, name).open() as trace:
            lines[name] = [(int(fields[0]), int(fields[1]), len(fields) == 3) for fields in (line.split() for line in trace)]
            for _, address, _ in lines[name]:
                if owner.setdefault(address, name) != name:
                    raise EvidenceError(f"address {address} is in two logged traces; attribution is ambiguous")
    with evidence.safe_file(run, config["Frontend/latency_path"]).open() as source:
        records = parse(source)
    cores = {name: {"core_id": blocking + index, "configured_trace": no_wait[index], "records": []} for index, name in enumerate(names)}
    for record in records:
        if record[2] not in owner:
            raise EvidenceError(f"latency log address {record[2]} is in no logged core's trace")
        cores[owner[record[2]]]["records"].append(record)
    stdout = evidence.safe_file(run, "stdout.txt").read_text()
    for name, core in cores.items():
        reached = re.search(rf"^\s*insts_recorded_core_{core['core_id']}: (\d+)$", stdout, re.M)
        core["stimulus_mapping"] = stimulus_mapping([record[2] for record in core["records"]], lines[name], int(reached.group(1)) if reached else None)
        cycles = re.search(rf"^\s*cycles_recorded_core_{core['core_id']}: (\d+)$", stdout, re.M)
        core["logged_until_core_cycle"] = int(cycles.group(1)) if cycles else None
        core["reached_expected_insts"] = bool(reached) and int(reached.group(1)) >= int(config["Frontend/num_expected_insts"])
    return {"revision": REVISION, "capability": CAPABILITY, "frontend_clock_ratio": int(config["Frontend/clock_ratio"]), "memory_clock_ratio": int(config["MemorySystem/clock_ratio"]), "cores": cores}
