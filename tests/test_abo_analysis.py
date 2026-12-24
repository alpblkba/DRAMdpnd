import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import abo_analysis  # noqa: E402

E_RUN = ROOT / "runs/wmb/20261210T014625Z-41cf6d"
Z_RUN = ROOT / "runs/wmb/20261210T014412Z-37c34b"
A_RUN = ROOT / "runs/wmb/20261210T014452Z-7de3f9"


def timing(trefi=10 ** 9):
    return {"tRP": {"cycles": 58}, "tRFC": {"cycles": 471}, "tRFM": {"cycles": 560}, "tREFI": {"cycles": trefi}}


def command(cycle, name, rank):
    return {"cycle": cycle, "command": name, "address": (0, rank, -1, -1, -1, -1)}


def episode(prea, rfm, start=1000, alert=712, mechanism=None):
    last = max(cycle for cycle, _ in rfm)
    return {"start": alert, "recovery_start": start, "prea_issues": prea, "rfm_issues": rfm, "backoff_start": prea[0][0], "backoff_end": last,
            "derived_end": last + 560, "derived_end_rank": {rank: cycle + 560 for cycle, rank in rfm}, "delay_end": mechanism or last + 559, "delay_end_act_rank": 0, "censoring": "none"}


def open_episode(alert=9000):
    # The shape episodes.abo_recovery leaves for an alert whose recovery never reached DELAY before the run ended.
    return {"start": alert, "recovery_start": alert + 288, "backoff_start": None, "backoff_end": None, "last_rfm": None, "derived_end": None, "derived_end_rank": {}, "delay_end": None, "censoring": "right"}


