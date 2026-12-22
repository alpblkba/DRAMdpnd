"""Phase 1 episodes and the interruption measure (docs/contracts/episodes.md, docs/contracts/measures.md).

Timing values are derived from the copied configuration and the pinned PRACLeak DDR5-VRR device model, with
evidence_class config_derived. A value that cannot be derived without guessing makes the result not_modeled.
"""

import bisect
import re

import evidence
from evidence import EvidenceError
import measures
from measures import QUANTILE_RULE, ratio, result, spec_hash

MODEL = "PRACLeak/ramulator2/src/dram/impl/DDR5-VRR.cpp@c4809a8"
# Pinned table entries this module can derive from (DDR5-VRR.cpp:18, :30, :471, :509 @c4809a8).
DENSITY_ID = {"DDR5_16Gb_x8": 1}
TCK_PS = {"DDR5_3200AN": 625}
TRFC1_NS = (195, 295, 410)
TRRFAB_NS = 70
NRP_BASE = {"DDR5_3200AN": 24}  # DDR5-VRR.cpp:30 preset column nRP
TRP_PRAC_NS = 36  # DDR5-VRR.cpp:524
TREFI_NS = 3900  # DDR5-VRR.cpp:482 tREFI_BASE
EPISODES = {
    "refresh": {"version": "0.1", "start": "REFab issue", "end": "issue plus nRFC1", "scope": "rank"},
    "periodic_rfm": {"version": "0.1", "start": "RFMab issue under TB-RFM", "end": "issue plus nRFM1", "scope": "rank", "attribution": "every RFMab is periodic when TimingBasedRFM is configured and prac_num_recovery is 0"},
}
INTERRUPTION = {"version": "0.1", "role": "output", "population": "per rank, cycles inside REFab or RFMab intervals", "denominator": "the rank's window length in controller cycles", "incomplete": "intervals cut by a window boundary are clipped", "backoff": "not included; no back-off source for this tree"}


REVISION = "c4809a8"
# Provenance classes (docs/contracts/episodes.md): config_derived; pinned_source (path:line at REVISION, relative to PRACLeak/ramulator2/);
# run_output, a value the recorded run printed, which is the only cross-check; normative_specification, None until a standard clause is checked.
# Two derivations from the same configuration (this code and a hand recomputation) are not a cross-check.
SOURCE_LINES = {"tRP": ["src/dram/impl/DDR5-VRR.cpp:30"], "tREFI": ["src/dram/impl/DDR5-VRR.cpp:482", "src/dram/impl/DDR5-VRR.cpp:497", "src/dram_controller/impl/refresh/all_bank_refresh.cpp:34-43", "src/base/utils.cpp:43"],
                "tRFC": ["src/dram/impl/DDR5-VRR.cpp:471", "src/dram/impl/DDR5-VRR.cpp:494", "src/base/utils.cpp:43"], "tRFM": ["src/dram/impl/DDR5-VRR.cpp:499"]}
PRAC_LINES = {"tRP": ["src/dram/impl/DDR5-VRR.cpp:524", "src/base/utils.cpp:43"], "tRFM": ["src/dram/impl/DDR5-VRR.cpp:530", "src/base/utils.cpp:43"]}
PRINTED = {"tRFM": (r"^\[Ramulator::DDR5-VRR\] nRFM1: (\d+)$", "src/dram/impl/DDR5-VRR.cpp:535"),
           "tRFC": (r"^nREFI: \d+, nRFC1: (\d+)$", "src/dram_controller/impl/plugin/timing_based_rfm.cpp:132"),
           "tREFI": (r"^nREFI: (\d+), nRFC1: \d+$", "src/dram_controller/impl/plugin/timing_based_rfm.cpp:132"),
           "tRP": (r"(?!)", None)}


