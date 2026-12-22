"""Per-episode analyses of PRACLeak ABO recoveries and aligned probe requests.

Every relation reported here is derived (timing table, queue order) or associated (temporal overlap). None is causal.
Sources are under external/wmb/PRACLeak/ramulator2/src/ at c4809a8.
"""
import bisect
import statistics
from collections import Counter

import episodes
import evidence
import measures
from evidence import EvidenceError
from measures import shown

# rule:pracleak.recovery_prea_lead: the PREAs are enqueued once next_recovery_cycle - m_clk <= nRP + 5 (prac_dram_controller.cpp:170-176).
SETUP_SLACK = episodes.RECOVERY_SETUP_SLACK
# The issue gates below encode rule:pracleak.recovery_queue, rule:pracleak.recovery_prea_lead, rule:pracleak.head_of_line and rule:pracleak.pending_refab_issue.
QUEUE_RULE = ("PRAC queue: one PREA per rank, then RFMab alternating ranks, FIFO (prac_dram_controller.cpp:170-183). "
              "A command issues at the first cycle that is at or after its gate (PREA: recovery start - nRP - 5; RFMab: recovery start + 1, "
              "since RFMab is held in PRE_RECOVERY, :291-293), after its queue predecessor, after its rank is ready (prior REFab + tRFC, "
              "prior RFMab + tRFM, its rank's PREA + nRP for an RFMab), with no REFab pending in the priority buffer (:301-310 run whenever "
              "the PRAC head is ready, since :295-296 return only when it is not; :306 refuses a REFab that does not fit before the recovery start, and prac.cpp:142-145 clears that start in the plugin update after scheduling, :189-196), and with no other command issued in that cycle.")
ACCOUNTED = "given the observed history, the local issue rules account for every recovery command's issue cycle in the recorded run"
# Observed inputs come from the recorded run, so the accounting checks consistency with that history; it does not simulate the controller.
ACCOUNTING_INPUTS = {
    "REFab issue cycles": "observed, command trace; the k-th REFab of a rank is matched to the k-th refresh enqueue at k x tREFI (all_bank_refresh.cpp:40-54)",
    "RFMab issue cycles": "observed, command trace (prior RFMab per rank)",
    "recovery PREA issue cycles": "observed, command trace (an RFMab waits for its rank's PREA + nRP)",
    "recovery start": "observed, PRAC debug state transition PRE_RECOVERY to RECOVERY",
    "issue cycles of every command": "observed, command trace (one command per cycle)",
    "tRP": "config-derived timing", "tRFC": "config-derived timing", "tRFM": "config-derived timing", "tREFI": "config-derived timing",
}
CLASSES = ("in_progress_at_start", "issued_during_recovery", "issued_before_delay_end")


def load(run):
    """Episodes, commands and timing of a recorded PRACLeak run with PRAC debug output."""
    record = episodes.run_abo_recovery(run)
    if "episode_records" not in record:
        raise EvidenceError(record["abo_recovery"]["reason"])
    commands = list(evidence.text_events(run, "wmb"))
    return record["episode_records"], commands, record["timing"], record


def complete(episode):
    """An episode every analysis here can use: not censored, with its recovery start, both ends and its RFMab issues."""
    return episode.get("censoring") == "none" and all(episode.get(key) is not None for key in ("recovery_start", "backoff_end", "derived_end", "delay_end")) and bool(episode.get("rfm_issues"))


def recovery_preas(episode, trp):
    """Recovery PREA per rank: the first PREA on that rank at or after the setup point; others are listed apart."""
    setup = episode["recovery_start"] - trp - SETUP_SLACK
    own, other = {}, []
    for cycle, rank in episode["prea_issues"]:
        if cycle >= setup and rank not in own:
            own[rank] = cycle
        else:
            other.append([cycle, rank])
    return own, other


def late_prea(records, trp):
    """Recovery PREAs issued after the recovery start, per ABO, with the PREA records printed by the plugin."""
    rows, printed = [], 0
    for index, episode in enumerate(records):
        if not complete(episode):
            continue
        start = episode["recovery_start"]
        printed += sum(1 for cycle, _ in episode["prea_issues"] if episode["start"] < cycle <= start)
        own, other = recovery_preas(episode, trp)
        if any(cycle > start for cycle in own.values()):
            rows.append({"abo": index, "alert": episode["start"], "recovery_start": start, "prea": {rank: cycle - start for rank, cycle in sorted(own.items())},
                         "other_prea": [[cycle - start, rank] for cycle, rank in other], "rfmab": [[cycle - start, rank] for cycle, rank in episode["rfm_issues"]],
                         "alert_to_derived_end": episode["derived_end"] - episode["start"], "alert_to_delay_end": episode["delay_end"] - episode["start"]})
    late = sum(1 for row in rows for offset in row["prea"].values() if offset > 0)
    return {"rows": rows, "late_recovery_prea": late, "episodes_with_late_prea": len(rows), "prea_records_alert_to_recovery_start": printed, "excluded": {"incomplete": sum(1 for e in records if not complete(e))}}


def rank_gaps(records):
    """Gap between the ranks' last RFMab issues, the rank of the ACT that ended DELAY, and the order of the two ends."""
    rows = []
    for index, episode in enumerate(records):
        if not complete(episode):
            continue
        last = {}
        for cycle, rank in episode["rfm_issues"]:
            last[rank] = cycle
        rows.append({"abo": index, "gap": max(last.values()) - min(last.values()), "first_rank": min(last, key=last.get), "delay_end_act_rank": episode["delay_end_act_rank"], "delay_minus_derived": episode["delay_end"] - episode["derived_end"]})
    return {"gap": dict(Counter(row["gap"] for row in rows).most_common()), "delay_minus_derived": dict(Counter(row["delay_minus_derived"] for row in rows).most_common()),
            "delay_first_and_act_on_first_rank": sum(1 for row in rows if row["delay_minus_derived"] < 0 and row["delay_end_act_rank"] == row["first_rank"]),
            "delay_first": sum(1 for row in rows if row["delay_minus_derived"] < 0), "rows": rows, "excluded": {"incomplete": sum(1 for e in records if not complete(e))}}


def by_rank(commands, name):
    evidence.single_channel(commands, "rank-keyed ABO analysis")
    out = {}
    for command in commands:
        if command["command"] == name:
            out.setdefault(command["address"][1], []).append(command["cycle"])
    return out


def refresh_class(episode, refab, trfc):
    """Which REFab relations hold for one episode, using [issue, issue + tRFC); an incomplete episode is `censored`."""
    if not complete(episode):
        return "censored"
    start, last, end = episode["recovery_start"], episode["backoff_end"], episode["delay_end"]
    issues = [cycle for cycles in refab.values() for cycle in cycles]
    flags = {
        "in_progress_at_start": any(cycle < start < cycle + trfc for cycle in issues),
        "issued_during_recovery": any(start <= cycle <= last for cycle in issues),
        "issued_before_delay_end": any(last < cycle <= end for cycle in issues),
    }
    return "+".join(name for name in CLASSES if flags[name]) or "none"


distribution = measures.distribution