class AboAnalysisTests(unittest.TestCase):
    def test_normal_queue_order_is_predicted_exactly(self):
        e = episode([[937, 0], [938, 1]], [[1001, 0], [1002, 1]])
        commands = [command(937, "PREA", 0), command(938, "PREA", 1), command(1001, "RFMab", 0), command(1002, "RFMab", 1)]
        result = abo_analysis.account([e], commands, timing())
        self.assertEqual((result["commands"], result["exact"]), (4, 4))
        self.assertEqual(abo_analysis.late_prea([e], 58)["late_recovery_prea"], 0)
        # Audit F04: the result is conditional on observed history and says so.
        self.assertEqual(result["name"], "conditional queue accounting")
        self.assertEqual(result["statement"], abo_analysis.ACCOUNTED)
        self.assertTrue({"REFab issue cycles", "RFMab issue cycles", "recovery PREA issue cycles", "recovery start", "issue cycles of every command", "tRP", "tRFC", "tRFM", "tREFI"} <= set(result["inputs"]))

    def test_pending_refab_blocks_the_prac_head_and_refab_takes_the_slot(self):
        # Refresh enqueued at 900 for both ranks; REFab r0 issues at +1, r1 at +2, so the PREAs wait for tRFC (hand-computed).
        e = episode([[1472, 0], [1473, 1]], [[1530, 0], [1531, 1]])
        commands = [command(1001, "REFab", 0), command(1002, "REFab", 1), command(1472, "PREA", 0), command(1473, "PREA", 1), command(1530, "RFMab", 0), command(1531, "RFMab", 1)]
        result = abo_analysis.account([e], commands, timing(trefi=900))
        self.assertEqual((result["commands"], result["exact"]), (4, 4))
        self.assertIn("REFab pending until +1", result["rows"][0]["steps"])
        self.assertEqual(abo_analysis.refresh_class(e, abo_analysis.by_rank(commands, "REFab"), 471), "issued_during_recovery")
        late = abo_analysis.late_prea([e], 58)
        self.assertEqual((late["late_recovery_prea"], late["episodes_with_late_prea"]), (2, 1))
        commands[-1] = command(1540, "RFMab", 1)
        moved = episode([[1472, 0], [1473, 1]], [[1530, 0], [1540, 1]])
        partial = abo_analysis.account([moved], commands, timing(trefi=900))
        self.assertEqual((partial["exact"], partial["statement"]), (3, "1 of 4 recovery commands are not accounted for by the local issue rules"))

    def test_refresh_class_uses_the_trfc_interval(self):
        e = episode([[937, 0], [938, 1]], [[1001, 0], [1002, 1]])
        self.assertEqual(abo_analysis.refresh_class(e, {0: [600]}, 471), "in_progress_at_start")
        self.assertEqual(abo_analysis.refresh_class(e, {0: [529]}, 471), "none")
        self.assertEqual(abo_analysis.refresh_class(e, {1: [1100]}, 471), "issued_before_delay_end")

    @needs("evidence", E_RUN.is_dir(), "the E1 E_abo_debug run with the 180 s timeout is not present")
    def test_e1_late_prea_table_and_accounting(self):
        # Observation of the E1 run in this environment, kept as a regression value; run E (20261210T014625Z-41cf6d), PRACLeak c4809a8, abo_recovery 0.2.
        result = abo_analysis.summary(E_RUN)
        late = result["late_prea"]
        self.assertEqual((late["late_recovery_prea"], late["episodes_with_late_prea"], late["prea_records_alert_to_recovery_start"]), (18, 12, 720))
        self.assertEqual([row["abo"] for row in late["rows"]], [21, 27, 55, 61, 95, 263, 269, 311, 317, 351, 359, 365])
        self.assertEqual(result["conditional_queue_accounting"]["exact"], result["conditional_queue_accounting"]["commands"])
        self.assertEqual({name: item["count"] for name, item in result["refresh_classes"].items()}, {"issued_before_delay_end": 38, "issued_during_recovery": 15, "none": 315})
        self.assertEqual((result["periodicity"]["storms"]["count"], result["periodicity"]["storms"]["sizes"]), (46, {8: 46}))
        # The periodicity grouping is the abo_storm segmentation at the default G, not a second grouping rule.
        self.assertEqual((result["storms"]["G"], result["storms"]["G_basis"], result["periodicity"]["storms"]["G_basis"]), (6222, "default_tREFI", "default_tREFI"))
        self.assertEqual(result["periodicity"]["storms"]["count"], len(result["storms"]["storms"]))


    @needs("evidence", Z_RUN.is_dir() and A_RUN.is_dir() and E_RUN.is_dir(), "the E1 Z, A and E runs with the 180 s timeout are not present")
    def test_e1_probe_alignment_and_tail(self):
        alignment = abo_analysis.probe_alignment(Z_RUN, A_RUN)
        d = alignment["difference_b_minus_a"]
        self.assertEqual((alignment["aligned"], d["min"], d["median"], d["max"], d["zero"]), (39215, -1571, 0, 6168, 34771))
        with self.assertRaises(abo_analysis.EvidenceError):
            abo_analysis.probe_alignment(Z_RUN, A_RUN, core="aggressor.trace")
        tail = abo_analysis.tail(Z_RUN, A_RUN, E_RUN)
        self.assertEqual((tail["base_max_latency"], len(tail["rows"])), (2444, 340))
        # Regression value of tail definition with full overlap search (F06): the request at 1,105.1 ns overlaps ABOs 20 to 23, and 20 was beyond the earlier three-episode look-back, which gave 32 and 234.
        self.assertEqual({name: item["count"] for name, item in tail["by_class"].items()}, {"issued_during_recovery": 33, "issued_before_delay_end": 74, "none": 233})
        self.assertEqual(max(len(row["abo"]) for row in tail["rows"]), 4)


    @needs("evidence", E_RUN.is_dir(), "the E1 E_abo_debug run is not present")
    def test_e1_summary_is_identical_with_and_without_the_cache(self):
        import json
        saved = abo_analysis.evidence.EVENT_CACHE, dict(abo_analysis.evidence.CACHE)
        with tempfile.TemporaryDirectory() as directory:
            abo_analysis.evidence.EVENT_CACHE = Path(directory)
            try:
                outputs = []
                for enabled in (True, True, False):
                    abo_analysis.evidence.CACHE.update(enabled=enabled, reads=[])
                    outputs.append(json.dumps(abo_analysis.summary(E_RUN), sort_keys=True, default=str))
            finally:
                abo_analysis.evidence.EVENT_CACHE = saved[0]
                abo_analysis.evidence.CACHE.clear(); abo_analysis.evidence.CACHE.update(saved[1])
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], outputs[2])


    def test_censored_episodes_are_excluded_and_counted_by_every_analysis(self):
        # Audit F10: a right-censored episode lacks rfm_issues, prea_issues and both ends.
        complete = episode([[937, 0], [938, 1]], [[1001, 0], [1002, 1]])
        records = [complete, open_episode()]
        commands = [command(937, "PREA", 0), command(938, "PREA", 1), command(1001, "RFMab", 0), command(1002, "RFMab", 1)]
        gaps = abo_analysis.rank_gaps(records)
        self.assertEqual(([row["abo"] for row in gaps["rows"]], gaps["excluded"]), ([0], {"incomplete": 1}))
        self.assertEqual(abo_analysis.refresh_class(records[1], {0: [9100]}, 471), "censored")
        accounted = abo_analysis.account(records, commands, timing())
        self.assertEqual((accounted["commands"], accounted["exact"], accounted["excluded"]), (4, 4, {"incomplete": 1}))
        self.assertEqual(abo_analysis.late_prea(records, 58)["excluded"], {"incomplete": 1})
        classes = abo_analysis.refresh_classes(records, commands, timing())
        self.assertEqual((classes["none"]["abos"], classes["censored"]["abos"]), ([0], [1]))
        self.assertEqual(classes["censored"]["alert_latency.alert_to_derived_end"]["count"], 0)
        self.assertEqual(abo_analysis.tail_group(["censored", "issued_during_recovery"]), "inconclusive")

    def test_rank_keyed_analyses_refuse_more_than_one_channel(self):
        commands = [command(100, "REFab", 0), dict(command(200, "REFab", 0), address=(1, 0, -1, -1, -1, -1))]
        with self.assertRaisesRegex(abo_analysis.EvidenceError, "one channel"):
            abo_analysis.by_rank(commands, "REFab")

    def test_overlap_finds_every_intersecting_episode_with_closed_boundaries(self):
        # Audit F06: five back-to-back recoveries; the old search looked at most three episodes back.
        spans = [(100 * k, 100 * k + 90) for k in range(1, 6)]
        self.assertEqual(abo_analysis.overlapping(spans, 100, 500), [0, 1, 2, 3, 4])
        self.assertEqual(abo_analysis.overlapping(spans, 50, 100), [0])  # ends exactly at the first alert
        self.assertEqual(abo_analysis.overlapping(spans, 190, 195), [0])  # starts exactly at the first episode's end
        self.assertEqual(abo_analysis.overlapping(spans, 191, 199), [])
        self.assertEqual(abo_analysis.overlapping([(0, 1000), (100, 150), (200, 250), (300, 350), (400, 450)], 900, 950), [0])  # a long first episode

    def test_combined_refresh_classes_are_grouped_by_documented_precedence(self):
        self.assertEqual(abo_analysis.tail_group(["in_progress_at_start+issued_during_recovery"]), "issued_during_recovery")
        self.assertEqual(abo_analysis.tail_group(["none", "in_progress_at_start+issued_before_delay_end"]), "in_progress_at_start")
        self.assertEqual(abo_analysis.tail_group(["none", "none"]), "none")
        self.assertEqual(abo_analysis.tail_group([]), "no episode")
        self.assertEqual(abo_analysis.TAIL_PRECEDENCE[-1], "none")

    def test_episode_transfer_needs_identical_records_provenance_and_transparency(self):
        # Audit F05: equal cycle lists with different ranks passed the old cycle-only check.
        import json
        from test_compare import TRACE, make
        moved = [line.replace(", 0, 0, 0, 1, 7,", ", 0, 1, 0, 1, 7,") for line in TRACE]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runs = {name: make(root, name, trace=trace) for name, trace in (("requests", TRACE), ("events", TRACE), ("moved", moved), ("bare", TRACE))}
            for name in ("requests", "events", "moved"):
                metadata = json.loads((runs[name] / "metadata.json").read_text())
                metadata["experiment"] = {"definition_sha256": "d" * 64, "generator_sha256": "e" * 64, "seed": 1}
                (runs[name] / "metadata.json").write_text(json.dumps(metadata))
            cycles = lambda run: [event["cycle"] for event in abo_analysis.evidence.text_events(run, "wmb", cache=False)]
            self.assertEqual(cycles(runs["requests"]), cycles(runs["moved"]))
            check = abo_analysis.transfer_check(runs["events"], runs["requests"])
            self.assertEqual((check["command_records"], check["provenance"], check["transparency"]["command_alignment"]), ("identical", "identical", "identical"))
            with self.assertRaisesRegex(abo_analysis.EvidenceError, "command records differ"):
                abo_analysis.transfer_check(runs["moved"], runs["requests"])
            with self.assertRaisesRegex(abo_analysis.EvidenceError, "experiment provenance"):
                abo_analysis.transfer_check(runs["bare"], runs["requests"])


