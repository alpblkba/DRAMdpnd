import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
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
            "derived_end": last + 560, "mechanism_end": mechanism or last + 559, "delay_end_act_rank": 0, "censoring": "none"}


def open_episode(alert=9000):
    # The shape episodes.abo_recovery leaves for an alert whose recovery never reached DELAY before the run ended.
    return {"start": alert, "recovery_start": alert + 288, "backoff_start": None, "backoff_end": None, "last_rfm": None, "derived_end": None, "mechanism_end": None, "censoring": "right"}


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
        self.assertEqual(abo_analysis.refresh_class(e, {1: [1100]}, 471), "issued_before_mechanism_end")

    @unittest.skipUnless(E_RUN.is_dir(), "E1 E_abo_debug run with the 180 s timeout is not present")
    def test_e1_late_prea_table_and_accounting(self):
        # Observation of the E1 run in this environment, kept as a regression value; run E (20261210T014625Z-41cf6d), PRACLeak c4809a8, abo_recovery 0.2.
        result = abo_analysis.summary(E_RUN)
        late = result["late_prea"]
        self.assertEqual((late["late_recovery_prea"], late["episodes_with_late_prea"], late["prea_records_alert_to_recovery_start"]), (18, 12, 720))
        self.assertEqual([row["abo"] for row in late["rows"]], [21, 27, 55, 61, 95, 263, 269, 311, 317, 351, 359, 365])
        self.assertEqual(result["conditional_queue_accounting"]["exact"], result["conditional_queue_accounting"]["commands"])
        self.assertEqual({name: item["count"] for name, item in result["refresh_classes"].items()}, {"issued_before_mechanism_end": 38, "issued_during_recovery": 15, "none": 315})
        self.assertEqual((result["periodicity"]["storms"]["count"], result["periodicity"]["storms"]["sizes"]), (46, {8: 46}))


    @unittest.skipUnless(Z_RUN.is_dir() and A_RUN.is_dir() and E_RUN.is_dir(), "E1 Z, A and E runs with the 180 s timeout are not present")
    def test_e1_probe_alignment_and_tail(self):
        alignment = abo_analysis.probe_alignment(Z_RUN, A_RUN)
        d = alignment["difference_b_minus_a"]
        self.assertEqual((alignment["aligned"], d["min"], d["median"], d["max"], d["zero"]), (39215, -1571, 0, 6168, 34771))
        with self.assertRaises(abo_analysis.EvidenceError):
            abo_analysis.probe_alignment(Z_RUN, A_RUN, core="aggressor.trace")
        tail = abo_analysis.tail(Z_RUN, A_RUN, E_RUN)
        self.assertEqual((tail["base_max_latency"], len(tail["rows"])), (2444, 340))
        # Regression value of tail definition with full overlap search (F06): the request at 1,105.1 ns overlaps ABOs 20 to 23, and 20 was beyond the earlier three-episode look-back, which gave 32 and 234.
        self.assertEqual({name: item["count"] for name, item in tail["by_class"].items()}, {"issued_during_recovery": 33, "issued_before_mechanism_end": 74, "none": 233})
        self.assertEqual(max(len(row["abo"]) for row in tail["rows"]), 4)


    @unittest.skipUnless(E_RUN.is_dir(), "E1 E_abo_debug run is not present")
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
        self.assertEqual(classes["censored"]["alert_to_recovery_end.derived_end"]["count"], 0)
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
        self.assertEqual(abo_analysis.tail_group(["none", "in_progress_at_start+issued_before_mechanism_end"]), "in_progress_at_start")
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