def refresh_classes(records, commands, timing):
    """Episodes per refresh class, with alert_latency and recovery latency per class (controller cycles)."""
    refab = by_rank(commands, "REFab")
    rfmab = by_rank(commands, "RFMab")
    groups = {}
    for index, episode in enumerate(records):
        name = refresh_class(episode, refab, timing["tRFC"]["cycles"])
        episode_rfm = {cycle for cycle, _ in episode.get("rfm_issues", [])}
        prior_rfm = name != "censored" and any(c < episode["recovery_start"] < c + timing["tRFM"]["cycles"] for cycles in rfmab.values() for c in cycles if c not in episode_rfm)
        groups.setdefault(name, []).append((index, episode, prior_rfm))
    out = {}
    for name, items in sorted(groups.items()):
        out[name] = {"count": len(items), "abos": [index for index, _, _ in items], "prior_rfmab_in_progress_at_start": sum(1 for *_, prior in items if prior)}
        for label, start, ends in (("alert_latency", "start", episodes.ALERT_ENDS), ("recovery_latency", "backoff_start", ("derived_end", "backoff_end"))):
            for end in ends:
                out[name][f"{label}.alert_to_{end}" if label == "alert_latency" else f"{label}.{end}"] = distribution([e[end] - e[start] for _, e, _ in items if complete(e) and e[start] is not None and not (start == "backoff_start" and e.get("backoff_start_ambiguous"))])
        out[name]["ambiguous_backoff_start"] = sum(1 for _, e, _ in items if e.get("backoff_start_ambiguous"))
    return out


def account(records, commands, timing):
    """Conditional queue accounting: from the observed history (ACCOUNTING_INPUTS), predict each recovery command's issue cycle with QUEUE_RULE and compare."""
    trp, trfc, trfm, trefi = (timing[name]["cycles"] for name in ("tRP", "tRFC", "tRFM", "tREFI"))
    refab = by_rank(commands, "REFab")
    pending = []  # (enqueue, issue) per REFab: the k-th REFab of a rank belongs to the k-th refresh enqueue (all_bank_refresh.cpp:40-54)
    for rank, cycles in refab.items():
        for k, cycle in enumerate(cycles, 1):
            if cycle < k * trefi:
                raise EvidenceError(f"REFab {k} on rank {rank} at {cycle} precedes its enqueue cycle {k * trefi}")
            pending.append((k * trefi, cycle))
    pending.sort()
    starts = [item[0] for item in pending]
    longest = max((issue - enqueue for enqueue, issue in pending), default=0)
    occupied = Counter(command["cycle"] for command in commands)
    by_rank_cmd = {name: by_rank(commands, name) for name in ("REFab", "RFMab")}

    def before(rank, name, t):
        cycles = by_rank_cmd[name].get(rank, [])
        i = bisect.bisect_left(cycles, t)
        return cycles[i - 1] if i else None

    def blocking_refab(t):
        return [item for item in pending[bisect.bisect_left(starts, t - longest):bisect.bisect_right(starts, t)] if item[0] <= t <= item[1]]

    rows = []
    for index, episode in enumerate(records):
        if not complete(episode):
            continue
        start = episode["recovery_start"]
        own, _ = recovery_preas(episode, trp)
        queue = [("PREA", rank, own.get(rank)) for rank in sorted(own)] + [("RFMab", rank, cycle) for cycle, rank in episode["rfm_issues"]]
        previous = None
        for kind, rank, observed in queue:
            t = start - trp - SETUP_SLACK if kind == "PREA" else start + 1
            t = max(t, previous + 1) if previous is not None else t
            notes = []
            for _ in range(5000):
                ready = [t]
                for name, span in (("REFab", trfc), ("RFMab", trfm)):
                    prior = before(rank, name, t)
                    if prior is not None:
                        ready.append(prior + span)
                if kind == "RFMab" and rank in own:
                    ready.append(own[rank] + trp)
                if max(ready) > t:
                    notes.append(f"rank {rank} ready at {max(ready) - start:+d}")
                    t = max(ready)
                    continue
                blocking = blocking_refab(t)
                if blocking:
                    t = min(issue for _, issue in blocking) + 1
                    notes.append(f"REFab pending until {t - 1 - start:+d}")
                    continue
                if occupied[t] and t != observed:
                    notes.append(f"cycle {t - start:+d} taken by another command")
                    t += 1
                    continue
                break
            else:
                raise EvidenceError(f"ABO {index}: {kind} rank {rank} found no issue cycle within 5000 accounting steps")
            rows.append({"abo": index, "command": kind, "rank": rank, "observed": None if observed is None else observed - start, "predicted": t - start, "exact": observed == t, "steps": notes})
            previous = observed if observed is not None else t
    exact = sum(row["exact"] for row in rows)
    statement = ACCOUNTED if exact == len(rows) else f"{len(rows) - exact} of {len(rows)} recovery commands are not accounted for by the local issue rules"
    return {"name": "conditional queue accounting", "statement": statement, "inputs": ACCOUNTING_INPUTS, "rule": QUEUE_RULE, "commands": len(rows), "exact": exact, "rows": rows, "excluded": {"incomplete": sum(1 for e in records if not complete(e))}}


def periodicity(records, classes, trefi, found):
    """Spacing of the episodes in each refresh class, in ABOs and in controller cycles, next to nREFI and the ABO interval. Storms are the abo_storm segmentation `found` (storms())."""
    alerts = [episode["start"] for episode in records]
    intervals = [b - a for a, b in zip(alerts, alerts[1:])]
    starts = [storm["abos"][0] for storm in found["storms"]]
    sizes = [len(storm["abos"]) for storm in found["storms"]]
    spacing = [alerts[b] - alerts[a] for a, b in zip(starts, starts[1:])]
    storm_of = {abo: n for n, storm in enumerate(found["storms"]) for abo in storm["abos"]}
    out = {"abo_interval": distribution(intervals), "tREFI": trefi, "storms": {"definition": "rule:analysis.abo_storm v" + found["definition"]["version"], "G": found["G"], "G_basis": found["G_basis"], "status": found["status"],
                                                                                  "count": len(starts), "sizes": dict(Counter(sizes).most_common()), "spacing": distribution(spacing), "spacing_over_tREFI": dict(Counter(round(x / trefi, 2) for x in spacing).most_common(5))}, "classes": {}}
    for name, item in classes.items():
        if name in ("none", "censored"):
            continue
        abos = item["abos"]
        cycles = [alerts[b] - alerts[a] for a, b in zip(abos, abos[1:])]
        out["classes"][name] = {"abos": abos, "abo_steps": [b - a for a, b in zip(abos, abos[1:])], "cycle_steps": cycles,
                                "cycle_steps_over_tREFI": [round(c / trefi, 3) for c in cycles], "recovery_start_mod_tREFI": [records[a]["recovery_start"] % trefi for a in abos],
                                "position_in_storm": dict(Counter(a - starts[storm_of[a]] for a in abos).most_common())}
    return out


def probe_alignment(run_a, run_b, core="probe.trace"):
    """Per-stimulus latency difference B minus A for a core whose mapping is one_to_one in both runs."""
    import latency_log
    logs = [latency_log.run_log(run)["cores"].get(core) for run in (run_a, run_b)]
    if not all(logs) or any(log["stimulus_mapping"]["mapping"] != "one_to_one" for log in logs):
        raise EvidenceError(f"{core}: stimulus mapping is not one_to_one in both runs; requests cannot be aligned")
    a = {record[2]: record for record in logs[0]["records"]}
    b = {record[2]: record for record in logs[1]["records"]}
    if set(a) != set(b):
        raise EvidenceError(f"{core}: the runs completed different stimuli")
    diffs = sorted(b[address][1] - a[address][1] for address in a)
    n = len(diffs)
    return {"core": core, "aligned": n, "mapping": "one_to_one (verified per run)", "unit": "core cycles",
            "difference_b_minus_a": distribution(diffs) | {"p01": measures.quantile(diffs, 0.01), "p99": measures.quantile(diffs, 0.99), "zero": sum(1 for d in diffs if d == 0), "positive": sum(1 for d in diffs if d > 0), "negative": sum(1 for d in diffs if d < 0)},
            "records_a": a, "records_b": b}


