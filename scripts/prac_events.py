"""Parse PRACLeak's PRAC plugin debug log into mechanism events (docs/contracts/mechanism-module.md).

Pinned to PRACLeak/ramulator2/src/dram_controller/impl/plugin/prac/prac.cpp at c4809a8. The log format is not a
stable interface, so any line containing "[PRAC]" that matches none of the known formats is rejected.
"""

import re

import evidence
from evidence import EvidenceError

REVISION = evidence.PINS["wmb"]
SOURCE = "PRACLeak/ramulator2/src/dram_controller/impl/plugin/prac/prac.cpp@c4809a8"
STATES = ("NORMAL", "PRE_RECOVERY", "RECOVERY", "DELAY")
FORMATS = (
    ("alert", re.compile(r"\[PRAC\] \[(\d+)\] <ABOState::(\w+)> Asserting ALERT_N\.")),
    ("prea_received", re.compile(r"\[PRAC\] \[(\d+)\] <ABOState::(\w+)> Received PREA\.")),
    ("state_transition", re.compile(r"\[PRAC\] \[(\d+)\] <ABOState::(\w+)> -> <ABOState::(\w+)>")),
    ("act", re.compile(r"\[PRAC\] \[(\d+)\] \[ACT\] Row: (-?\d+) Act: (\d+)")),
    ("rfm", re.compile(r"\[PRAC\] \[(\d+)\] \[RFM\] Row: (-?\d+) Act: (\d+)")),
    ("rfm_empty", re.compile(r"\[PRAC\] \[(\d+)\] \[RFM\] No critical row\.")),
)
# Device organization per preset: bank groups and banks per bank group (DDR5-VRR.cpp:18 @c4809a8).
ORGANIZATION = {"DDR5_16Gb_x8": (8, 4)}
DEFAULT_THRESHOLD = 512  # prac.cpp:52, used only when the configuration sets no abo_threshold
ACT_RULE = "the k-th [ACT] line belongs to the k-th ACT record of the command trace; its flat bank and row must match that record"
# One [RFM] line per addressed bank follows from the RFM routing of rule:pracleak.rfm_target_max_counter (prac.cpp:85-99, 266-283).
RFM_RULE = "consecutive [RFM] lines belong to the next RFMab or RFMsb record in order, one line per addressed bank, flat bank IDs as the plugin iterates them"
CAPABILITIES = {
    "counter_update": {"capability": "present", "source": SOURCE + ":257 [ACT] line", "time": "derived", "rule": ACT_RULE},
    "threshold_crossing": {"capability": "present", "source": "counter_update reaching abo_threshold (prac.cpp:260)", "time": "derived", "rule": ACT_RULE},
    "alert": {"capability": "present", "source": SOURCE + ":129 Asserting ALERT_N", "time": "observed", "clock": "plugin m_clk, advanced in the same controller tick as the trace recorder"},
    "backoff_start": {"capability": "present", "provisional": True, "source": "first recovery PREA command in the command trace (prac_dram_controller.cpp:169-175); built per episode in episodes.abo_recovery", "time": "observed issue cycle; attribution derived by order within the episode", "rule": "episodes.BACKOFF_START_RULE"},
    "backoff_end": {"capability": "present", "provisional": True, "source": SOURCE + ":148-154 RECOVERY to DELAY after the last recovery RFM", "time": "observed", "clock": "plugin m_clk", "rule": "episodes.BACKOFF_END_RULE"},
    "mitigation_target": {"capability": "present", "source": SOURCE + ":278 [RFM] Row line", "time": "derived", "rule": RFM_RULE},
    "counter_reset": {"capability": "present", "source": "the same [RFM] Row line; prac.cpp:281 sets that row's counter to 0", "time": "derived", "rule": RFM_RULE},
    "delay_end": {"capability": "present", "source": SOURCE + ":158-168, printed at :172, transition DELAY to NORMAL", "time": "observed", "clock": "plugin m_clk"},
    "state_transition": {"capability": "present", "source": SOURCE + ":172", "time": "observed", "clock": "plugin m_clk"},
    "prea_received": {"capability": "present", "source": SOURCE + ":139", "time": "observed", "clock": "plugin m_clk"},
    "rfm_no_target": {"capability": "present", "source": SOURCE + ":273 [RFM] No critical row", "time": "derived", "rule": RFM_RULE},
}


def parse(lines):
    """Yield one raw record per [PRAC] line; statistics lines without [PRAC] are not mechanism output."""
    for number, line in enumerate(lines, 1):
        line = line.rstrip("\r\n")
        if "[PRAC]" not in line:
            continue
        for kind, pattern in FORMATS:
            match = pattern.fullmatch(line)
            if match:
                break
        else:
            raise EvidenceError(f"line {number}: unrecognized PRAC debug line: {line[:120]}")
        values = match.groups()
        if kind in ("alert", "prea_received", "state_transition"):
            if any(state not in STATES for state in values[1:]):
                raise EvidenceError(f"line {number}: unknown ABO state")
            record = {"kind": kind, "cycle": int(values[0]), "state": values[1]} | ({"to": values[2]} if kind == "state_transition" else {})
        else:
            record = {"kind": kind, "bank": int(values[0])} | ({"row": int(values[1]), "count": int(values[2])} if kind != "rfm_empty" else {})
        yield record | {"line": number}