if __name__ == "__main__":
    unittest.main()


def mitigation(cycle, bank, row, count, kind="mitigation_target"):
    return {"event": kind, "cycle": cycle, "bank": bank, "row": row, "count": count}


class MitigationRecoveryRefreshMeasures(unittest.TestCase):
    """Hand-computed fixtures for the storm, mitigation-work, recovery-duration and refresh-collision measures (controller cycles)."""

    def alerts(self, cycles):
        return [dict(episode([[c + 225, 0], [c + 226, 1]], [[c + 289, 0], [c + 290, 1]], start=c + 288, alert=c), delay_end=c + 900) for c in cycles]

    def test_storms_report_their_stable_range_censoring_and_separation(self):
        records = self.alerts([0, 1000, 2000, 50000, 51000])
        found = abo_analysis.storms(records, 6222, 100000)
        self.assertEqual([s["abos"] for s in found["storms"]], [[0, 1, 2], [3, 4]])
        self.assertEqual((found["status"], found["stable_range"], found["excluded"]), ("observed", [1001, 48000], {"right_censored": 0}))
        # A gap equal to G starts a new storm; a storm whose last alert lies less than G before the end is right-censored.
        edge = abo_analysis.storms(self.alerts([0, 6222]), 6222, 6222 + 6221)
        self.assertEqual(([s["abos"] for s in edge["storms"]], [s["censoring"] for s in edge["storms"]]), ([[0], [1]], ["none", "right"]))
        records[4] = open_episode(51000)
        self.assertEqual(abo_analysis.storms(records, 6222, 100000)["storms"][1]["censoring"], "right")
        # Within-storm gaps of 3000 and a between-storm gap of 7000: no G has a factor of four of margin.
        self.assertEqual(abo_analysis.storms(self.alerts([0, 3000, 10000]), 6222, 100000)["status"], "inconclusive")
        # Gaps 3000, 7000 and 50000: G = 6222 is not separated, while every G from 7001 to 50000 would be.
        other = abo_analysis.storms(self.alerts([0, 3000, 10000, 60000]), 6222, 200000)
        self.assertEqual((other["status"], other["separating_ranges"]), ("inconclusive", [[7001, 50000]]))
        self.assertEqual(abo_analysis.storms(self.alerts([0, 3000, 10000, 60000]), 7001, 200000)["status"], "observed")
        self.assertEqual((found["G_basis"], abo_analysis.storms(records, 6222, 100000, "default_tREFI")["G_basis"]), ("explicit", "default_tREFI"))
        # periodicity groups by the segmentation it is given: with G = 60000 the five alerts form one storm.
        wide = abo_analysis.periodicity(records, {}, 6222, abo_analysis.storms(records, 60000, 200000))["storms"]
        self.assertEqual((wide["count"], wide["sizes"], wide["G"], wide["G_basis"]), (1, {5: 1}, 60000, "explicit"))
        for bad in (0, -1, 6222.0):
            with self.assertRaises(ValueError):
                abo_analysis.storms(records, bad, 100000)
        # Every ABO its own storm, or one storm for the whole run, has no gap on one side and separates nothing.
        self.assertEqual(abo_analysis.storms(self.alerts([0, 50000]), 6222, 200000)["status"], "inconclusive")

    def test_the_mapper_slices_channel_bank_bank_group_rank_column_and_row(self):
        org = abo_analysis.MAPPED_ORG["DDR5_16Gb_x8"]
        address = lambda row, low: ((row << 12) | low) << 6  # experiments/e1/gen_traces.py
        self.assertEqual(abo_analysis.rocorabach(address(100, 0), org, 1, 2), {"channel": 0, "bank": 0, "bankgroup": 0, "rank": 0, "column": 0, "row": 100})
        # low = 0b1_010_10: bank 2, bank group 2, rank 1 (two bank bits, three bank-group bits, one rank bit).
        self.assertEqual(abo_analysis.rocorabach(address(7, 0b101010), org, 1, 2), {"channel": 0, "bank": 2, "bankgroup": 2, "rank": 1, "column": 0, "row": 7})

    def test_stimulus_rows_come_from_the_trace_through_the_mapping(self):
        run = Path(tempfile.mkdtemp())
        address = lambda row: (row << 12) << 6
        (run / "aggressor.trace").write_text("".join(f"0 {address(r)}\n" for r in (5, 9, 13, 5, 9, 13, 5)))
        (run / "broken.trace").write_text("".join(f"0 {address(r)}\n" for r in (5, 9, 5, 13)))
        (run / "store.trace").write_text(f"0 {address(5)} {address(6)}\n")
        config = {"Frontend/impl": "BHO3", "MemorySystem/impl": "BHDRAMSystem", "MemorySystem/DRAM/impl": "DDR5-VRR", "MemorySystem/AddrMapper/impl": "RoCoRaBaCh", "Frontend/Translation/impl": "NoTranslation", "MemorySystem/DRAM/org/preset": "DDR5_16Gb_x8",
                  "MemorySystem/DRAM/org/rank": "2", "Frontend/no_wait_traces/[0]": "./aggressor.trace", "Frontend/no_wait_traces/[1]": "./broken.trace", "Frontend/no_wait_traces/[2]": "./store.trace"}
        revision = "c4809a89299f47d7f02b7f922453cd8f7647e479"
        found = abo_analysis.stimulus_rows(run, config, "aggressor.trace", revision)
        self.assertEqual(found["value"]["banks"], {"0/0": {"N_stim": 3, "rows": [5, 9, 13], "accesses": 7, "fixed_rotation": True, "accesses_per_row": [2, 3]}})
        self.assertFalse(abo_analysis.stimulus_rows(run, config, "broken.trace", revision)["value"]["banks"]["0/0"]["fixed_rotation"])
        self.assertEqual(abo_analysis.stimulus_rows(run, config, "probe.trace", revision)["status"], "not_modeled")
        self.assertIn("store addresses", abo_analysis.stimulus_rows(run, config, "store.trace", revision)["reason"])
        trace = abo_analysis.act_rows([{"command": "ACT", "address": (0, 1, 2, 3, 40, 0)}, {"command": "ACT", "address": (0, 0, 0, 0, 5, 0)}, {"command": "PREA", "address": (0, 0, -1, -1, -1, -1)}], 8, 4)
        self.assertEqual({bank: dict(rows) for bank, rows in trace.items()}, {"0/43": {40: 1}, "0/0": {5: 1}})
        # Applicability: each condition the adapter rests on, when it does not hold, leaves N_stim not_modeled with that condition as the reason.
        for change, reason in ((dict(config, **{"MemorySystem/AddrMapper/impl": "RoBaRaCoCh"}), "MemorySystem/AddrMapper/impl"), (dict(config, **{"Frontend/impl": "SimpleO3"}), "Frontend/impl"),
                               (dict(config, **{"MemorySystem/impl": "GenericDRAM"}), "MemorySystem/impl"), (dict(config, **{"MemorySystem/DRAM/org/channel_width": "64"}), "org/channel_width"),
                               (dict(config, **{"MemorySystem/DRAM/org/bankgroup": "4"}), "org/bankgroup"), (dict(config, **{"MemorySystem/AddrMapper/clamp": "1"}), "AddrMapper/clamp"),
                               (dict(config, **{"MemorySystem/DRAM/org/rank": "3"}), "rank count"), (dict(config, **{"MemorySystem/DRAM/org/preset": "DDR5_8Gb_x8"}), "preset")):
            result = abo_analysis.stimulus_rows(run, change, "aggressor.trace", revision)
            self.assertEqual(result["status"], "not_modeled", reason)
            self.assertIn(reason, result["reason"])
        self.assertIn("source revision", abo_analysis.stimulus_rows(run, config, "aggressor.trace", "8d8d5e8")["reason"])

    def test_bank_exclusivity_comes_from_the_other_stimuli_and_stays_unknown_without_them(self):
        run = Path(tempfile.mkdtemp())
        address = lambda row, low=0: ((row << 12) | low) << 6
        (run / "aggressor.trace").write_text(f"0 {address(5)}\n")
        (run / "other.trace").write_text(f"0 {address(7, 18)}\n0 {address(8, 18)} {address(9)}\n")  # the store address of line 2 falls in bank 0/0
        (run / "apart.trace").write_text(f"0 {address(7, 18)}\n")
        config = {"Frontend/impl": "BHO3", "MemorySystem/DRAM/org/preset": "DDR5_16Gb_x8", "MemorySystem/DRAM/org/rank": "2", "Frontend/no_wait_traces/[0]": "./aggressor.trace", "Frontend/traces/[0]": "./other.trace"}
        shared = abo_analysis.bank_exclusivity(run, config, "aggressor.trace", "0/0")
        self.assertEqual((shared["status"], shared["other_stimulus_accesses"], shared["value"]["exclusive"]), ("observed", {"other.trace": 1}, False))
        alone = abo_analysis.bank_exclusivity(run, dict(config, **{"Frontend/traces/[0]": "./apart.trace"}), "aggressor.trace", "0/0")
        self.assertEqual((alone["status"], alone["value"], alone["other_stimulus_accesses"]), ("inconclusive", None, {"apart.trace": 0}))
        self.assertIn("unknown", alone["reason"])
        (run / "bad.trace").write_text("LD 64\n")
        with self.assertRaises(abo_analysis.evidence.EvidenceError):
            abo_analysis.bank_exclusivity(run, dict(config, **{"Frontend/traces/[0]": "./bad.trace"}), "aggressor.trace", "0/0")

    def test_storm_work_keeps_crossings_targets_and_repeats_apart(self):
        records = self.alerts([0, 1000, 50000, 99990])
        found = abo_analysis.storms(records, 6222, 100000)
        events = [mitigation(10, 0, 1, 256, "threshold_crossing"), mitigation(20, 0, 2, 256, "threshold_crossing"), mitigation(30, 3, 9, 256, "threshold_crossing"),
                  mitigation(289, 0, 1, 256), mitigation(1289, 0, 2, 257), mitigation(1290, 0, 1, 40), mitigation(1289, 3, 9, 300),
                  mitigation(1500, 0, 3, 256, "threshold_crossing"), mitigation(50289, 0, 3, 256)]
        work = abo_analysis.storm_work(records, events, found, 0, 256)
        self.assertEqual((work["status"], work["excluded"]), ("observed", {"right_censored": 1}))
        first, second = work["value"]
        self.assertEqual({k: first[k] for k in ("abo_count", "rfmab_per_rank", "N_cross", "N_tgt", "M_ops", "M_rep", "reset_counts", "below_threshold")},
                         {"abo_count": 2, "rfmab_per_rank": {0: 2, 1: 2}, "N_cross": 3, "N_tgt": 2, "M_ops": 3, "M_rep": 1, "reset_counts": [256, 257, 40], "below_threshold": 1})
        # Row 3 crosses at 1500, before the first storm's last delay end (1900), so it counts there although its target falls in the second storm; bank 3 never counts.
        self.assertEqual((second["N_cross"], second["N_tgt"], second["M_ops"]), (0, 1, 1))

    def test_recovery_classification_rank_offsets_and_refresh_phase(self):
        clean = episode([[937, 0], [938, 1]], [[1001, 0], [1002, 1]])
        refreshed = episode([[2937, 0], [2938, 1]], [[3001, 0], [3002, 1]], start=3000, alert=2712)
        busy = episode([[4937, 0], [4938, 1]], [[5001, 0], [5002, 1]], start=5000, alert=4712)
        commands = [command(2950, "REFab", 0), command(4700, "RFMab", 1), command(100, "REFab", 1)]
        result = abo_analysis.recovery_classification([clean, refreshed, busy, open_episode()], commands, timing())
        self.assertEqual(result["excluded"], {"incomplete": 1, "ambiguous_start": 0})
        # The rank-0 REFab at 2950 touches the channel and rank-0 pairs of episode 1; the rank-1 RFMab at 4700 (busy to 5260) touches the channel and rank-1 pairs of episode 2.
        self.assertEqual({end: (d["scope"], d["abos"], d["latency"]["median"]) for end, d in result["pairs"].items()},
                         {"derived_end": ("channel", [0], 625), "backoff_end": ("channel", [0], 65), "derived_end_rank0": ("rank 0", [0, 2], 624), "derived_end_rank1": ("rank 1", [0, 1], 625)})
        offsets = abo_analysis.rank_offsets([clean, dict(refreshed, rfm_issues=[[3001, 0], [3058, 1]])], 58)
        self.assertEqual((offsets["first_rfmab"]["rank1-rank0"]["values"], offsets["first_recovery_prea"]["rank1-rank0"]["values"]), ({1: 1, 57: 1}, {1: 2}))
        phase = abo_analysis.refresh_phase([clean, dict(clean, start=50)], [command(100, "REFab", 0), command(101, "REFab", 1)])
        self.assertEqual((phase["values"], phase["excluded"]["before_first_refab"]), ({0: [612], 1: [611]}, {0: 1, 1: 1}))
        offset = abo_analysis.refab_rank_offset([command(100, "REFab", 0), command(101, "REFab", 1), command(200, "REFab", 0), command(205, "REFab", 1), command(300, "REFab", 1)])
        self.assertEqual((offset["rank1-rank0"]["min"], offset["rank1-rank0"]["max"], offset["rank1-rank0"]["unpaired"]), (1, 5, 1))

    def test_a_refresh_during_recovery_preparation_is_not_clean_although_it_ends_before_the_recovery_start(self):
        # Back-off starts at 937 and recovery at 1000. A rank-0 REFab at 500 is busy until 971: it overlaps the measured interval [937, end) but not the recovery start.
        e = episode([[937, 0], [938, 1]], [[1001, 0], [1002, 1]])
        commands = [command(500, "REFab", 0)]
        self.assertEqual(abo_analysis.refresh_class(e, abo_analysis.by_rank(commands, "REFab"), 471), "none")  # the descriptive class is unchanged
        pairs = abo_analysis.recovery_classification([e], commands, timing())["pairs"]
        self.assertEqual({end: d["clean"] for end, d in pairs.items()}, {"derived_end": 0, "backoff_end": 0, "derived_end_rank0": 0, "derived_end_rank1": 1})
        # Busy until exactly the back-off start does not intersect it.
        pairs = abo_analysis.recovery_classification([e], [command(937 - 471, "REFab", 0)], timing())["pairs"]
        self.assertEqual(pairs["derived_end"]["clean"], 1)

    def test_refresh_collision_needs_a_supplied_window_and_separates_issue_from_busy_overlap(self):
        e = episode([[937, 0], [938, 1]], [[1001, 0], [1002, 1]])  # alert 712
        commands = [command(750, "REFab", 0), command(600, "REFab", 1)]
        self.assertEqual(abo_analysis.refresh_collision([e], commands, 471, None, 10000)["status"], "not_modeled")
        result = abo_analysis.refresh_collision([e, open_episode(), dict(e, start=9950)], commands, 471, 100, 10000)
        self.assertEqual({rank: (v["issue_inside"]["numerator"], v["busy_overlap"]["numerator"], v["busy_overlap"]["denominator"]) for rank, v in result["value"].items()}, {"0": (1, 1, 1), "1": (0, 1, 1), "any": (1, 1, 1)})
        self.assertEqual(result["excluded"], {"incomplete": 1, "window_past_end": 1})
        # Boundaries: an issue at alert + W is outside; a busy interval ending exactly at the alert does not overlap.
        edge = abo_analysis.refresh_collision([e], [command(812, "REFab", 0), command(712 - 471, "REFab", 1)], 471, 100, 10000)["value"]
        self.assertEqual((edge["0"]["issue_inside"]["numerator"], edge["1"]["busy_overlap"]["numerator"]), (0, 0))