def transfer_check(run_events, run_requests):
    """Refuse to borrow episodes from run_events for run_requests unless both runs carry the same command records, the same
    experiment and stimulus provenance, and a comparison whose only configuration difference is the PRAC debug flag."""
    import compare
    record = lambda run: [(e["cycle"], e["command"], e["address"], e["reconstructed_address"]) for e in evidence.text_events(run, "wmb")]
    if record(run_events) != record(run_requests):
        raise EvidenceError("command records differ between the episode run and the request run; episodes cannot be borrowed")
    metadata = [evidence.load_metadata(run)[0] or {} for run in (run_events, run_requests)]
    keys = ("definition_sha256", "generator_sha256", "seed")
    provenance = [({key: (item.get("experiment") or {}).get(key) for key in keys}, item.get("workloads")) for item in metadata]
    if any(value is None for item in provenance for value in item[0].values()) or any(item[1] is None for item in provenance):
        raise EvidenceError("experiment provenance (definition, generator, seed or workload hashes) is not recorded for both runs; episodes cannot be borrowed")
    if provenance[0] != provenance[1]:
        raise EvidenceError("experiment provenance or stimulus hashes differ; episodes cannot be borrowed")
    debug = [f"config/{key}" for key in compare.configuration(run_events, metadata[0]) if key.endswith("/plugins/PRAC/ControllerPlugin/debug")]
    earlier = evidence.CACHE["reads"]
    comparison = compare.compare(run_requests, run_events, intervention=debug)
    evidence.CACHE["reads"] = earlier + comparison["cache"]["entries"]
    transparency = {"intervention": debug, "intervention_assessment": comparison["contract"]["intervention"]["assessment"], "controlled_variables": comparison["contract"]["controlled_variables"]["assessment"], "command_alignment": comparison["commands"]["command_alignment"].get("outcome")}
    if (transparency["intervention_assessment"], transparency["controlled_variables"], transparency["command_alignment"]) != ("satisfied", "satisfied", "identical"):
        raise EvidenceError(f"the transparency comparison does not show an observer-only difference: {transparency}")
    return {"command_records": "identical", "provenance": "identical", "transparency": transparency}


def tail(run_base, run_abo, run_events, core="probe.trace"):
    """Requests of run_abo above run_base's maximum latency, with the ABO episode their lifetime overlaps (associated)."""
    import latency_log
    alignment = probe_alignment(run_base, run_abo, core)
    log = latency_log.run_log(run_abo)
    records, commands, timing, _ = load(run_events)
    transfer = transfer_check(run_events, run_abo) if run_events != run_abo else {"command_records": "same run", "provenance": "same run", "transparency": None}
    refab = by_rank(commands, "REFab")
    limit = max(record[1] for record in alignment["records_a"].values())
    # An incomplete episode has no end; its span reaches past every request, and a request touching it is inconclusive.
    spans = [(e["start"], max(e["derived_end"], e["delay_end"]) if complete(e) else float("inf")) for e in records]
    rows = []
    for address, (arrive, latency, _) in sorted(alignment["records_b"].items(), key=lambda item: -item[1][1]):
        if latency <= limit:
            continue
        begin = latency_log.memory_cycle(arrive - latency, log["frontend_clock_ratio"], log["memory_clock_ratio"])
        end = latency_log.memory_cycle(arrive, log["frontend_clock_ratio"], log["memory_clock_ratio"])
        hits = overlapping(spans, begin, end)
        rows.append({"address": address, "latency": latency, "base_latency": alignment["records_a"][address][1], "lifetime": [begin, end],
                     "abo": hits, "class": [refresh_class(records[j], refab, timing["tRFC"]["cycles"]) for j in hits],
                     "alert_to_delay_end": [records[j]["delay_end"] - records[j]["start"] if complete(records[j]) else None for j in hits]})
    core_ps = timing["tRFC"]["inputs"]["tCK_ps"] * log["memory_clock_ratio"] / log["frontend_clock_ratio"]
    groups = {}
    for row in rows:
        groups.setdefault(tail_group(row["class"]), []).append(row)
    by_class = {name: distribution([r["latency"] for r in items]) | {"overlapped_episodes": dict(Counter(len(r["abo"]) for r in items))} for name, items in groups.items()}
    return {"relation": "associated", "label": "lifetime overlaps the ABO episode [alert, later end]", "episode_transfer": transfer, "base_max_latency": limit, "core_tck_ps": core_ps, "by_class": by_class, "rows": rows}


# Default precedence for a request that touches several classes, open for review: a REFab issued during the recovery or in progress at its start can delay recovery commands; one issued before the delay end only moves that end.
TAIL_PRECEDENCE = ("issued_during_recovery", "in_progress_at_start", "issued_before_delay_end", "none")


def tail_group(classes):
    """The highest-precedence flag among all classes a request touches; a combined class such as a+b contributes both flags."""
    flags = {flag for name in classes for flag in name.split("+")}
    if "censored" in flags:
        return "inconclusive"
    return next((name for name in TAIL_PRECEDENCE if name in flags), "no episode")


def overlapping(spans, begin, end):
    """Indices of every span [start, end] (sorted by start) that intersects [begin, end], boundaries included, with no look-back limit."""
    if not spans:
        return []
    longest = max(b - a for a, b in spans)
    starts = [a for a, _ in spans]
    return [j for j in range(bisect.bisect_left(starts, begin - longest), bisect.bisect_right(starts, end)) if spans[j][1] >= begin]


# Measures for the mitigation-work, recovery-duration and refresh-collision questions. Values are controller cycles of the native trace.
# They report values and statuses, never satisfied or violated.
STORM = {"version": "1", "role": "output", "rule": "rule:analysis.abo_storm", "grouping": "maximal runs of consecutive abo_recovery episodes whose alert gaps are below G (controller cycles)",
         "stable_range": "the G over which the segmentation is unchanged: from the largest within-storm gap plus one to the smallest between-storm gap",
         "separation": "clean when the segmentation has within-storm and between-storm gaps and the smallest between-storm gap is at least four times the lower end of the stable range; otherwise storm-based results are inconclusive. The factor of four is a provisional analysis heuristic",
         "G_basis": "explicit when the caller supplies G; default_tREFI otherwise, an exploratory default. Registering G before a run belongs to the expectation layer",
         "separating_ranges": "every range of G between two consecutive distinct gaps that would give a clean segmentation; empty when no G separates the gap distribution",
         "censoring": "a storm with an incomplete episode, or whose last alert lies less than G before the run's end cycle, is right-censored, excluded from per-storm measures and counted"}


