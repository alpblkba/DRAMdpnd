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

# prac_dram_controller.cpp:169-175: the PREAs are enqueued once next_recovery_cycle - m_clk <= nRP + 5.
SETUP_SLACK = episodes.RECOVERY_SETUP_SLACK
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
CLASSES = ("in_progress_at_start", "issued_during_recovery", "issued_before_mechanism_end")


def load(run):
    """Episodes, commands and timing of a recorded PRACLeak run with PRAC debug output."""
    record = episodes.run_abo_recovery(run)
    if "episode_records" not in record:
        raise EvidenceError(record["abo_recovery"]["reason"])
    commands = list(evidence.text_events(run, "wmb"))
    return record["episode_records"], commands, record["timing"]


def complete(episode):
    """An episode every analysis here can use: not censored, with its recovery start, both ends and its RFMab issues."""
    return episode.get("censoring") == "none" and all(episode.get(key) is not None for key in ("recovery_start", "backoff_end", "derived_end", "mechanism_end")) and bool(episode.get("rfm_issues"))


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
                         "alert_to_derived_end": episode["derived_end"] - episode["start"], "alert_to_mechanism_end": episode["mechanism_end"] - episode["start"]})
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
        rows.append({"abo": index, "gap": max(last.values()) - min(last.values()), "first_rank": min(last, key=last.get), "delay_end_act_rank": episode["delay_end_act_rank"], "mechanism_minus_derived": episode["mechanism_end"] - episode["derived_end"]})
    return {"gap": dict(Counter(row["gap"] for row in rows).most_common()), "mechanism_minus_derived": dict(Counter(row["mechanism_minus_derived"] for row in rows).most_common()),
            "mechanism_first_and_act_on_first_rank": sum(1 for row in rows if row["mechanism_minus_derived"] < 0 and row["delay_end_act_rank"] == row["first_rank"]),
            "mechanism_first": sum(1 for row in rows if row["mechanism_minus_derived"] < 0), "rows": rows, "excluded": {"incomplete": sum(1 for e in records if not complete(e))}}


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
    start, last, end = episode["recovery_start"], episode["backoff_end"], episode["mechanism_end"]
    issues = [cycle for cycles in refab.values() for cycle in cycles]
    flags = {
        "in_progress_at_start": any(cycle < start < cycle + trfc for cycle in issues),
        "issued_during_recovery": any(start <= cycle <= last for cycle in issues),
        "issued_before_mechanism_end": any(last < cycle <= end for cycle in issues),
    }
    return "+".join(name for name in CLASSES if flags[name]) or "none"


distribution = measures.distribution


def refresh_classes(records, commands, timing):
    """Episodes per refresh class, with alert_to_recovery_end and recovery latency per class (controller cycles)."""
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
        for label, start in (("alert_to_recovery_end", "start"), ("recovery_latency", "backoff_start")):
            for end in ("derived_end", "mechanism_end"):
                out[name][f"{label}.{end}"] = distribution([e[end] - e[start] for _, e, _ in items if complete(e) and e[start] is not None and not (start == "backoff_start" and e.get("backoff_start_ambiguous"))])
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