def act(cycle, row, bank=0, rank=0):
    return {"cycle": cycle, "command": "ACT", "address": (0, rank, 0, bank, row, 0)}


class OrderedInput(unittest.TestCase):
    """ORDERED_INPUT on hand-built ACT streams to flat bank 0/0 (8 bank groups x 4 banks), stimulus rows 1 to 4."""

    def run_on(self, rows, window=(0, 10 ** 6), extra=()):
        return abo_analysis.ordered_input([act(10 * i, row) for i, row in enumerate(rows)] + list(extra), "0/0", [1, 2, 3, 4], 8, 4, window)

    def test_a_perfect_rotation_is_cyclic(self):
        value = self.run_on([1, 2, 3, 4] * 3)["value"]
        self.assertEqual((value["cyclic"], value["order"], value["deviations"], value["acts"], value["window"]), (True, [1, 2, 3, 4], 0, 12, [0, 10 ** 6]))

    def test_one_swapped_pair_breaks_three_successions(self):
        value = self.run_on([1, 2, 3, 4, 1, 3, 2, 4, 1, 2, 3, 4])["value"]
        self.assertEqual((value["cyclic"], value["deviations"], [p[0] for p in value["deviation_positions"]]), (False, 3, [5, 6, 7]))

    def test_a_row_outside_the_stimulus_is_one_deviation_and_not_a_predecessor(self):
        value = self.run_on([1, 2, 9, 3, 4, 1])["value"]
        self.assertEqual((value["cyclic"], value["deviations"], value["deviation_positions"], value["foreign_acts"]), (False, 1, [[2, 20, 9]], 1))

    def test_equal_counts_with_a_changing_order_are_not_cyclic(self):
        value = self.run_on([1, 2, 3, 4, 2, 1, 4, 3])["value"]
        self.assertEqual((value["cyclic"], value["deviations"], [p[0] for p in value["deviation_positions"]]), (False, 4, [4, 5, 6, 7]))

    def test_a_window_that_starts_inside_a_rotation_gives_a_rotated_order(self):
        # ACTs at cycles 0 to 70; the window [20, 80) starts at row 3 and leaves the ACT at 80 and another bank's ACT out.
        value = self.run_on([1, 2, 3, 4, 1, 2, 3, 4, 1], window=(20, 80), extra=[act(25, 7, bank=1)])["value"]
        self.assertEqual((value["cyclic"], value["order"], value["deviations"], value["acts"]), (True, [3, 4, 1, 2], 0, 6))

    def test_a_stimulus_row_without_an_act_is_not_cyclic_and_an_empty_window_is_not_observed(self):
        value = self.run_on([1, 2, 3, 1, 2, 3])["value"]
        self.assertEqual((value["cyclic"], value["deviations"], value["stimulus_rows_without_act"]), (False, 0, [4]))
        self.assertEqual(self.run_on([1, 2], window=(100, 200))["status"], "not_observed")