def storms(records, gap, end_cycle, basis="explicit"):
    """abo_storm segmentation of the episodes (STORM); `basis` records whether G was supplied or is the default."""
    if type(gap) is not int or gap < 1:
        raise ValueError(f"storm gap G must be a positive number of controller cycles, not {gap!r}")
    alerts = [episode["start"] for episode in records]
    gaps = [b - a for a, b in zip(alerts, alerts[1:])]
    low, high = max((g for g in gaps if g < gap), default=0) + 1, min((g for g in gaps if g >= gap), default=None)
    groups = []
    for index, alert in enumerate(alerts):
        if not groups or alert - alerts[groups[-1][-1]] >= gap:
            groups.append([])
        groups[-1].append(index)
    out = [{"abos": group, "first_alert": alerts[group[0]], "last_alert": alerts[group[-1]],
            "censoring": "right" if any(not complete(records[i]) for i in group) or end_cycle - alerts[group[-1]] < gap else "none"} for group in groups]
    status = "not_observed" if not out else "observed" if low > 1 and high is not None and high >= 4 * low else "inconclusive"
    distinct = sorted(set(gaps))
    separating = [[a + 1, b] for a, b in zip(distinct, distinct[1:]) if b >= 4 * (a + 1)]
    return {"definition": STORM, "status": status, "G": gap, "G_basis": basis, "stable_range": [low, high], "separating_ranges": separating, "storms": out, "excluded": {"right_censored": sum(1 for item in out if item["censoring"] != "none")}}