def periodicity(records, classes, trefi):
    """Spacing of the episodes in each refresh class, in ABOs and in controller cycles, next to nREFI and the ABO interval."""
    alerts = [episode["start"] for episode in records]
    intervals = [b - a for a, b in zip(alerts, alerts[1:])]
    # A storm is a run of ABOs whose alerts are less than tREFI apart (descriptive grouping, not a mechanism).
    starts = [0] + [i + 1 for i, gap in enumerate(intervals) if gap >= trefi]
    sizes = [b - a for a, b in zip(starts, starts[1:] + [len(alerts)])]
    spacing = [alerts[b] - alerts[a] for a, b in zip(starts, starts[1:])]
    storm_of = {abo: n for n, (a, size) in enumerate(zip(starts, sizes)) for abo in range(a, a + size)}
    out = {"abo_interval": distribution(intervals), "tREFI": trefi, "storms": {"count": len(starts), "sizes": dict(Counter(sizes).most_common()), "spacing": distribution(spacing), "spacing_over_tREFI": dict(Counter(round(x / trefi, 2) for x in spacing).most_common(5))}, "classes": {}}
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
    records, commands, timing = load(run_events)
    transfer = transfer_check(run_events, run_abo) if run_events != run_abo else {"command_records": "same run", "provenance": "same run", "transparency": None}
    refab = by_rank(commands, "REFab")
    limit = max(record[1] for record in alignment["records_a"].values())
    # An incomplete episode has no end; its span reaches past every request, and a request touching it is inconclusive.
    spans = [(e["start"], max(e["derived_end"], e["mechanism_end"]) if complete(e) else float("inf")) for e in records]
    rows = []
    for address, (arrive, latency, _) in sorted(alignment["records_b"].items(), key=lambda item: -item[1][1]):
        if latency <= limit:
            continue
        begin = latency_log.memory_cycle(arrive - latency, log["frontend_clock_ratio"], log["memory_clock_ratio"])
        end = latency_log.memory_cycle(arrive, log["frontend_clock_ratio"], log["memory_clock_ratio"])
        hits = overlapping(spans, begin, end)
        rows.append({"address": address, "latency": latency, "base_latency": alignment["records_a"][address][1], "lifetime": [begin, end],
                     "abo": hits, "class": [refresh_class(records[j], refab, timing["tRFC"]["cycles"]) for j in hits],
                     "alert_to_mechanism_end": [records[j]["mechanism_end"] - records[j]["start"] if complete(records[j]) else None for j in hits]})
    core_ps = timing["tRFC"]["inputs"]["tCK_ps"] * log["memory_clock_ratio"] / log["frontend_clock_ratio"]
    groups = {}
    for row in rows:
        groups.setdefault(tail_group(row["class"]), []).append(row)
    by_class = {name: distribution([r["latency"] for r in items]) | {"overlapped_episodes": dict(Counter(len(r["abo"]) for r in items))} for name, items in groups.items()}
    return {"relation": "associated", "label": "lifetime overlaps the ABO episode [alert, later end]", "episode_transfer": transfer, "base_max_latency": limit, "core_tck_ps": core_ps, "by_class": by_class, "rows": rows}


# Default precedence for a request that touches several classes, open for review: a REFab issued during the recovery or in progress at its start can delay recovery commands; one issued before the mechanism end only moves that end.
TAIL_PRECEDENCE = ("issued_during_recovery", "in_progress_at_start", "issued_before_mechanism_end", "none")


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


def summary(run):
    """The ABO analyses of one run, as data."""
    records, commands, timing = load(run)
    classes = refresh_classes(records, commands, timing)
    return {"run_id": run.name, "episodes": len(records), "timing": {k: timing[k]["cycles"] for k in ("tRP", "tRFC", "tRFM", "tREFI")},
            "late_prea": late_prea(records, timing["tRP"]["cycles"]), "rank_gaps": rank_gaps(records), "refresh_classes": classes,
            "conditional_queue_accounting": account(records, commands, timing), "periodicity": periodicity(records, classes, timing["tREFI"]["cycles"])}