def link(raw, commands, bankgroups, banks_per_group, threshold):
    """Attach a cycle to every record and return (events, checks); raises when a linking check fails."""
    per_rank = bankgroups * banks_per_group
    evidence.single_channel(commands, "PRAC debug linking (flat bank IDs)")
    acts = [c for c in commands if c["command"] == "ACT"]
    rfms = [c for c in commands if c["command"] in ("RFMab", "RFMsb")]
    act_lines = [r for r in raw if r["kind"] == "act"]
    rfm_lines = [r for r in raw if r["kind"] in ("rfm", "rfm_empty")]
    expected_rfm_lines = sum(per_rank if c["command"] == "RFMab" else bankgroups for c in rfms)
    checks = {"act_lines": len(act_lines), "act_commands": len(acts), "rfm_lines": len(rfm_lines), "rfm_commands": len(rfms), "rfm_lines_expected": expected_rfm_lines, "banks_per_rank": per_rank}
    if len(act_lines) != len(acts):
        raise EvidenceError(f"[ACT] lines ({len(act_lines)}) differ from ACT commands ({len(acts)})")
    if len(rfm_lines) != expected_rfm_lines:
        raise EvidenceError(f"[RFM] lines ({len(rfm_lines)}) differ from the banks addressed by {len(rfms)} RFM commands ({expected_rfm_lines})")
    times = {}
    for line, command in zip(act_lines, acts):
        _, rank, group, bank, row, _ = command["address"][:6]
        if not (0 <= group < bankgroups and 0 <= bank < banks_per_group and rank >= 0):
            raise EvidenceError(f"ACT at {command['source']}:{command['source_line']} addresses bank group {group} bank {bank}, outside the organization ({bankgroups} x {banks_per_group}); its flat bank ID would be ambiguous")
        if line["bank"] != rank * per_rank + group * banks_per_group + bank or line["row"] != row:
            raise EvidenceError(f"line {line['line']}: [ACT] bank {line['bank']} row {line['row']} does not match ACT at {command['source']}:{command['source_line']}")
        times[line["line"]] = command
    position = 0
    for command in rfms:
        rank, bank = command["address"][1], command["address"][3]
        if rank < 0 or (command["command"] == "RFMsb" and not 0 <= bank < banks_per_group):
            raise EvidenceError(f"{command['command']} at {command['source']}:{command['source_line']} addresses rank {rank} bank {bank}, outside the organization; its flat bank IDs would be ambiguous")
        banks = [rank * per_rank + i for i in range(per_rank)] if command["command"] == "RFMab" else [rank * per_rank + i * banks_per_group + bank for i in range(bankgroups)]
        group = rfm_lines[position:position + len(banks)]
        if [line["bank"] for line in group] != banks:
            raise EvidenceError(f"line {group[0]['line']}: [RFM] banks do not match {command['command']} at {command['source']}:{command['source_line']}")
        for line in group:
            times[line["line"]] = command
        position += len(banks)
    prea = {c["cycle"] for c in commands if c["command"] == "PREA"}
    unmatched = [r["line"] for r in raw if r["kind"] == "prea_received" and r["cycle"] not in prea]
    checks["prea_received_matching_trace_cycle"] = sum(1 for r in raw if r["kind"] == "prea_received") - len(unmatched)
    if unmatched:
        raise EvidenceError(f"line {unmatched[0]}: Received PREA has no PREA record at that cycle; plugin and trace clocks disagree")
    events = []
    for record in raw:
        if record["kind"] in ("alert", "prea_received", "state_transition"):
            base = {"cycle": record["cycle"], "time": "observed", "line": record["line"], "state": record["state"]}
            if record["kind"] == "state_transition":
                events.append(base | {"event": "state_transition", "to": record["to"]})
                # recovery_end (up to abo_recovery 0.2) is not emitted; its DELAY to NORMAL boundary is delay_end.
                if (record["state"], record["to"]) == ("RECOVERY", "DELAY"):
                    events.append(base | {"event": "backoff_end"})
                if (record["state"], record["to"]) == ("DELAY", "NORMAL"):
                    events.append(base | {"event": "delay_end"})
            else:
                events.append(base | {"event": record["kind"]})
            continue
        command = times[record["line"]]
        base = {"cycle": command["cycle"], "time": "derived", "line": record["line"], "bank": record["bank"], "command_source": f"{command['source']}:{command['source_line']}"}
        if record["kind"] == "act":
            events.append(base | {"event": "counter_update", "row": record["row"], "count": record["count"]})
            if record["count"] == threshold:
                events.append(base | {"event": "threshold_crossing", "row": record["row"], "count": record["count"]})
        elif record["kind"] == "rfm":
            events.append(base | {"event": "mitigation_target", "row": record["row"], "count": record["count"]})
            events.append(base | {"event": "counter_reset", "row": record["row"], "count": 0})
        else:
            events.append(base | {"event": "rfm_no_target"})
    events.sort(key=lambda event: event["cycle"])  # stable: log order within a cycle
    return events, checks


