import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import latency_log  # noqa: E402
from evidence import EvidenceError  # noqa: E402

LOGGED = ROOT / "runs/wmb/20261210T011819Z-224c02"


class LatencyLogTests(unittest.TestCase):
    def test_parse_accepts_only_three_integers(self):
        self.assertEqual(latency_log.parse(["198 197 26214400\n", "5 2 3"]), [(198, 197, 26214400), (5, 2, 3)])
        for bad in ("198 197\n", "198 197 26214400 1\n", "a 1 2\n", "198  197 1\n", "-1 2 3\n"):
            with self.assertRaises(EvidenceError):
                latency_log.parse([bad])

    def test_memory_cycle_follows_the_main_loop_tick_order(self):
        # Frontend ratio 8, memory ratio 3: core cycles 1..3 share memory cycle 1, core cycle 4 is in memory cycle 2.
        self.assertEqual([latency_log.memory_cycle(c, 8, 3) for c in (1, 3, 4, 6, 9)], [1, 1, 2, 2, 4])

    def test_stimulus_mapping_needs_unique_addresses_equal_to_the_trace_prefix(self):
        # Lines without bubbles: each line is one load instruction, so the retired instruction count is the retired load count.
        lines = lambda addresses: [(0, address, False) for address in addresses]
        self.assertEqual(latency_log.stimulus_mapping([3, 1, 2], lines([1, 2, 3, 4]), 3)["mapping"], "one_to_one")
        self.assertEqual(latency_log.stimulus_mapping([1, 1], lines([1, 2, 1]), 2)["mapping"], "undeclared")
        self.assertEqual(latency_log.stimulus_mapping([1, 4], lines([1, 2, 4]), 2)["mapping"], "undeclared")
        self.assertEqual(latency_log.stimulus_mapping([1, 2], lines([1, 1, 2]), 2)["mapping"], "undeclared")

    def test_stimulus_mapping_needs_the_retired_load_count_and_a_unique_prefix(self):
        # Audit F07: trace [1, 2, 1, 2] and logged [1, 2]; the addresses alone cannot tell line 1 from line 3.
        lines = [(0, address, False) for address in (1, 2, 1, 2)]
        self.assertEqual(latency_log.stimulus_mapping([1, 2], lines, None)["mapping"], "undeclared")
        self.assertEqual(latency_log.stimulus_mapping([1, 2], lines, 3)["mapping"], "undeclared")
        exact = latency_log.stimulus_mapping([1, 2], lines, 2)
        self.assertEqual((exact["mapping"], exact["evidence"]["retired_loads"], exact["rule"]), ("one_to_one", 2, latency_log.E1_PREFIX_RULE))
        self.assertEqual(latency_log.retired_loads([(50, 7, False), (50, 8, False)], 101), 1)  # 51 instructions per line; the second load is instruction 102
        self.assertEqual(latency_log.retired_loads([(50, 7, False), (50, 8, False)], 102), 2)
        self.assertIsNone(latency_log.retired_loads([(50, 7, False), (50, 8, True)], 102))  # store lines are outside the E1 rule
        self.assertIsNone(latency_log.retired_loads([(0, 7, False)], 5))  # the trace would wrap

    def test_core_attribution_refuses_duplicate_trace_names(self):
        self.assertEqual(latency_log.core_names(["t/a.trace", "t/b.trace", "t/flush.trace"]), ["a.trace", "b.trace"])
        with self.assertRaises(EvidenceError):
            latency_log.core_names(["x/probe.trace", "y/probe.trace", "t/flush.trace"])

    @needs("evidence", LOGGED.is_dir(), "the E1 A_abo run with latency_path is not present")
    def test_real_run_attribution_and_coverage(self):
        log = latency_log.run_log(LOGGED)
        probe, aggressor = log["cores"]["probe.trace"], log["cores"]["aggressor.trace"]
        self.assertEqual((probe["core_id"], len(probe["records"]), probe["reached_expected_insts"]), (2, 39215, True))
        self.assertEqual((aggressor["core_id"], aggressor["reached_expected_insts"], aggressor["logged_until_core_cycle"]), (1, False, 30984751))
        self.assertEqual(probe["logged_until_core_cycle"], 12792036)
        self.assertNotIn("flush.trace", log["cores"])
        self.assertEqual((probe["stimulus_mapping"]["mapping"], aggressor["stimulus_mapping"]["mapping"]), ("one_to_one", "undeclared"))
        self.assertTrue(all(latency > 47 for _, latency, _ in probe["records"]))


if __name__ == "__main__":
    unittest.main()
