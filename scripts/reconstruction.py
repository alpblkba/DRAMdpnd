"""Recovery episodes recomputed from native evidence for a view model (docs/contracts/view-model.md, "Reconstructed episodes").

A capsule seals the classification of its episodes and not the episodes themselves. This module recomputes a few of them with the existing analysis, when the run's native evidence verifies and every definition is the one the capsule recorded.
"""
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import evidence
from evidence import EvidenceError

EPISODE_TYPE = "abo_recovery"
CLASSIFICATION = "recovery_classification.derived_end"
PER_GROUP = 3
COMMAND_LIMIT = 100
PROVENANCE = {"provenance": "reconstructed_native"}
RULE = (f"For each run, the first {PER_GROUP} episodes by index that the stored result {CLASSIFICATION} lists as clean, and the first {PER_GROUP} by index that it covers and does not list as clean. "
        "It covers complete episodes with an unambiguous start of the back-off. No latency and no other result enters the choice.")
ADDRESS_LEVELS = ["channel", "rank", "bank group", "bank", "row", "column"]
TERMS = ["recovery_episode", "alert", "back_off", "maintenance_operation", "prea", "rfmab", "refresh", "trfm", "activation", "rank", "channel", "controller_cycle"]
CHANNEL = "channel"


def differing_definitions(manifest, current):
    """The definitions that are not the ones the capsule recorded; one difference is enough to show no reconstruction."""
    recorded = manifest["definitions"]["components"]
    return sorted(name for name in recorded if current.get(name) != recorded[name])


def state_of(run_id, native_verification, differing):
    if native_verification.get(run_id) != "verified":
        return "data_unavailable"
    return "definition_mismatch" if differing else "available"


def applies(outputs):
    """Whether every run holds the stored classification that the choice needs."""
    return all(CLASSIFICATION in entry and entry[CLASSIFICATION]["output"]["status"] == "observed" for entry in outputs.values())


def choose(clean, covered):
    """RULE: (group, index) of the chosen episodes, clean ones first."""
    listed = set(clean)
    return [("clean", index) for index in sorted(clean)[:PER_GROUP]] + [("not_clean", index) for index in sorted(set(covered) - listed)[:PER_GROUP]]


def episode(run_id, index, group, record, commands, timing):
    """One episode with its boundaries, the overlapping busy intervals and the commands from the alert to the last boundary."""
    from episodes import BOUNDARIES
    rank_lane = lambda rank: f"rank {rank}"
    begin, end = record["start"], max(record["delay_end"], record["derived_end"])
    inside = [command for command in commands if begin <= command["cycle"] <= end]
    row_id = lambda command: f"line-{command['source_line']}"
    at = {(command["command"], command["cycle"]): row_id(command) for command in inside}
    last = {}
    for cycle, rank in sorted(record["rfm_issues"]):
        last[rank] = cycle

    # Each boundary: name, lane, cycle, the command it is linked to and how. The relation and its wording come from the episode definition.
    found = [("alert", CHANNEL, begin, None, None), ("backoff_start", CHANNEL, record["backoff_start"], ("PREA", record["backoff_start"]), "issue"), ("recovery_start", CHANNEL, record["recovery_start"], None, None)]
    found += [("rfm_issue", rank_lane(rank), cycle, ("RFMab", cycle), "issue") for cycle, rank in record["rfm_issues"]]
    found.append(("backoff_end", CHANNEL, record["backoff_end"], ("RFMab", record["backoff_end"]), "same_cycle"))
    found += [("derived_end_rank", rank_lane(rank), cycle, ("RFMab", last[rank]), "computed_from") for rank, cycle in record["derived_end_rank"].items()]
    found.append(("derived_end", CHANNEL, record["derived_end"], ("RFMab", record["last_rfm"]), "computed_from"))
    found.append(("delay_end", CHANNEL, record["delay_end"], *((("ACT", record["delay_end"]), "same_cycle") if record["delay_end_act_rank"] is not None else (None, None))))
    boundaries = []
    for name, lane, cycle, command, link in sorted(found, key=lambda item: item[2]):
        relation, _, text = BOUNDARIES[name].partition(": ")
        boundaries.append({"id": f"boundary-{len(boundaries) + 1}", "boundary": name, "relation": relation, "provisional": "provisional" in text, "text": text, "lane": lane, "cycle": cycle, "command": at[command] if command else None, "command_link": link} | PROVENANCE)

    own, overlaps = {(cycle, rank) for cycle, rank in record["rfm_issues"]}, []
    for command in commands:
        kind, length = {"REFab": ("refab_busy", timing["tRFC"]["cycles"]), "RFMab": ("other_rfmab_busy", timing["tRFM"]["cycles"])}.get(command["command"], (None, 0))
        rank, cycle = command["address"][1], command["cycle"]
        if kind and (cycle, rank) not in own and cycle <= end and cycle + length > begin:
            overlaps.append({"id": f"overlap-{len(overlaps) + 1}", "kind": kind, "relation": "associated", "lane": rank_lane(rank), "start": cycle, "end": cycle + length, "command": row_id(command) if cycle >= begin else None} | PROVENANCE)

    # The table is bounded; a linked command is never the one left out.
    linked = {item["command"] for item in boundaries + overlaps}
    room = max(0, COMMAND_LIMIT - len(linked - {None}))
    kept = {row_id(command) for command in [command for command in inside if row_id(command) not in linked][:room]} | linked
    rows = [{"id": row_id(command), "cycle": command["cycle"], "command": command["command"], "lane": rank_lane(command["address"][1]), "address": ["all" if level == -1 else str(level) for level in command["address"]], "source_file": command["source"], "source_line": command["source_line"]} | PROVENANCE
            for command in inside if row_id(command) in kept]
    lanes = [{"id": CHANNEL, "name": "Whole channel"}, *({"id": rank_lane(rank), "name": f"Rank {rank}"} for rank in sorted({command["address"][1] for command in commands}))]
    return {"id": f"{run_id}:{index}", "index": index, "group": group, "start": begin, "end": end, "lanes": lanes, "boundaries": boundaries, "overlaps": overlaps, "commands": {"total": len(inside), "rows": rows}} | PROVENANCE