INVARIANTS = {
    "mitigation_resets_counter": "PRACLeak form (set on 2026-12-10): the row's next ACT after its mitigation_target reports count 1, verifying a reset before that ACT, not in the same cycle; rows with no later ACT stay unverified (prac.cpp:257-260, 281).",
    "alert_has_critical_row": "At every alert, at least one row's counter is at or above the alert threshold, using counters reconstructed from [ACT] counts and resets.",
    "no_recovery_rfm_before_start": "No RFMab issued for ABO recovery precedes the recovery start (the PRE_RECOVERY to RECOVERY transition).",
}


def outcome(name, checked, violations, unverified=0):
    """Conformance result of one invariant on one recorded run; violations are reported, never corrected."""
    status = "violated" if violations else "inconclusive" if checked == unverified else "holds_on_observed_run"
    return {"invariant": INVARIANTS[name], "status": status, "checked": checked, "unverified": unverified, "violation_count": len(violations), "violations": violations[:20]}


def invariants(events, commands, threshold):
    """The three PRAC-family invariants of docs/contracts/mechanism-module.md on recorded PRACLeak events."""
    counters, pending, late = {}, {}, []
    alerts = reset_checked = resets = 0
    reset_violations = []
    for event in events:
        key = (event.get("bank"), event.get("row"))
        if event["event"] == "counter_update":
            if key in pending:
                reset_checked += 1
                if event["count"] != 1:
                    reset_violations.append({"line": event["line"], "cycle": event["cycle"], "bank": key[0], "row": key[1], "count_after_reset": event["count"], "reset_line": pending[key]})
                del pending[key]
            counters[key] = event["count"]
        elif event["event"] == "counter_reset":
            counters[key] = 0
            pending[key] = event["line"]
            resets += 1
        elif event["event"] == "alert":
            critical = max(counters.values(), default=0)
            alerts += 1
            if critical < threshold:
                late.append({"line": event["line"], "cycle": event["cycle"], "highest_counter": critical, "threshold": threshold})
    rfm = sorted(c["cycle"] for c in commands if c["command"] == "RFMab")
    early, recoveries, alert = [], 0, None
    for event in events:
        if event["event"] == "alert":
            alert = event["cycle"]
        elif event["event"] == "state_transition" and event["state"] == "PRE_RECOVERY" and event["to"] == "RECOVERY" and alert is not None:
            recoveries += 1
            early.extend({"alert": alert, "recovery_start": event["cycle"], "rfmab_cycle": cycle} for cycle in rfm if alert <= cycle < event["cycle"])
            alert = None
    return {
        "mitigation_resets_counter": outcome("mitigation_resets_counter", resets, reset_violations, resets - reset_checked),
        "alert_has_critical_row": outcome("alert_has_critical_row", alerts, late),
        "no_recovery_rfm_before_start": outcome("no_recovery_rfm_before_start", recoveries, early),
    }


def run_events(run):
    """Mechanism events of a recorded PRACLeak run with the PRAC plugin's debug output enabled."""
    from compare import flatten_yaml
    if run.parent.name != "wmb":
        raise EvidenceError("PRAC debug events are parsed only for the PRACLeak (wmb) tree")
    check = evidence.verify(run)
    if check["status"] != "VALID":
        raise EvidenceError(f"run evidence is {check['status']}")
    config = flatten_yaml(evidence.safe_file(run, check["metadata"]["configuration"]["file"]).read_text())
    plugins = {key.rsplit("/", 2)[0] for key, value in config.items() if key.endswith("/ControllerPlugin/impl") and value == "PRAC"}
    if len(plugins) != 1 or config.get(next(iter(plugins)) + "/ControllerPlugin/debug") != "true":
        raise EvidenceError("the configuration has no PRAC plugin with debug: true; the mechanism events are absent")
    prefix = next(iter(plugins)) + "/ControllerPlugin/"
    threshold = int(config.get(prefix + "abo_threshold", DEFAULT_THRESHOLD))
    organization = ORGANIZATION.get(config.get("MemorySystem/DRAM/org/preset"))
    if organization is None:
        raise EvidenceError("device organization preset is not in the verified table")
    with evidence.safe_file(run, "stdout.txt").open() as source:
        raw = list(parse(source))
    commands = list(evidence.text_events(run, "wmb"))
    events, checks = link(raw, commands, *organization, threshold)
    return {"revision": REVISION, "abo_threshold": threshold, "capabilities": CAPABILITIES, "checks": checks, "events": events, "invariants": invariants(events, commands, threshold)}