def jedec_rounding_ddr5(t_ns, tck_ps):
    # utils.cpp:43 @c4809a8: correction factor 997, then round up.
    return ((int(t_ns * 1000) * 997) // tck_ps + 1000) // 1000


def timing(config, stdout=""):
    """Return {"tRFC": ..., "tRFM": ...} in controller cycles, or {"not_modeled": reason}."""
    dram = {key[len("MemorySystem/DRAM/"):]: value for key, value in config.items() if key.startswith("MemorySystem/DRAM/")}
    if dram.get("impl") != "DDR5-VRR":
        return {"not_modeled": f"device model {dram.get('impl')} has no verified timing derivation"}
    org, preset = dram.get("org/preset"), dram.get("timing/preset")
    if org not in DENSITY_ID or preset not in TCK_PS:
        return {"not_modeled": f"organization {org} or timing preset {preset} is not in the verified table"}
    overrides = sorted(key for key in dram if key.startswith("timing/") and key != "timing/preset")
    if overrides or "org/density" in dram:
        return {"not_modeled": "the configuration overrides timing or density: " + ", ".join(overrides or ["org/density"])}
    tck = TCK_PS[preset]
    nrfc = jedec_rounding_ddr5(TRFC1_NS[DENSITY_ID[org]], tck)
    prac = dram.get("PRAC") == "true"
    brc = int(dram.get("RFM/BRC", 2))
    nrfm = max((2 * brc + 1) * jedec_rounding_ddr5(TRRFAB_NS, tck), nrfc) if prac else nrfc
    nrp = max(jedec_rounding_ddr5(TRP_PRAC_NS, tck), NRP_BASE[preset]) if prac else NRP_BASE[preset]
    values = {
        "tRP": {"cycles": nrp, "evidence_class": "config_derived", "inputs": {"PRAC": prac, "tCK_ps": tck}, "source": f"{MODEL}:30 preset nRP" + (", :524 PRAC max(round(36 ns), nRP)" if prac else "")},
        "tREFI": {"cycles": jedec_rounding_ddr5(TREFI_NS, tck), "evidence_class": "config_derived", "inputs": {"tREFI_ns": TREFI_NS, "tCK_ps": tck}, "source": f"{MODEL}:482 tREFI_BASE, :497 nREFI; refresh enqueue every nREFI (all_bank_refresh.cpp:34-43)"},
        "tRFC": {"cycles": nrfc, "evidence_class": "config_derived", "inputs": {"tRFC1_ns": TRFC1_NS[DENSITY_ID[org]], "tCK_ps": tck}, "source": f"{MODEL}:471 tRFC_TABLE, :494 nRFC1, utils.cpp:43 rounding"},
        "tRFM": {"cycles": nrfm, "evidence_class": "config_derived", "inputs": {"PRAC": prac, "BRC": brc, "tRRFab_ns": TRRFAB_NS, "tCK_ps": tck}, "source": f"{MODEL}:499 nRFM1 = nRFC1" + (", :530 PRAC max((2*BRC+1)*tRRFab, nRFM1)" if prac else "")},
    }
    # Cross-check against values the simulator printed for this run, before any user override.
    for name, (pattern, site) in PRINTED.items():
        printed = {int(value) for value in re.findall(pattern, stdout, re.MULTILINE)}
        if printed and printed != {values[name]["cycles"]}:
            raise EvidenceError(f"derived {name} {values[name]['cycles']} differs from the value printed by the run {sorted(printed)}")
        values[name]["printed_by_run"] = printed.pop() if printed else None
    for name, value in values.items():
        value["cross_checked"] = value["printed_by_run"] is not None
        value["provenance"] = {"config_derived": value["inputs"], "pinned_source": {"revision": REVISION, "lines": SOURCE_LINES[name] + (PRAC_LINES.get(name, []) if prac else [])},
                               "run_output": {"printed": value["printed_by_run"], "printed_at": PRINTED[name][1]} if value["cross_checked"] else None, "normative_specification": None}
    return values


def episodes(commands, timing_values, end_cycle, periodic):
    """Episodes of one run. `periodic` says whether RFMab issues count as periodic_rfm (see EPISODES)."""
    out = []
    for name, command, length in (("refresh", "REFab", "tRFC"), ("periodic_rfm", "RFMab", "tRFM")):
        if name == "periodic_rfm" and not periodic:
            continue
        for record in commands:
            if record["command"] == command:
                end = record["cycle"] + timing_values[length]["cycles"]
                out.append({"type": name, "version": EPISODES[name]["version"], "scope": {"channel": record["address"][0], "rank": record["address"][1]}, "start": record["cycle"], "end": end, "end_basis": f"issue plus {length} ({timing_values[length]['evidence_class']})", "censoring": "right" if end > end_cycle else "none", "start_source": f"{record['source']}:{record['source_line']}"})
    return out


def interruption(commands, timing_values, window_start, window_end):
    """Per-rank share of the window spent in REFab or RFMab intervals, clipped to the window."""
    if any(record["command"] in ("REFsb", "RFMsb", "RFMpb") for record in commands):
        return result("not_modeled", None, {}, "same-bank refresh or RFM intervals are not modeled")
    length = window_end - window_start
    intervals, clipped, outside = {}, 0, 0
    for record in commands:
        span = {"REFab": "tRFC", "RFMab": "tRFM"}.get(record["command"])
        if not span:
            continue
        start, end = record["cycle"], record["cycle"] + timing_values[span]["cycles"]
        if end <= window_start or start >= window_end:
            outside += 1
            continue
        clipped += start < window_start or end > window_end
        intervals.setdefault(f"{record['address'][0]}/{record['address'][1]}", []).append((max(start, window_start), min(end, window_end)))
    excluded = {"intervals_outside_window": outside}
    if not intervals:
        return result("not_observed", {}, excluded) | {"clipped_intervals": 0, "window": [window_start, window_end]}
    value = {}
    for rank, spans in sorted(intervals.items()):
        covered, current = 0, None
        for start, end in sorted(spans):  # union, so overlapping REF and RFM count once
            if current and start <= current[1]:
                current[1] = max(current[1], end)
            else:
                covered += current[1] - current[0] if current else 0
                current = [start, end]
        covered += current[1] - current[0]
        value[rank] = ratio(covered, length) | {"intervals": len(spans)}
    return result("observed", value, excluded) | {"clipped_intervals": clipped, "window": [window_start, window_end], "unit": "controller cycles"}


def run_episodes(run, warmup=None):
    """Episodes and interruption for one recorded PRACLeak run."""
    from compare import flatten_yaml
    check = evidence.verify(run)
    if check["status"] in ("INVALID", "INCOMPLETE", "UNSUPPORTED") or check["metadata"] is None:
        raise EvidenceError(f"run evidence is {check['status']}")
    config = flatten_yaml(evidence.safe_file(run, check["metadata"]["configuration"]["file"]).read_text())
    stats, _ = evidence.native_statistics(run, run.parent.name)
    end = next((item["value"] for item in stats if item["scope"] == "MemorySystem" and item["key"] == "memory_system_cycles"), None)
    stdout = evidence.safe_file(run, "stdout.txt").read_text()
    values = timing(config, stdout) if run.parent.name == "wmb" else {"not_modeled": "timing derivation is verified only for the PRACLeak tree"}
    specs = {name: spec | {"hash": spec_hash(spec)} for name, spec in EPISODES.items()} | {"interruption": INTERRUPTION | {"hash": spec_hash(INTERRUPTION)}}
    base = {"run_id": run.name, "evidence_status": check["status"], "definitions": specs, "timing": values, "end_cycle": end, "end_cycle_source": "MemorySystem/memory_system_cycles (bh_DRAM_system.cpp:42, incremented per memory system tick)"}
    if "not_modeled" in values or end is None:
        reason = values.get("not_modeled", "memory_system_cycles is absent")
        return base | {"episodes": result("not_modeled", None, {}, reason), "interruption": result("not_modeled", None, {}, reason)}
    commands = list(evidence.events(run, run.parent.name))
    recoveries = next((item["value"] for item in stats if item["key"] == "prac_num_recovery"), None)
    tb = any(value == "TimingBasedRFM" for key, value in config.items() if key.endswith("/ControllerPlugin/impl"))
    periodic = tb and recoveries == 0
    found = episodes(commands, values, end, periodic)
    counts = {name: sum(1 for item in found if item["type"] == name) for name in EPISODES}
    censored = sum(1 for item in found if item["censoring"] != "none")
    summary = {"counts": counts, "right_censored": censored, "periodic_rfm": "attributed" if periodic else ("not_applicable: no TimingBasedRFM plugin" if not tb else "not_modeled: RFMab source cannot be attributed while ABO recoveries occurred")}
    start = warmup or 0
    return base | {"episodes": result("observed" if found else "not_observed", summary, {"right_censored": censored}), "episode_records": found, "interruption": interruption(commands, values, start, end), "window_basis": "declared warm-up" if warmup is not None else "no warm-up declared; whole run"}


# Provisional (docs/contracts/episodes.md open question): abo_recovery starts at the alert.
ABO_RECOVERY_START = "alert"
# Provisional PRACLeak back-off mapping (docs/contracts/mechanism-module.md, set on 2026-12-10). The scheduler's earlier `fits` refusals are not observable.
BACKOFF_START_RULE = "first PREA command issued at or after the alert and no later than the back-off end, attributed by order within the episode"
BACKOFF_END_RULE = "state transition RECOVERY to DELAY; normal service resumes there"
# rule:pracleak.recovery_prea_lead: the recovery PREAs are enqueued once the recovery start is within nRP + 5 cycles (prac_dram_controller.cpp:170-176); a PREA before that point is not a recovery PREA.
RECOVERY_SETUP_SLACK = 5
BACKOFF_AMBIGUITY = "the first PREA of the episode precedes the recovery start minus nRP minus 5, so it cannot be a recovery PREA and the back-off start is ambiguous"
# Boundaries of abo_recovery 0.4 and their relation kinds (docs/contracts/episodes.md). Derived completion is computed, never observed.
BOUNDARIES = {"alert": "observed: debug log, plugin clock", "recovery_start": "observed: state transition PRE_RECOVERY to RECOVERY, plugin clock (prac.cpp:142-145)", "backoff_start": "observed: " + BACKOFF_START_RULE + "; the mapping is provisional", "rfm_issue": "observed: command trace",
              "derived_end": "derived: the channel's last recovery RFMab plus nRFM1", "derived_end_rank": "derived: per rank, the rank's last recovery RFMab plus nRFM1",
              "backoff_end": "observed: " + BACKOFF_END_RULE, "delay_end": "observed: state transition DELAY to NORMAL"}
EPISODES["abo_recovery"] = {"version": "0.4", "start": ABO_RECOVERY_START, "boundaries": BOUNDARIES, "scope": "channel", "members": "RFMab issues from the alert to the RECOVERY to DELAY transition",
                            "deprecated": {"recovery_end": "up to 0.2 the DELAY to NORMAL transition, reported as mechanism_end; 0.3 reports it as delay_end. Outputs under 0.2 keep their version and are not reinterpreted."}}
# Each end is one boundary pair; the scope is the channel unless the end names a rank.
ALERT_LATENCY = {"version": "0.4", "role": "output", "population": "abo_recovery episodes whose alert lies in the window", "pairs": {"alert_to_derived_end": "alert to derived_end (channel)", "alert_to_delay_end": "alert to delay_end (channel)"}, "value": "end minus alert in controller cycles", "incomplete": "an episode without the end before the run ends is censored, excluded and counted", "statistics": QUANTILE_RULE, "renamed_from": "alert_to_recovery_end 0.3, whose values were keyed derived_end and delay_end; no alias is kept"}
RECOVERY_LATENCY = {"version": "0.4", "role": "output", "population": "back-off starts in the window", "start": BACKOFF_START_RULE, "ambiguous": BACKOFF_AMBIGUITY + "; such an episode is excluded and counted",
                    "pairs": {"derived_end": "backoff_start to derived_end (channel)", "derived_end_rank<r>": "backoff_start to rank r's derived completion (rank)", "backoff_end": "backoff_start to backoff_end (channel)"},
                    "value": "end minus back-off start in controller cycles", "incomplete": "no end before the run ends: censored, excluded and counted", "statistics": QUANTILE_RULE}
ALERT_ENDS = ("derived_end", "delay_end")


def abo_recovery(events, commands, timing_values, end_cycle):
    """abo_recovery episodes from PRACLeak mechanism events (prac_events) and the command trace."""
    evidence.single_channel(commands, "abo_recovery (channel-scoped mechanism events)")
    by_cycle = {}
    for record in commands:
        if record["command"] in ("RFMab", "PREA", "ACT"):
            by_cycle.setdefault((record["command"], record["cycle"]), []).append(record)
    prea = sorted((record["cycle"], record["address"][1]) for record in commands if record["command"] == "PREA")
    rfm = sorted((record["cycle"], record["address"][1]) for record in commands if record["command"] == "RFMab")
    out, current = [], None
    for event in events:
        if event["event"] == ABO_RECOVERY_START:
            if current:
                raise EvidenceError(f"alert at cycle {event['cycle']} before the previous recovery ended")
            current = {"type": "abo_recovery", "version": EPISODES["abo_recovery"]["version"], "scope": "channel", "start": event["cycle"], "start_basis": "alert (observed, plugin clock)", "recovery_start": None, "backoff_start": None, "backoff_end": None, "last_rfm": None, "derived_end": None, "derived_end_rank": {}, "delay_end": None}
        elif current and event["event"] == "state_transition" and event["state"] == "PRE_RECOVERY" and event["to"] == "RECOVERY":
            current["recovery_start"] = event["cycle"]
        elif current and event["event"] == "state_transition" and event["state"] == "RECOVERY" and event["to"] == "DELAY":
            if ("RFMab", event["cycle"]) not in by_cycle:
                raise EvidenceError(f"recovery left RECOVERY at cycle {event['cycle']} without an RFMab record at that cycle")
            window = (current["start"], event["cycle"])
            current["last_rfm"] = current["backoff_end"] = event["cycle"]
            current["derived_end"] = event["cycle"] + timing_values["tRFM"]["cycles"]
            current["rfm_issues"] = [[cycle, rank] for cycle, rank in rfm if window[0] <= cycle <= window[1]]
            current["members"] = len(current["rfm_issues"])
            current["derived_end_rank"] = {rank: cycle + timing_values["tRFM"]["cycles"] for cycle, rank in current["rfm_issues"]}
            current["prea_issues"] = [[cycle, rank] for cycle, rank in prea if window[0] <= cycle <= window[1]]
            current["backoff_start"] = current["prea_issues"][0][0] if current["prea_issues"] else None
            setup = None if current["recovery_start"] is None else current["recovery_start"] - timing_values["tRP"]["cycles"] - RECOVERY_SETUP_SLACK
            current["backoff_start_ambiguous"] = current["backoff_start"] is not None and setup is not None and current["backoff_start"] < setup
        elif current and event["event"] == "delay_end":
            current["delay_end"] = event["cycle"]
            acts = by_cycle.get(("ACT", event["cycle"]), [])
            current["delay_end_act_rank"] = acts[0]["address"][1] if len(acts) == 1 else None
            out.append(current)
            current = None
    if current:
        out.append(current)
    for episode in out:
        episode["censoring"] = "none" if episode["delay_end"] is not None and episode["derived_end"] is not None and episode["derived_end"] <= end_cycle else "right"
    return out


EPISODES["abo_delay"] = {"version": "0.1", "start": "backoff_end", "end": "delay_end", "scope": "channel", "members": "ACT commands issued after backoff_end up to and including delay_end, to any rank or bank of the channel (rule:pracleak.delay_counting)",
                         "measures": "ACT count and elapsed controller cycles", "incomplete": "an abo_recovery episode without both boundaries gives a right-censored abo_delay episode"}


def abo_delay(records, commands):
    """abo_delay episodes between each abo_recovery episode's backoff_end and delay_end (EPISODES["abo_delay"])."""
    acts = sorted(record["cycle"] for record in commands if record["command"] == "ACT")
    out = []
    for episode in records:
        start, end = episode["backoff_end"], episode["delay_end"]
        if start is None or end is None:
            out.append({"type": "abo_delay", "version": EPISODES["abo_delay"]["version"], "scope": "channel", "start": start, "end": None, "acts": None, "elapsed": None, "censoring": "right"})
            continue
        count = bisect.bisect_right(acts, end) - bisect.bisect_right(acts, start)
        out.append({"type": "abo_delay", "version": EPISODES["abo_delay"]["version"], "scope": "channel", "start": start, "end": end, "acts": count, "elapsed": end - start, "censoring": "none"})
    return out


def end_of(record, end):
    """The cycle of one named end; derived_end_rank<r> is rank r's derived completion."""
    return record["derived_end_rank"].get(int(end[len("derived_end_rank"):])) if end.startswith("derived_end_rank") else record[end]


def latency(records, start_key, window_start, window_end, tck_ps, ends=ALERT_ENDS):
    """Distributions from `start_key` to each end, with exclusion counts."""
    without_start = sum(1 for r in records if r[start_key] is None)
    ambiguous = sum(1 for r in records if r[start_key] is not None and start_key == "backoff_start" and r.get("backoff_start_ambiguous"))
    started = [r for r in records if r[start_key] is not None and not (start_key == "backoff_start" and r.get("backoff_start_ambiguous"))]
    inside = [r for r in started if window_start <= r[start_key] < window_end]
    out = {}
    for end in ends:
        values = sorted(end_of(r, end) - r[start_key] for r in inside if end_of(r, end) is not None and end_of(r, end) <= window_end)
        excluded = {"ambiguous_start": ambiguous, "censored": len(inside) - len(values), "started_before_window": len(started) - len(inside), "without_start": without_start}
        if not inside and ambiguous:
            out[end] = result("inconclusive", None, excluded, "every episode in the window has an ambiguous back-off start")
            continue
        if not inside:
            out[end] = result("not_observed", {"count": 0}, excluded)
            continue
        if not values:
            out[end] = result("inconclusive", None, excluded, "every episode in the window is censored")
            continue
        out[end] = result("observed", measures.distribution(values) | { "unit": "controller cycles", "tCK_ps": tck_ps}, excluded)
    return out


def alert_latency(records, window_start, window_end, tck_ps):
    """ALERT_LATENCY: alert to the channel's derived completion and to the delay end, keyed alert_to_<end>."""
    return {f"alert_to_{end}": value for end, value in latency(records, "start", window_start, window_end, tck_ps, ALERT_ENDS).items()}


def recovery_latency_ends(records):
    """The recovery latency ends: the channel's derived completion, the back-off end, and each rank's derived completion."""
    return ("derived_end", "backoff_end") + tuple(f"derived_end_rank{rank}" for rank in sorted({rank for r in records for rank in r["derived_end_rank"]}))


def run_abo_recovery(run, warmup=None):
    """abo_recovery episodes, alert_latency and recovery latency for a PRACLeak run with PRAC debug output."""
    import prac_events
    mechanism = prac_events.run_events(run)
    record = run_episodes(run, warmup)
    if "not_modeled" in record["timing"]:
        reason = record["timing"]["not_modeled"]
        return {"run_id": run.name, "abo_recovery": result("not_modeled", None, {}, reason), "alert_latency": result("not_modeled", None, {}, reason), "recovery_latency": result("not_modeled", None, {}, reason)}
    found = abo_recovery(mechanism["events"], list(evidence.text_events(run, "wmb")), record["timing"], record["end_cycle"])
    tck = record["timing"]["tRFC"]["inputs"]["tCK_ps"]
    specs = {name: spec | {"hash": spec_hash(spec)} for name, spec in (("abo_recovery", EPISODES["abo_recovery"]), ("alert_latency", ALERT_LATENCY), ("recovery_latency", RECOVERY_LATENCY))}
    return {"run_id": run.name, "definitions": specs, "start_rule": ABO_RECOVERY_START, "provisional": ["ABO_RECOVERY_START", "BACKOFF_START_RULE", "BACKOFF_END_RULE"], "limitations": ["The scheduler may refuse requests before the first recovery PREA because of its fits check (prac_dram_controller.cpp:277); that refusal is not observable without instrumentation.", "A PREA issued before the recovery setup point marks the back-off start ambiguous and is excluded from recovery_latency; a refresh PREA at or after that point would still be taken as the back-off start."], "timing": record["timing"], "end_cycle": record["end_cycle"], "episode_records": found, "mechanism_events": mechanism["events"], "abo_threshold": mechanism["abo_threshold"], "alert_latency": alert_latency(found, warmup or 0, record["end_cycle"], tck), "recovery_latency": latency(found, "backoff_start", warmup or 0, record["end_cycle"], tck, recovery_latency_ends(found)), "window_basis": record["window_basis"]}