def recompute(run_id, clean, cache):
    """The chosen episodes of one run and the durations behind their derived ends and busy intervals. The recomputed classification must equal the stored one."""
    import abo_analysis
    import episodes
    evidence.CACHE["enabled"], evidence.EVENT_CACHE = cache
    run = evidence.run_path(run_id)
    result = episodes.run_abo_recovery(run)
    if "episode_records" not in result:
        raise EvidenceError(f"{run_id}: the episodes cannot be recomputed: {result[EPISODE_TYPE]['reason']}")
    records, timing, commands = result["episode_records"], result["timing"], list(evidence.text_events(run, "wmb"))
    again = abo_analysis.recovery_classification(records, commands, timing)["pairs"]["derived_end"]["abos"]
    if again != clean:
        raise EvidenceError(f"{run_id}: the recomputed classification differs from the stored result {CLASSIFICATION}")
    covered = [index for index, item in enumerate(records) if abo_analysis.complete(item) and item["backoff_start"] is not None and not item["backoff_start_ambiguous"]]
    durations = [{"name": name, "cycles": timing[name]["cycles"], "evidence_class": timing[name]["evidence_class"], "source": timing[name]["source"]} for name in ("tRFC", "tRFM")]
    return durations, [episode(run_id, index, group, records[index], commands, timing) for group, index in choose(clean, covered)]


def section(manifest, native_verification, outputs, current):
    """The reconstructed episodes of every run, or None for a capsule without the stored classification that the choice needs."""
    import episodes
    runs = [run["run_id"] for run in manifest["runs"]]
    if not applies(outputs):
        return None
    differing = differing_definitions(manifest, current)
    states = {run: state_of(run, native_verification, differing) for run in runs}
    ready, found = [run for run in runs if states[run] == "available"], {}
    if ready:
        # One process per run, because each parses its whole trace. A new process does not inherit the cache settings, so they travel with the call.
        cache = (evidence.CACHE["enabled"], Path(evidence.EVENT_CACHE))
        with ProcessPoolExecutor(min(len(ready), 4), mp_context=multiprocessing.get_context("spawn")) as pool:
            found = dict(zip(ready, pool.map(recompute, ready, [outputs[run][CLASSIFICATION]["output"]["value"]["abos"] for run in ready], [cache] * len(ready))))
    return {"episode_type": EPISODE_TYPE, "version": episodes.EPISODES[EPISODE_TYPE]["version"], "classification": CLASSIFICATION, "rule": RULE, "per_group": PER_GROUP, "address_levels": ADDRESS_LEVELS, "terms": TERMS,
            "runs": [{"run_id": run["run_id"], "configuration": run["experiment"]["configuration"], "state": states[run["run_id"]], "differing_definitions": differing if states[run["run_id"]] == "definition_mismatch" else [],
                      "durations": found.get(run["run_id"], ([], []))[0], "episodes": found.get(run["run_id"], ([], []))[1]} for run in manifest["runs"]]} | PROVENANCE


def binding_problems(section_, manifest, native_verification, outputs, current):
    """Every place where the section differs from the capsule's stored classification or from the native trace lines it cites."""
    out, differing = [], differing_definitions(manifest, current)
    if [run["run_id"] for run in section_["runs"]] != [run["run_id"] for run in manifest["runs"]]:
        return ["the reconstructed runs differ from the capsule"]
    for row in section_["runs"]:
        run_id = row["run_id"]
        if row["state"] != state_of(run_id, native_verification, differing) or row["differing_definitions"] != (differing if row["state"] == "definition_mismatch" else []):
            out.append(f"episodes of {run_id}: the state does not follow from the native verification and the definitions")
        if row["state"] != "available":
            continue
        clean = outputs[run_id][CLASSIFICATION]["output"]["value"]["abos"]
        if [item["index"] for item in row["episodes"] if item["group"] == "clean"] != sorted(clean)[:PER_GROUP] or any(item["index"] in clean for item in row["episodes"] if item["group"] != "clean"):
            out.append(f"episodes of {run_id}: the choice does not follow from the stored classification")
        cited = {}
        for item in row["episodes"]:
            for command in item["commands"]["rows"]:
                cited.setdefault(command["source_file"], {})[command["source_line"]] = [str(command["cycle"]), command["command"], *("-1" if level == "all" else level for level in command["address"])]
        for name, lines in cited.items():
            with evidence.safe_file(evidence.run_path(run_id), name).open(encoding="utf-8") as trace:
                native = {number: [part.strip() for part in line.split(",")][:2 + len(ADDRESS_LEVELS)] for number, line in zip(range(1, max(lines) + 1), trace) if number in lines}
            out += [f"episodes of {run_id}: line {number} of {name} differs from the native trace" for number, stated in lines.items() if native.get(number) != stated]
    return out