# RoCoRaBaCh at c4809a8 (addr_mapper/impl/linear_mappers.cpp:85-101) slices, from the low bits after the transfer offset, channel, the bank level, the bank-group level,
# rank, column and row. Widths are log2 of the organization, the column less log2 of the prefetch (:28-36); the offset is log2(16 x 32 / 8) = 6 (DDR5-VRR.cpp:47, :332).
MAPPED_ORG = {"DDR5_16Gb_x8": {"bankgroup": 8, "bank": 4, "row": 1 << 16, "column": (1 << 10) // 16}}  # DDR5-VRR.cpp:18
# The adapter reproduces the mapping only where every input it rests on is the one read at c4809a8: the BHO3 trace format (bhcore.cpp:30-47),
# NoTranslation as the identity (no_translation.cpp:22-27), the BHDRAMSystem mapper call, and an organization from the preset with only channel and rank overridden.
MAPPING_SUPPORT = {"version": "0.1", "role": "input", "revision": "c4809a8", "Frontend/impl": "BHO3", "Frontend/Translation/impl": "NoTranslation", "MemorySystem/impl": "BHDRAMSystem", "MemorySystem/DRAM/impl": "DDR5-VRR",
                   "MemorySystem/AddrMapper/impl": "RoCoRaBaCh", "org_keys": ("preset", "channel", "rank")}


def mapping_unsupported(config, revision):
    """The first applicability condition of the address adapter that the run does not meet, or None (MAPPING_SUPPORT)."""
    if not str(revision or "").startswith(MAPPING_SUPPORT["revision"]):
        return f"source revision {revision} is not {MAPPING_SUPPORT['revision']}"
    for key, value in MAPPING_SUPPORT.items():
        if "/" in key and config.get(key) != value:
            return f"{key} is {config.get(key)!r}, not {value}"
    extra = sorted(key for key in config if key.startswith("MemorySystem/AddrMapper/") and key != "MemorySystem/AddrMapper/impl")
    extra += sorted(key for key in config if key.startswith("MemorySystem/DRAM/org/") and key.rsplit("/", 1)[1] not in MAPPING_SUPPORT["org_keys"])
    if extra:
        return f"{extra[0]} changes the organization or the mapping"
    if config.get("MemorySystem/DRAM/org/preset") not in MAPPED_ORG:
        return f"organization preset {config.get('MemorySystem/DRAM/org/preset')!r} is not in the adapter's table"
    for level in ("channel", "rank"):
        count = config.get(f"MemorySystem/DRAM/org/{level}", "1")
        if not str(count).isdigit() or int(count) < 1 or int(count) & (int(count) - 1):
            return f"{level} count {count!r} is not a power of two"
    return None


def trace_addresses(path):
    """Load and store addresses of one BHO3 trace (bhcore.cpp:30-47), as [(load, store or None)]; a line outside that format raises."""
    out = []
    with path.open() as source:
        for number, line in enumerate(source, 1):
            tokens = line.split()
            if len(tokens) not in (2, 3) or not all(t.isdigit() for t in tokens):
                raise evidence.EvidenceError(f"{path.name} line {number} is not a BHO3 trace line")
            out.append((int(tokens[1]), int(tokens[2]) if len(tokens) == 3 else None))
    return out


def rocorabach(address, org, channels, ranks):
    """{level: index} for one physical address under PRACLeak's RoCoRaBaCh mapper."""
    rest, out = address >> 6, {}
    for level, count in (("channel", channels), ("bank", org["bank"]), ("bankgroup", org["bankgroup"]), ("rank", ranks), ("column", org["column"]), ("row", org["row"])):
        bits = count.bit_length() - 1
        out[level], rest = rest & ((1 << bits) - 1), rest >> bits
    return out


def flat_bank(address, config):
    """(channel/flat bank, row) of one address under the supported mapping."""
    org = MAPPED_ORG[config["MemorySystem/DRAM/org/preset"]]
    v = rocorabach(address, org, int(config.get("MemorySystem/DRAM/org/channel", 1)), int(config.get("MemorySystem/DRAM/org/rank", 1)))
    return f"{v['channel']}/{v['rank'] * org['bankgroup'] * org['bank'] + v['bankgroup'] * org['bank'] + v['bank']}", v["row"]


def stimuli(config):
    return [value.removeprefix("./") for key, value in config.items() if key.startswith(("Frontend/traces/", "Frontend/no_wait_traces/"))]


def stimulus_rows(run, config, core, revision):
    """N_stim per flat bank: the distinct rows of a core's stimulus through the address mapping, with its rotation (rule:e1.aggressor_rows)."""
    reason = mapping_unsupported(config, revision)
    if reason:
        return measures.result("not_modeled", None, {}, f"the address mapping is not applied: {reason}")
    if core not in stimuli(config):
        return measures.result("not_modeled", None, {}, f"{core} is not a stimulus of this run")
    accesses = trace_addresses(evidence.safe_file(run, core))
    if any(store is not None for _, store in accesses):
        return measures.result("not_modeled", None, {}, f"{core} has store addresses; N_stim is defined for load-only stimuli")
    sequence = {}
    for load, _ in accesses:
        bank, row = flat_bank(load, config)
        sequence.setdefault(bank, []).append(row)
    banks = {}
    for bank, rows in sorted(sequence.items()):
        order = list(dict.fromkeys(rows))
        counts = Counter(rows)
        banks[bank] = {"N_stim": len(order), "rows": sorted(order), "accesses": len(rows), "fixed_rotation": all(row == order[i % len(order)] for i, row in enumerate(rows)), "accesses_per_row": [min(counts.values()), max(counts.values())]}
    return measures.result("observed", {"banks": banks, "single_bank": len(banks) == 1, "mapping": "RoCoRaBaCh, PRACLeak c4809a8", "bank_key": "channel/flat bank (rank x banks per rank + bank group x banks per group + bank)"}, {})


def bank_exclusivity(run, config, core, bank):
    """Workload-level exclusivity of `bank` for `core`: the other stimuli's load and store addresses mapped to it. Zero accesses leave exclusivity unknown, since requests the frontend may issue beyond its stimuli are not established."""
    counts = {}
    for name in stimuli(config):
        if name != core:
            counts[name] = sum(1 for load, store in trace_addresses(evidence.safe_file(run, name)) for address in (load, store) if address is not None and flat_bank(address, config)[0] == bank)
    basis = {"bank": bank, "other_stimulus_accesses": counts}
    if any(counts.values()):
        return measures.result("observed", {"exclusive": False}, {}) | basis
    return measures.result("inconclusive", None, {}, "no other stimulus maps to the bank; requests beyond the listed stimuli (cache evictions, prefetches) are not established for this frontend, so exclusivity stays unknown") | basis


def act_rows(commands, bankgroups, banks):
    """Distinct ACT rows per channel/flat bank in the native trace, with ACT counts; flat bank IDs as prac_events.link computes them."""
    out = {}
    for c in commands:
        if c["command"] == "ACT":
            channel, rank, group, bank, row = c["address"][:5]
            out.setdefault(f"{channel}/{rank * bankgroups * banks + group * banks + bank}", Counter())[row] += 1
    return out


ORDERED_INPUT = {"version": "0.1", "role": "input", "rule": "rule:fp.work_grouping",
                 "sequence": "the rows of the ACT commands to the stimulus bank (from STIMULUS_ROWS) issued in the window [start, end) of controller cycles, in issue order; the window is declared by the caller, or the whole run [0, end cycle) when none is declared, and is never defined through alerts, storms or other mechanism outputs",
                 "order": "the stimulus rows in the order of their first ACT inside the window; a window that starts inside a rotation gives a rotation of the same cyclic order",
                 "deviation": "an ACT whose row is not the successor, in the order, of the most recent ACT to a stimulus row; an ACT to a row outside the stimulus is a deviation and is not used as a predecessor; the first ACT of the window is never a deviation",
                 "cyclic": "true when every stimulus row has an ACT in the window and there is no deviation",
                 "incomplete": "not_modeled where STIMULUS_ROWS is; not_observed when the window holds no ACT to the bank"}


def ordered_input(commands, bank, rows, bankgroups, banks, window):
    """ORDERED_INPUT over the ACT stream to `bank` (channel/flat bank key) in window = (start, end) controller cycles."""
    start, end = window
    sequence = [(c["cycle"], c["address"][4]) for c in commands if c["command"] == "ACT" and start <= c["cycle"] < end
                and f"{c['address'][0]}/{c['address'][1] * bankgroups * banks + c['address'][2] * banks + c['address'][3]}" == bank]
    if not sequence:
        return measures.result("not_observed", {"bank": bank, "window": [start, end], "acts": 0}, {})
    stimulus = set(rows)
    order = list(dict.fromkeys(row for _, row in sequence if row in stimulus))
    successor = {row: order[(i + 1) % len(order)] for i, row in enumerate(order)}
    deviations, previous = [], None
    for index, (cycle, row) in enumerate(sequence):
        if index and (row not in stimulus or previous is None or successor[previous] != row):
            deviations.append([index, cycle, row])
        if row in stimulus:
            previous = row
    missing = sorted(stimulus - set(order))
    value = {"bank": bank, "window": [start, end], "acts": len(sequence), "order": order, "cyclic": not missing and not deviations, "deviations": len(deviations),
             "deviation_positions": deviations, "foreign_acts": sum(1 for _, row in sequence if row not in stimulus), "stimulus_rows_without_act": missing}
    return measures.result("observed", value, {})


STIMULUS_ROWS = {"version": "0.1", "role": "input", "rule": "rule:e1.aggressor_rows", "value": "per channel/flat bank, the distinct rows of one stimulus through the address mapping (N_stim), its access count, whether it repeats one fixed order, and the smallest and largest access count per row",
                 "applicability": "not_modeled unless MAPPING_SUPPORT holds; not_modeled for a stimulus with store addresses"}
ACT_ROW_CONTAINMENT = {"version": "0.1", "role": "input", "value": "whether the distinct ACT rows of the stimulus bank in the native trace lie inside the stimulus rows; it says nothing about which core caused an ACT", "incomplete": "not_modeled where STIMULUS_ROWS is"}
BANK_EXCLUSIVITY = {"version": "0.1", "role": "input", "value": "workload level: the other stimuli's load and store addresses mapped to the bank; any access makes it not exclusive, none leaves it unknown",
                    "use": "a reported fact; never an applicability condition"}
MITIGATION_WORK = {"version": "0.3", "role": "output", "rules": ["rule:e1.aggressor_rows", "rule:prac.rfm.target_selection", "rule:pracleak.rfm_target_max_counter", "rule:analysis.abo_storm"], "bank": "the single bank of the aggressor stimulus, from N_stim; never from the trace or the mechanism events",
                   "per_storm": "complete storms only. N_cross: distinct rows with a threshold_crossing after the previous storm's last delay end and up to this storm's last delay end; the attribution is by time interval and matches no crossing to the target or the ABO that followed it. N_tgt and M_ops: distinct rows and number of mitigation_target events in the bank from the storm's first alert to its last delay end. M_rep = M_ops - N_tgt. reset_counts: the counter each target held when the debug log printed it.",
                   "parameters": "G and G_basis of the storm segmentation"}


def mitigation_work(run, records, commands, record, found, core, input_window=None):
    """Stimulus, trace and mechanism quantities of the aggressor bank, kept apart: STIMULUS_ROWS, ACT_ROW_CONTAINMENT, ORDERED_INPUT and BANK_EXCLUSIVITY are inputs, MITIGATION_WORK per storm is an output."""
    from compare import flatten_yaml
    config = flatten_yaml(evidence.safe_file(run, evidence.verify(run)["metadata"]["configuration"]["file"]).read_text())
    import prac_events
    stimulus = stimulus_rows(run, config, core, evidence.verify(run)["metadata"].get("source_revision"))
    per_bank = act_rows(commands, *prac_events.ORGANIZATION[config["MemorySystem/DRAM/org/preset"]])
    trace = {bank: {"distinct_rows": len(rows), "acts": sum(rows.values())} for bank, rows in per_bank.items()}
    out = {"definition": MITIGATION_WORK, "stimulus": stimulus, "trace_rows": trace}
    if stimulus["status"] != "observed" or not stimulus["value"]["single_bank"]:
        reason = stimulus.get("reason") or "the stimulus spans several banks"
        return out | {name: measures.result("not_modeled", None, {}, reason) for name in ("act_row_containment", "ordered_input", "bank_exclusivity", "per_storm")}
    bank, item = next(iter(stimulus["value"]["banks"].items()))
    rows = per_bank.get(bank, Counter())
    foreign = {row: n for row, n in rows.items() if row not in set(item["rows"])}
    out["act_row_containment"] = measures.result("observed", {"bank": bank, "trace_distinct_rows": len(rows), "contained": not foreign, "stimulus_rows_without_act": sorted(set(item["rows"]) - set(rows)), "foreign_rows": len(foreign), "foreign_acts": sum(foreign.values())}, {})
    out["ordered_input"] = ordered_input(commands, bank, item["rows"], *prac_events.ORGANIZATION[config["MemorySystem/DRAM/org/preset"]], input_window or (0, record["end_cycle"]))
    out["bank_exclusivity"] = bank_exclusivity(run, config, core, bank)
    out["per_storm"] = storm_work(records, record["mechanism_events"], found, int(bank.split("/")[1]), record["abo_threshold"]) | {"bank": bank, "N_stim": item["N_stim"]}
    return out


def storm_work(records, events, found, flat, threshold):
    """Per complete storm: ABO and RFMab counts, and N_cross, N_tgt, M_ops, M_rep and reset counts in flat bank `flat` (MITIGATION_WORK)."""
    per_storm, previous = [], -1
    for storm in found["storms"]:
        ends = [records[i]["delay_end"] for i in storm["abos"] if records[i]["delay_end"] is not None]
        last = max(ends) if ends else None
        if storm["censoring"] == "none":
            targets = [e for e in events if e["event"] == "mitigation_target" and e["bank"] == flat and storm["first_alert"] <= e["cycle"] <= last]
            crossed = {e["row"] for e in events if e["event"] == "threshold_crossing" and e["bank"] == flat and previous < e["cycle"] <= last}
            rfm = Counter(rank for i in storm["abos"] for _, rank in records[i]["rfm_issues"])
            per_storm.append({"abos": storm["abos"], "abo_count": len(storm["abos"]), "rfmab_per_rank": dict(sorted(rfm.items())), "N_cross": len(crossed), "N_tgt": len({e["row"] for e in targets}),
                              "M_ops": len(targets), "M_rep": len(targets) - len({e["row"] for e in targets}), "reset_counts": [e["count"] for e in targets], "below_threshold": sum(1 for e in targets if e["count"] < threshold)})
        previous = last if last is not None else previous
    status = "inconclusive" if found["status"] == "inconclusive" else "observed" if per_storm else "not_observed"
    reason = "the storm segmentation does not separate the alert gaps" if status == "inconclusive" else None
    return measures.result(status, None if status == "inconclusive" else per_storm, found["excluded"], reason) | {"threshold": threshold}


RECOVERY_CLASSIFICATION = {"version": "0.2", "role": "output", "interval": "per boundary pair, [backoff_start, end) with the end of that pair (episodes.RECOVERY_LATENCY)",
                           "scope": "the channel pairs (derived_end, backoff_end) look at the commands of every rank; derived_end_rank<r> looks at rank r only",
                           "refresh": "a REFab in scope whose busy interval [issue, issue + tRFC) intersects the pair's interval",
                           "prior_rfm": "an RFMab of another episode in scope whose busy interval [issue, issue + tRFM) intersects the pair's interval",
                           "clean": "neither holds; the clean set is computed separately for each pair", "incomplete": "censored episodes are excluded and counted",
                           "ambiguous_start": "episodes whose back-off start is ambiguous are excluded and counted, since the interval has no known start",
                           "descriptive": "refresh_classes keeps the descriptive REFab relations to the recovery start; they do not decide cleanliness"}


def recovery_classification(records, commands, timing):
    """Per boundary pair, the episodes whose measured interval is free of refresh and of other RFM busy time in the pair's scope, with their latency (RECOVERY_CLASSIFICATION)."""
    refab, rfmab = by_rank(commands, "REFab"), by_rank(commands, "RFMab")
    trfc, trfm = timing["tRFC"]["cycles"], timing["tRFM"]["cycles"]
    usable = [(i, e) for i, e in enumerate(records) if complete(e) and e.get("backoff_start") is not None and not e.get("backoff_start_ambiguous")]
    pairs = {}
    for end in episodes.recovery_latency_ends([e for _, e in usable]):
        rank = int(end.removeprefix("derived_end_rank")) if end.startswith("derived_end_rank") else None
        clean, values = [], []
        for index, e in usable:
            a, b = e["backoff_start"], episodes.end_of(e, end)
            own = {(cycle, r) for cycle, r in e["rfm_issues"]}
            hit = lambda table, length, skip: any(c < b and c + length > a for r, cycles in table.items() if rank is None or r == rank for c in cycles if (c, r) not in skip)
            if b is not None and not hit(refab, trfc, set()) and not hit(rfmab, trfm, own):
                clean.append(index)
                values.append(b - a)
        pairs[end] = {"scope": "channel" if rank is None else f"rank {rank}", "clean": len(clean), "abos": clean, "latency": distribution(values)}
    return {"definition": RECOVERY_CLASSIFICATION, "pairs": pairs,
            "excluded": {"incomplete": sum(1 for e in records if not complete(e)), "ambiguous_start": sum(1 for e in records if complete(e) and (e.get("backoff_start") is None or e.get("backoff_start_ambiguous")))}}


RANK_OFFSETS = {"version": "0.1", "role": "output", "value": "per complete episode, each rank's first recovery RFMab and first recovery PREA minus rank 0's, controller cycles", "incomplete": "censored episodes are excluded and counted"}
REFRESH_PHASE = {"version": "0.1", "role": "output", "value": "per complete episode and rank, the alert minus that rank's last REFab issue at or before the alert, controller cycles", "incomplete": "censored episodes and episodes before a rank's first REFab are excluded and counted"}
REFAB_RANK_OFFSET = {"version": "0.1", "role": "output", "value": "the k-th REFab of each rank minus the k-th REFab of rank 0 (all_bank_refresh.cpp:40-54)", "incomplete": "unpaired REFab are counted"}
ABO_DELAY = {"version": "0.1", "role": "output", "episode": "abo_delay", "value": "ACT count and elapsed controller cycles of complete abo_delay episodes", "incomplete": "right-censored episodes are excluded and counted"}


def rank_offsets(records, trp):
    """Per complete episode, each rank's first RFMab and first recovery PREA minus rank 0's (controller cycles)."""
    firsts = {"first_rfmab": {}, "first_recovery_prea": {}}
    for episode in records:
        if not complete(episode):
            continue
        rfm = {}
        for cycle, rank in episode["rfm_issues"]:
            rfm.setdefault(rank, cycle)
        own, _ = recovery_preas(episode, trp)
        for name, first in (("first_rfmab", rfm), ("first_recovery_prea", own)):
            for rank, cycle in first.items():
                if rank != 0 and 0 in first:
                    firsts[name].setdefault(f"rank{rank}-rank0", []).append(cycle - first[0])
    return {name: {key: distribution(values) | {"values": dict(Counter(values).most_common())} for key, values in item.items()} for name, item in firsts.items()} | {"excluded": {"incomplete": sum(1 for e in records if not complete(e))}}


def refresh_phase(records, commands):
    """Per complete episode and rank, the alert minus that rank's last REFab issue at or before the alert (controller cycles)."""
    refab = by_rank(commands, "REFab")
    phases, before_first = {}, Counter()
    for episode in records:
        if not complete(episode):
            continue
        for rank, cycles in refab.items():
            i = bisect.bisect_right(cycles, episode["start"])
            if i:
                phases.setdefault(rank, []).append(episode["start"] - cycles[i - 1])
            else:
                before_first[rank] += 1
    return {"reference": "alert", "per_rank": {rank: distribution(values) for rank, values in sorted(phases.items())}, "values": {rank: values for rank, values in sorted(phases.items())},
            "excluded": {"incomplete": sum(1 for e in records if not complete(e)), "before_first_refab": dict(before_first)}}


def refab_rank_offset(commands):
    """The k-th REFab of each rank minus the k-th REFab of rank 0; the k-th REFab of a rank serves the k-th refresh enqueue (all_bank_refresh.cpp:40-54)."""
    refab = by_rank(commands, "REFab")
    base = refab.get(0, [])
    return {f"rank{rank}-rank0": distribution([b - a for a, b in zip(base, cycles)]) | {"unpaired": abs(len(cycles) - len(base))} for rank, cycles in sorted(refab.items()) if rank != 0}


REFRESH_COLLISION = {"version": "0.1", "role": "output", "rule": "rule:fp.periodic_phase_collision", "window": "[alert, alert + W), W in controller cycles supplied by the caller and never derived from the observed episode",
                     "issue_inside": "a REFab of the rank issues inside the window", "busy_overlap": "a REFab's [issue, issue + tRFC) on the rank intersects the window",
                     "incomplete": "censored episodes and windows that reach past the run's end cycle are excluded and counted"}


def refresh_collision(records, commands, trfc, window, end_cycle):
    """Collision flags of each complete episode's window with every rank's REFab, under both definitions (REFRESH_COLLISION)."""
    if window is None:
        return measures.result("not_modeled", None, {}, "no window length W was supplied") | {"definition": REFRESH_COLLISION}
    refab = by_rank(commands, "REFab")
    used = [e for e in records if complete(e) and e["start"] + window <= end_cycle]
    counts = {}
    for episode in used:
        a, b = episode["start"], episode["start"] + window
        flags = {rank: (any(a <= c < b for c in cycles), any(c < b and c + trfc > a for c in cycles)) for rank, cycles in refab.items()}
        for rank, (inside, busy) in list(flags.items()) + [("any", (any(f[0] for f in flags.values()), any(f[1] for f in flags.values())))]:
            item = counts.setdefault(str(rank), {"issue_inside": 0, "busy_overlap": 0})
            item["issue_inside"] += inside
            item["busy_overlap"] += busy
    value = {rank: {name: measures.ratio(n, len(used)) for name, n in item.items()} for rank, item in sorted(counts.items())}
    excluded = {"incomplete": sum(1 for e in records if not complete(e)), "window_past_end": sum(1 for e in records if complete(e) and e["start"] + window > end_cycle)}
    return measures.result("observed" if used else "not_observed", value, excluded) | {"definition": REFRESH_COLLISION, "W": window}


def summary(run, storm_gap=None, window=None, aggressor="aggressor.trace", input_window=None):
    """The ABO analyses of one run, as data. storm_gap defaults to tREFI; window (W, controller cycles) has no default; input_window (start, end) bounds ORDERED_INPUT and defaults to the whole run.
    `instances` names, for each output, the definition instance it was computed under (measures.instance)."""
    records, commands, timing, record = load(run)
    classes = refresh_classes(records, commands, timing)
    trefi, trfc = timing["tREFI"]["cycles"], timing["tRFC"]["cycles"]
    found = storms(records, trefi, record["end_cycle"], "default_tREFI") if storm_gap is None else storms(records, storm_gap, record["end_cycle"])
    delays = episodes.abo_delay(records, commands)
    classification = recovery_classification(records, commands, timing)
    storm_parameters = {"G": found["G"], "G_basis": found["G_basis"]}
    instances = {"storms": measures.instance("abo_storm", STORM, **storm_parameters), "mitigation_work.per_storm": measures.instance("mitigation_work", MITIGATION_WORK, **storm_parameters),
                 "mitigation_work.stimulus": measures.instance("stimulus_rows", STIMULUS_ROWS, core=aggressor), "mitigation_work.mapping_support": measures.instance("mapping_support", MAPPING_SUPPORT, core=aggressor),
                 "mitigation_work.act_row_containment": measures.instance("act_row_containment", ACT_ROW_CONTAINMENT, core=aggressor),
                 # A whole-run window enters the instance by name, since its end cycle differs per run; a declared window enters with its bounds.
                 "mitigation_work.ordered_input": measures.instance("ordered_input", ORDERED_INPUT, core=aggressor, window=list(input_window) if input_window else "whole_run"),
                 "mitigation_work.bank_exclusivity": measures.instance("bank_exclusivity", BANK_EXCLUSIVITY, core=aggressor),
                 "abo_delay": measures.instance("abo_delay", ABO_DELAY), "rank_offsets": measures.instance("rank_offsets", RANK_OFFSETS), "refresh_phase": measures.instance("refresh_phase", REFRESH_PHASE),
                 "refab_rank_offset": measures.instance("refab_rank_offset", REFAB_RANK_OFFSET), "refresh_collision": measures.instance("refresh_collision", REFRESH_COLLISION, W=window)}
    instances |= {f"recovery_classification.{end}": measures.instance("recovery_classification", RECOVERY_CLASSIFICATION, pair=end, scope=item["scope"]) for end, item in classification["pairs"].items()}
    return {"run_id": run.name, "episodes": len(records), "timing": {k: timing[k]["cycles"] for k in ("tRP", "tRFC", "tRFM", "tREFI")},
            "late_prea": late_prea(records, timing["tRP"]["cycles"]), "rank_gaps": rank_gaps(records), "refresh_classes": classes,
            "conditional_queue_accounting": account(records, commands, timing), "periodicity": periodicity(records, classes, trefi, found),
            "abo_delay": {"definition": ABO_DELAY, "acts": dict(Counter(e["acts"] for e in delays if e["censoring"] == "none")), "elapsed": distribution([e["elapsed"] for e in delays if e["censoring"] == "none"]), "excluded": {"right_censored": sum(1 for e in delays if e["censoring"] != "none")}},
            "storms": found, "mitigation_work": mitigation_work(run, records, commands, record, found, aggressor, input_window),
            "recovery_classification": classification, "rank_offsets": rank_offsets(records, timing["tRP"]["cycles"]),
            "refresh_phase": refresh_phase(records, commands), "refab_rank_offset": refab_rank_offset(commands), "refresh_collision": refresh_collision(records, commands, trfc, window, record["end_cycle"]),
            "instances": instances}


def text(result):
    """Plain-text rendering of summary(); offsets are controller cycles relative to the recovery start."""
    late = result["late_prea"]
    lines = [f"ABO analysis of {result['run_id']}: {result['episodes']} episodes; timing (controller cycles) " + ", ".join(f"{k} {v}" for k, v in result["timing"].items()),
             f"Late recovery PREA: {late['late_recovery_prea']} in {late['episodes_with_late_prea']} ABOs; PREA records between alert and recovery start: {late['prea_records_alert_to_recovery_start']}",
             "  ABO | alert | recovery start | recovery PREA per rank | other PREA | RFMab (rank) | alert to derived end / delay end"]
    lines += [f"  {r['abo']} | {r['alert']} | {r['recovery_start']} | " + ", ".join(f"r{k} {v:+d}" for k, v in r["prea"].items()) + f" | {r['other_prea'] or '-'} | " + ", ".join(f"{c:+d} ({k})" for c, k in r["rfmab"]) + f" | {r['alert_to_derived_end']} / {r['alert_to_delay_end']}" for r in late["rows"]]
    gaps = result["rank_gaps"]
    lines.append(f"Rank gap between last RFMab issues: {gaps['gap']}; delay end minus derived end: {gaps['delay_minus_derived']}; delay end first in {gaps['delay_first']} episodes, {gaps['delay_first_and_act_on_first_rank']} of them with the DELAY-ending ACT on the rank whose RFMab came first")
    acc = result["conditional_queue_accounting"]
    lines.append(f"Conditional queue accounting (derived from observed REFab, RFMab, PREA and recovery-start cycles): {acc['exact']} of {acc['commands']} recovery commands at the predicted cycle; {acc['statement']}")
    lines.extend(f"  ABO {r['abo']} {r['command']} rank {r['rank']}: observed {r['observed']}, predicted {r['predicted']}; " + "; ".join(r["steps"]) for r in acc["rows"] if not r["exact"])
    lines.append("REFab classes ([issue, issue + tRFC)); distributions in controller cycles as median [min, max]:")
    for name, item in result["refresh_classes"].items():
        dist = "; ".join(f"{key} {shown(v['median'])} [{shown(v['min'])}, {shown(v['max'])}]" for key, v in item.items() if "." in key)
        lines.append(f"  {name}: {item['count']} episodes (prior RFMab in progress at start: {item['prior_rfmab_in_progress_at_start']}); {dist}")
    period = result["periodicity"]
    storms = period["storms"]
    lines.append(f"ABO interval: median {shown(period['abo_interval']['median'])}, max {shown(period['abo_interval']['max'])}; tREFI {period['tREFI']}; storms ({storms['definition']}, G {storms['G']}, {storms['G_basis']}, {storms['status']}): {storms['count']}, sizes {storms['sizes']}, spacing median {shown(storms['spacing']['median'])} ({storms['spacing_over_tREFI']} x tREFI)")
    for name, item in period["classes"].items():
        lines.append(f"  {name}: ABO steps {dict(Counter(item['abo_steps']).most_common())}; cycle steps over tREFI {dict(Counter(item['cycle_steps_over_tREFI']).most_common(4))}; position in storm {item['position_in_storm']}")
    delay = result["abo_delay"]
    lines.append(f"abo_delay (backoff_end to delay_end, channel): ACTs per episode {delay['acts']}; elapsed median {shown(delay['elapsed']['median'])} [{shown(delay['elapsed']['min'])}, {shown(delay['elapsed']['max'])}]; right-censored {delay['excluded']['right_censored']}")
    found = result["storms"]
    lines.append(f"Storms (rule:analysis.abo_storm v{found['definition']['version']}, G {found['G']}, {found['G_basis']}): {found['status']}; {len(found['storms'])} storms, segmentation unchanged for G in [{found['stable_range'][0]}, {shown(found['stable_range'][1])}]; separating G ranges {found['separating_ranges'] or 'none'}; right-censored {found['excluded']['right_censored']}")
    work = result["mitigation_work"]
    stimulus = work["stimulus"]
    lines.append("Stimulus rows per bank (address mapping): " + ("; ".join(f"{bank} N_stim {v['N_stim']}, fixed rotation {v['fixed_rotation']}, accesses per row {v['accesses_per_row']}" for bank, v in stimulus["value"]["banks"].items()) if stimulus["status"] == "observed" else f"{stimulus['status']} ({stimulus['reason']})"))
    contained = work["act_row_containment"]
    lines.append("ACT-row containment in that bank (native trace): " + (f"{contained['value']['trace_distinct_rows']} distinct rows, contained in the stimulus rows: {contained['value']['contained']}; ACTs to other rows {contained['value']['foreign_acts']}; stimulus rows without an ACT {contained['value']['stimulus_rows_without_act'] or 'none'}" if contained["status"] == "observed" else f"{contained['status']} ({contained['reason']})"))
    ordered = work["ordered_input"]
    lines.append("Ordered ACT input to that bank: " + (f"window {ordered['value']['window']}, {ordered['value']['acts']} ACTs, order {ordered['value'].get('order')}, cyclic {ordered['value'].get('cyclic')}, deviations {ordered['value'].get('deviations')}, ACTs to other rows {ordered['value'].get('foreign_acts')}" if ordered["value"] else f"{ordered['status']} ({ordered['reason']})"))
    exclusive = work["bank_exclusivity"]
    lines.append(f"Bank exclusivity (workload level): {exclusive['status']}" + (f"; other stimuli's accesses to the bank {exclusive['other_stimulus_accesses']}" if "other_stimulus_accesses" in exclusive else "")
                 + (f"; exclusive {exclusive['value']['exclusive']}" if exclusive["value"] else f" ({exclusive['reason']})"))
    storm = work["per_storm"]
    if storm["status"] == "observed":
        keys = ("abo_count", "N_cross", "N_tgt", "M_ops", "M_rep", "below_threshold")
        lines.append(f"Per complete storm in bank {storm['bank']} (N_stim {storm['N_stim']}, threshold {storm['threshold']}), value: number of storms: " + "; ".join(f"{key} " + str(dict(Counter(row[key] for row in storm["value"]).most_common())) for key in keys)
                     + "; RFMab per rank " + str(dict(Counter(tuple(sorted(row["rfmab_per_rank"].items())) for row in storm["value"]).most_common())))
    else:
        lines.append(f"Per complete storm: {storm['status']} ({storm['reason']})")
    rc = result["recovery_classification"]
    lines.append(f"Recovery latency of clean episodes per pair (no REFab or other RFMab busy inside [back-off start, end) in scope), clean count and median [min, max]; excluded {rc['excluded']}: "
                 + "; ".join(f"{end} ({d['scope']}) {d['clean']}: {shown(d['latency']['median'])} [{shown(d['latency']['min'])}, {shown(d['latency']['max'])}]" for end, d in rc["pairs"].items()))
    offsets = result["rank_offsets"]
    lines.append("Inter-rank offsets (cycles: episodes): " + "; ".join(f"{name} {key} {item['values']}" for name in ("first_rfmab", "first_recovery_prea") for key, item in offsets[name].items()))
    lines.append("REFab offset between ranks: " + "; ".join(f"{key} median {shown(d['median'])} [{shown(d['min'])}, {shown(d['max'])}], n {d['count']}" for key, d in result["refab_rank_offset"].items()))
    lines.append("Alert minus the rank's last REFab: " + "; ".join(f"rank {rank} median {shown(d['median'])} [{shown(d['min'])}, {shown(d['max'])}]" for rank, d in result["refresh_phase"]["per_rank"].items()))
    collision = result["refresh_collision"]
    lines.append(f"Refresh collision: " + (f"W {collision['W']}: " + "; ".join(f"rank {rank} issue inside {v['issue_inside']['numerator']}/{v['issue_inside']['denominator']}, busy overlap {v['busy_overlap']['numerator']}/{v['busy_overlap']['denominator']}" for rank, v in collision["value"].items()) + f"; excluded {collision['excluded']}" if collision["status"] == "observed" else f"{collision['status']} ({collision['reason']})"))
    return "\n".join(lines) + "\n"


def alignment_text(result):
    d = result["difference_b_minus_a"]
    return (f"Aligned {result['aligned']} {result['core']} requests by stimulus ({result['mapping']}). Latency difference B minus A, core cycles: "
            f"min {d['min']}, p01 {d['p01']}, median {d['median']}, mean {d['mean']:.2f}, p99 {d['p99']}, max {d['max']}; zero {d['zero']}, positive {d['positive']}, negative {d['negative']}\n")


def tail_text(result):
    core_ps = result["core_tck_ps"]
    lines = [f"Requests above the base maximum ({result['base_max_latency']} core cycles, {result['base_max_latency'] * core_ps / 1000:.1f} ns): {len(result['rows'])}; relation {result['relation']} ({result['label']})",
             "  By the most refresh-affected overlapped class: " + "; ".join(f"{name} {d['count']} (latency ns median {shown(d['median'] and d['median'] * core_ps / 1000, '.1f')}, max {shown(d['max'] and d['max'] * core_ps / 1000, '.1f')}; overlapped episodes {d['overlapped_episodes']})" for name, d in result["by_class"].items()),
             "  latency ns | base latency ns | ABO | class | alert to delay end"]
    lines += [f"  {r['latency'] * core_ps / 1000:.1f} | {r['base_latency'] * core_ps / 1000:.1f} | {r['abo'] or '-'} | {r['class'] or '-'} | {r['alert_to_delay_end'] or '-'}" for r in result["rows"]]
    return "\n".join(lines) + "\n"
