"""Hand-computed fixtures for timing derivation, refresh and periodic RFM episodes and interruption."""

import re
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import episodes
import evidence
from evidence import EvidenceError

CONFIG = {"MemorySystem/DRAM/impl": "DDR5-VRR", "MemorySystem/DRAM/org/preset": "DDR5_16Gb_x8", "MemorySystem/DRAM/timing/preset": "DDR5_3200AN", "MemorySystem/DRAM/RFM/BRC": "2", "MemorySystem/DRAM/PRAC": "true"}
# tRP is a hand value: with it the recovery setup point of the fixture (400 - 95 - 5) is 300, so both fixture PREAs are recovery PREAs.
TIMING = {"tRFC": {"cycles": 471, "evidence_class": "config_derived"}, "tRFM": {"cycles": 560, "evidence_class": "config_derived"}, "tRP": {"cycles": 95, "evidence_class": "config_derived"}}


def command(cycle, name, rank, line):
    return {"cycle": cycle, "command": name, "address": (0, rank, -1, -1, -1, -1), "source": "commands/trace.ch0", "source_line": line}


class EpisodeTests(unittest.TestCase):
    def test_jedec_rounding_matches_hand_values(self):
        self.assertEqual([episodes.jedec_rounding_ddr5(t, 625) for t in (295, 70, 3900)], [471, 112, 6222])

    def test_timing_is_derived_or_not_modeled(self):
        values = episodes.timing(CONFIG, "[Ramulator::DDR5-VRR] nRFM1: 560\nnREFI: 6222, nRFC1: 471\n")
        self.assertEqual((values["tRFC"]["cycles"], values["tRFM"]["cycles"], values["tRFM"]["printed_by_run"]), (471, 560, 560))
        self.assertEqual(values["tRFC"]["evidence_class"], "config_derived")
        self.assertEqual(episodes.timing(CONFIG | {"MemorySystem/DRAM/PRAC": "false"})["tRFM"]["cycles"], 471)
        self.assertIn("not_modeled", episodes.timing(CONFIG | {"MemorySystem/DRAM/timing/nRFC1": "500"}))
        self.assertIn("not_modeled", episodes.timing(CONFIG | {"MemorySystem/DRAM/timing/preset": "DDR5_6400B"}))
        with self.assertRaisesRegex(EvidenceError, "differs from the value printed"):
            episodes.timing(CONFIG, "[Ramulator::DDR5-VRR] nRFM1: 561\n")

    def test_timing_provenance_separates_derivation_source_run_output_and_standard(self):
        # Audit F12: cross_checked only where the run itself printed the value; tRP is never printed, tREFI only by the TimingBasedRFM plugin.
        values = episodes.timing(CONFIG, "[Ramulator::DDR5-VRR] nRFM1: 560\n")
        for name, value in values.items():
            self.assertEqual(set(value["provenance"]), {"config_derived", "pinned_source", "run_output", "normative_specification"}, name)
            self.assertIsNone(value["provenance"]["normative_specification"])
            self.assertEqual(value["provenance"]["pinned_source"]["revision"], "c4809a8")
            self.assertTrue(all(re.fullmatch(r"src/[\w/.-]+\.cpp:\d+(-\d+)?", ref) for ref in value["provenance"]["pinned_source"]["lines"]), name)
        self.assertEqual({name: value["cross_checked"] for name, value in values.items()}, {"tRP": False, "tREFI": False, "tRFC": False, "tRFM": True})
        self.assertEqual(values["tRFM"]["provenance"]["run_output"], {"printed": 560, "printed_at": "src/dram/impl/DDR5-VRR.cpp:535"})
        plugin = episodes.timing(CONFIG, "nREFI: 6222, nRFC1: 471\n")
        self.assertEqual((plugin["tREFI"]["cross_checked"], plugin["tRFC"]["cross_checked"], plugin["tRP"]["cross_checked"]), (True, True, False))
        with self.assertRaisesRegex(EvidenceError, "differs from the value printed"):
            episodes.timing(CONFIG, "nREFI: 6000, nRFC1: 471\n")

    def test_refresh_and_periodic_rfm_with_right_censoring(self):
        found = episodes.episodes([command(100, "REFab", 0, 1), command(1000, "RFMab", 1, 2)], TIMING, 1200, periodic=True)
        self.assertEqual([(e["type"], e["start"], e["end"], e["censoring"]) for e in found], [("refresh", 100, 571, "none"), ("periodic_rfm", 1000, 1560, "right")])
        self.assertEqual([e["type"] for e in episodes.episodes([command(1000, "RFMab", 1, 2)], TIMING, 1200, periodic=False)], [])

    def test_interruption_clips_merges_and_counts_exclusions(self):
        commands = [command(100, "REFab", 0, 1), command(300, "RFMab", 0, 2), command(1000, "RFMab", 1, 3)]
        result = episodes.interruption(commands, TIMING, 0, 1200)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["value"]["0/0"]["numerator"], 760)  # union of [100, 571) and [300, 860)
        self.assertEqual((result["value"]["0/1"]["numerator"], result["value"]["0/1"]["denominator"]), (200, 1200))
        self.assertEqual((result["clipped_intervals"], result["excluded"]), (1, {"intervals_outside_window": 0}))
        late = episodes.interruption(commands, TIMING, 900, 1200)
        self.assertEqual(late["excluded"], {"intervals_outside_window": 2})  # [100, 571) and [300, 860) end before 900
        self.assertEqual(list(late["value"]), ["0/1"])
        self.assertEqual((late["value"]["0/1"]["numerator"], late["value"]["0/1"]["denominator"]), (200, 300))
        empty = episodes.interruption([command(5, "ACT", 0, 1)], TIMING, 0, 1200)
        self.assertEqual((empty["status"], empty["excluded"]), ("not_observed", {"intervals_outside_window": 0}))
        self.assertEqual(episodes.interruption([command(5, "RFMsb", 0, 1)], TIMING, 0, 1200)["status"], "not_modeled")

    def recovery_fixture(self):
        def transition(cycle, state, to):
            return {"event": "state_transition", "cycle": cycle, "state": state, "to": to}
        events = [{"event": "alert", "cycle": 100, "state": "NORMAL"}, transition(100, "NORMAL", "PRE_RECOVERY"), transition(400, "PRE_RECOVERY", "RECOVERY"), transition(420, "RECOVERY", "DELAY"), transition(450, "DELAY", "NORMAL"), {"event": "delay_end", "cycle": 450, "state": "DELAY"}, {"event": "alert", "cycle": 2000, "state": "NORMAL"}]
        commands = [command(300, "PREA", 0, 0), command(305, "PREA", 1, 0), command(410, "RFMab", 0, 1), command(420, "RFMab", 1, 2), command(450, "ACT", 1, 3)]
        return episodes.abo_recovery(events, commands, TIMING, 3000)

    def test_abo_recovery_has_two_ends_and_right_censoring(self):
        found = self.recovery_fixture()
        self.assertEqual([(e["start"], e["last_rfm"], e["derived_end"], e["delay_end"], e["members"], e["censoring"]) for e in found[:1]], [(100, 420, 980, 450, 2, "none")])
        self.assertEqual((found[1]["start"], found[1]["derived_end"], found[1]["censoring"]), (2000, None, "right"))
        self.assertEqual(episodes.ABO_RECOVERY_START, "alert")

    def test_latencies_exclude_and_count_censored_warmup_and_missing_start(self):
        found = self.recovery_fixture()
        self.assertEqual((found[0]["backoff_start"], found[0]["backoff_end"], found[0]["recovery_start"], found[0]["delay_end_act_rank"]), (300, 420, 400, 1))
        alert = episodes.latency(found, "start", 0, 3000, 625)
        self.assertEqual((alert["derived_end"]["value"]["median"], alert["delay_end"]["value"]["median"]), (880, 350))
        self.assertEqual(alert["derived_end"]["excluded"], {"ambiguous_start": 0, "censored": 1, "started_before_window": 0, "without_start": 0})
        backoff = episodes.latency(found, "backoff_start", 0, 3000, 625)
        self.assertEqual((backoff["derived_end"]["value"]["median"], backoff["delay_end"]["value"]["median"]), (680, 150))
        self.assertEqual(backoff["derived_end"]["excluded"], {"ambiguous_start": 0, "censored": 0, "started_before_window": 0, "without_start": 1})
        late = episodes.latency(found, "start", 150, 3000, 625)
        self.assertEqual((late["derived_end"]["status"], late["derived_end"]["excluded"]), ("inconclusive", {"ambiguous_start": 0, "censored": 1, "started_before_window": 1, "without_start": 0}))
        self.assertEqual(episodes.latency([], "start", 0, 3000, 625)["delay_end"]["status"], "not_observed")

    def test_recovery_end_is_split_into_named_boundary_pairs(self):
        # abo_recovery 0.3 onward: the DELAY to NORMAL boundary is delay_end, the RECOVERY to DELAY boundary backoff_end, and derived completion is per channel and per rank.
        definition = episodes.EPISODES["abo_recovery"]
        self.assertEqual((definition["version"], episodes.RECOVERY_LATENCY["version"], episodes.ALERT_LATENCY["version"]), ("0.4", "0.4", "0.4"))
        self.assertIn("recovery_end", definition["deprecated"])
        self.assertTrue(definition["boundaries"]["derived_end"].startswith("derived") and definition["boundaries"]["delay_end"].startswith("observed"))
        found = self.recovery_fixture()
        self.assertNotIn("mechanism_end", found[0])
        self.assertEqual(found[0]["derived_end_rank"], {0: 970, 1: 980})
        self.assertEqual(episodes.recovery_latency_ends(found), ("derived_end", "backoff_end", "derived_end_rank0", "derived_end_rank1"))
        backoff = episodes.latency(found, "backoff_start", 0, 3000, 625, episodes.recovery_latency_ends(found))
        self.assertEqual({end: item["value"]["median"] for end, item in backoff.items()}, {"derived_end": 680, "backoff_end": 120, "derived_end_rank0": 670, "derived_end_rank1": 680})
        # An event stream that still names the old boundary leaves the delay end unset, so the episode is censored, not silently completed.
        def transition(cycle, state, to):
            return {"event": "state_transition", "cycle": cycle, "state": state, "to": to}
        old = [{"event": "alert", "cycle": 100, "state": "NORMAL"}, transition(400, "PRE_RECOVERY", "RECOVERY"), transition(420, "RECOVERY", "DELAY"), {"event": "recovery_end", "cycle": 450, "state": "DELAY"}]
        commands = [command(300, "PREA", 0, 0), command(305, "PREA", 1, 0), command(410, "RFMab", 0, 1), command(420, "RFMab", 1, 2)]
        (episode,) = episodes.abo_recovery(old, commands, TIMING, 3000)
        self.assertEqual((episode["delay_end"], episode["censoring"]), (None, "right"))

    def test_abo_delay_counts_the_acts_after_the_backoff_end_up_to_the_delay_end(self):
        found = self.recovery_fixture()
        commands = [command(420, "ACT", 0, 0), command(430, "ACT", 1, 1), command(450, "ACT", 1, 2), command(451, "ACT", 0, 3)]
        delay, censored = episodes.abo_delay(found, commands)
        self.assertEqual((delay["start"], delay["end"], delay["acts"], delay["elapsed"], delay["censoring"]), (420, 450, 2, 30, "none"))
        self.assertEqual((censored["acts"], censored["censoring"]), (None, "right"))

    def test_alert_latency_replaces_alert_to_recovery_end_without_an_alias(self):
        # The measure and its value keys are renamed without aliases (episodes contract), and the old names are gone.
        found = self.recovery_fixture()
        result = episodes.alert_latency(found, 0, 3000, 625)
        self.assertEqual({key: item["value"]["median"] for key, item in result.items() if item["status"] == "observed"}, {"alert_to_derived_end": 880, "alert_to_delay_end": 350})
        self.assertFalse(hasattr(episodes, "ALERT_TO_RECOVERY_END") or hasattr(episodes, "recovery_ends"))
        self.assertEqual(set(episodes.ALERT_LATENCY["pairs"]), {"alert_to_derived_end", "alert_to_delay_end"})
        # recovery_start is a named boundary of abo_recovery 0.4, as the episode records already carry it.
        self.assertTrue(episodes.EPISODES["abo_recovery"]["boundaries"]["recovery_start"].startswith("observed"))
        self.assertEqual(found[0]["recovery_start"], 400)

    def test_prea_before_the_recovery_setup_point_makes_the_backoff_start_ambiguous(self):
        # Audit F10: a PREA issued before the recovery PREAs could be enqueued (prac_dram_controller.cpp:169-175) would become the back-off start.
        def transition(cycle, state, to):
            return {"event": "state_transition", "cycle": cycle, "state": state, "to": to}
        events = [{"event": "alert", "cycle": 100, "state": "NORMAL"}, transition(400, "PRE_RECOVERY", "RECOVERY"), transition(420, "RECOVERY", "DELAY"), {"event": "delay_end", "cycle": 450, "state": "DELAY"}]
        commands = [command(250, "PREA", 0, 0), command(300, "PREA", 0, 1), command(305, "PREA", 1, 2), command(410, "RFMab", 0, 3), command(420, "RFMab", 1, 4)]
        (found,) = episodes.abo_recovery(events, commands, TIMING, 3000)
        self.assertEqual((found["backoff_start"], found["backoff_start_ambiguous"]), (250, True))
        backoff = episodes.latency([found], "backoff_start", 0, 3000, 625)
        self.assertEqual((backoff["derived_end"]["status"], backoff["derived_end"]["excluded"]["ambiguous_start"]), ("inconclusive", 1))
        self.assertEqual(episodes.latency([found], "start", 0, 3000, 625)["derived_end"]["value"]["count"], 1)
        self.assertFalse(self.recovery_fixture()[0]["backoff_start_ambiguous"])

    def test_abo_recovery_refuses_more_than_one_channel(self):
        commands = [command(300, "PREA", 0, 0), dict(command(410, "RFMab", 0, 1), address=(1, 0, -1, -1, -1, -1))]
        with self.assertRaisesRegex(EvidenceError, "one channel"):
            episodes.abo_recovery([], commands, TIMING, 3000)

    def test_abo_recovery_rejects_inconsistent_events(self):
        events = [{"event": "alert", "cycle": 100, "state": "NORMAL"}, {"event": "state_transition", "cycle": 420, "state": "RECOVERY", "to": "DELAY"}]
        with self.assertRaisesRegex(EvidenceError, "without an RFMab"):
            episodes.abo_recovery(events, [], TIMING, 3000)
        with self.assertRaisesRegex(EvidenceError, "before the previous recovery ended"):
            episodes.abo_recovery([events[0], events[0]], [], TIMING, 3000)

    @needs("evidence", any(((evidence.load_metadata(r)[0] or {}).get("experiment") or {}).get("configuration") == "Z_baseline" for r in evidence.discover()), "no E1 Z_baseline run in this checkout")
    def test_real_baseline_run(self):
        run = next(r for r in evidence.discover() if ((evidence.load_metadata(r)[0] or {}).get("experiment") or {}).get("configuration") == "Z_baseline")
        record = episodes.run_episodes(run)
        self.assertEqual((record["timing"]["tRFC"]["cycles"], record["timing"]["tRFM"]["printed_by_run"]), (471, 560))
        self.assertEqual(record["episodes"]["value"]["periodic_rfm"], "not_applicable: no TimingBasedRFM plugin")


if __name__ == "__main__":
    unittest.main()