class DefinitionInstances(unittest.TestCase):
    def test_every_analysis_definition_has_a_role_inside_its_hash(self):
        for name in ("STORM", "MAPPING_SUPPORT", "STIMULUS_ROWS", "ACT_ROW_CONTAINMENT", "ORDERED_INPUT", "BANK_EXCLUSIVITY", "MITIGATION_WORK", "ABO_DELAY", "RECOVERY_CLASSIFICATION", "RANK_OFFSETS", "REFRESH_PHASE", "REFAB_RANK_OFFSET", "REFRESH_COLLISION"):
            spec = getattr(abo_analysis, name)
            self.assertIn(spec["role"], ("input", "output"), name)
            self.assertNotEqual(abo_analysis.measures.spec_hash(spec), abo_analysis.measures.spec_hash({k: v for k, v in spec.items() if k != "role"}), name)
        self.assertEqual({name for name in ("MAPPING_SUPPORT", "STIMULUS_ROWS", "ACT_ROW_CONTAINMENT", "ORDERED_INPUT", "BANK_EXCLUSIVITY") if getattr(abo_analysis, name)["role"] == "input"},
                         {"MAPPING_SUPPORT", "STIMULUS_ROWS", "ACT_ROW_CONTAINMENT", "ORDERED_INPUT", "BANK_EXCLUSIVITY"})

    def test_parameters_that_change_a_value_change_the_instance_hash(self):
        instance = abo_analysis.measures.instance
        base = instance("abo_storm", abo_analysis.STORM, G=6222, G_basis="default_tREFI")
        self.assertEqual(base["hash"], instance("abo_storm", abo_analysis.STORM, G_basis="default_tREFI", G=6222)["hash"])
        for other in (instance("abo_storm", abo_analysis.STORM, G=6222, G_basis="explicit"), instance("abo_storm", abo_analysis.STORM, G=6224, G_basis="default_tREFI")):
            self.assertNotEqual(base["hash"], other["hash"])
        pair = lambda end, scope: instance("recovery_classification", abo_analysis.RECOVERY_CLASSIFICATION, pair=end, scope=scope)["hash"]
        self.assertEqual(len({pair("derived_end", "channel"), pair("derived_end_rank0", "rank 0"), pair("derived_end_rank0", "channel")}), 3)
        self.assertNotEqual(instance("refresh_collision", abo_analysis.REFRESH_COLLISION, W=None)["hash"], instance("refresh_collision", abo_analysis.REFRESH_COLLISION, W=1000)["hash"])
        # A whole-run input window is named, not bounded, so runs of different length share the instance; a declared window does not.
        whole = instance("ordered_input", abo_analysis.ORDERED_INPUT, core="aggressor.trace", window="whole_run")["hash"]
        self.assertNotEqual(whole, instance("ordered_input", abo_analysis.ORDERED_INPUT, core="aggressor.trace", window=[0, 11619282])["hash"])
        with self.assertRaises(ValueError):
            instance("unroled", {"version": "0.1"})