def text(result):
    """Plain-text rendering of summary(); offsets are controller cycles relative to the recovery start."""
    late = result["late_prea"]
    lines = [f"ABO analysis of {result['run_id']}: {result['episodes']} episodes; timing (controller cycles) " + ", ".join(f"{k} {v}" for k, v in result["timing"].items()),
             f"Late recovery PREA: {late['late_recovery_prea']} in {late['episodes_with_late_prea']} ABOs; PREA records between alert and recovery start: {late['prea_records_alert_to_recovery_start']}",
             "  ABO | alert | recovery start | recovery PREA per rank | other PREA | RFMab (rank) | alert to derived end / mechanism end"]
    lines += [f"  {r['abo']} | {r['alert']} | {r['recovery_start']} | " + ", ".join(f"r{k} {v:+d}" for k, v in r["prea"].items()) + f" | {r['other_prea'] or '-'} | " + ", ".join(f"{c:+d} ({k})" for c, k in r["rfmab"]) + f" | {r['alert_to_derived_end']} / {r['alert_to_mechanism_end']}" for r in late["rows"]]
    gaps = result["rank_gaps"]
    lines.append(f"Rank gap between last RFMab issues: {gaps['gap']}; mechanism minus derived end: {gaps['mechanism_minus_derived']}; mechanism end first in {gaps['mechanism_first']} episodes, {gaps['mechanism_first_and_act_on_first_rank']} of them with the DELAY-ending ACT on the rank whose RFMab came first")
    acc = result["conditional_queue_accounting"]
    lines.append(f"Conditional queue accounting (derived from observed REFab, RFMab, PREA and recovery-start cycles): {acc['exact']} of {acc['commands']} recovery commands at the predicted cycle; {acc['statement']}")
    lines.extend(f"  ABO {r['abo']} {r['command']} rank {r['rank']}: observed {r['observed']}, predicted {r['predicted']}; " + "; ".join(r["steps"]) for r in acc["rows"] if not r["exact"])
    lines.append("REFab classes ([issue, issue + tRFC)); distributions in controller cycles as median [min, max]:")
    for name, item in result["refresh_classes"].items():
        dist = "; ".join(f"{key} {shown(v['median'])} [{shown(v['min'])}, {shown(v['max'])}]" for key, v in item.items() if "." in key)
        lines.append(f"  {name}: {item['count']} episodes (prior RFMab in progress at start: {item['prior_rfmab_in_progress_at_start']}); {dist}")
    period = result["periodicity"]
    storms = period["storms"]
    lines.append(f"ABO interval: median {shown(period['abo_interval']['median'])}, max {shown(period['abo_interval']['max'])}; tREFI {period['tREFI']}; storms (alerts less than tREFI apart): {storms['count']}, sizes {storms['sizes']}, spacing median {shown(storms['spacing']['median'])} ({storms['spacing_over_tREFI']} x tREFI)")
    for name, item in period["classes"].items():
        lines.append(f"  {name}: ABO steps {dict(Counter(item['abo_steps']).most_common())}; cycle steps over tREFI {dict(Counter(item['cycle_steps_over_tREFI']).most_common(4))}; position in storm {item['position_in_storm']}")
    return "\n".join(lines) + "\n"


def alignment_text(result):
    d = result["difference_b_minus_a"]
    return (f"Aligned {result['aligned']} {result['core']} requests by stimulus ({result['mapping']}). Latency difference B minus A, core cycles: "
            f"min {d['min']}, p01 {d['p01']}, median {d['median']}, mean {d['mean']:.2f}, p99 {d['p99']}, max {d['max']}; zero {d['zero']}, positive {d['positive']}, negative {d['negative']}\n")


def tail_text(result):
    core_ps = result["core_tck_ps"]
    lines = [f"Requests above the base maximum ({result['base_max_latency']} core cycles, {result['base_max_latency'] * core_ps / 1000:.1f} ns): {len(result['rows'])}; relation {result['relation']} ({result['label']})",
             "  By the most refresh-affected overlapped class: " + "; ".join(f"{name} {d['count']} (latency ns median {shown(d['median'] and d['median'] * core_ps / 1000, '.1f')}, max {shown(d['max'] and d['max'] * core_ps / 1000, '.1f')}; overlapped episodes {d['overlapped_episodes']})" for name, d in result["by_class"].items()),
             "  latency ns | base latency ns | ABO | class | alert to mechanism end"]
    lines += [f"  {r['latency'] * core_ps / 1000:.1f} | {r['base_latency'] * core_ps / 1000:.1f} | {r['abo'] or '-'} | {r['class'] or '-'} | {r['alert_to_mechanism_end'] or '-'}" for r in result["rows"]]
    return "\n".join(lines) + "\n"
