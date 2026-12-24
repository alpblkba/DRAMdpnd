"""Hand-written PRAC debug-log fixtures test the parser and its linking rules, not simulator behavior."""

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import evidence
import prac_events
from evidence import EvidenceError


def command(cycle, name, rank, group, bank, row, line):
    return {"cycle": cycle, "command": name, "address": (0, rank, group, bank, row, 0), "source": "commands/trace.ch0", "source_line": line}


COMMANDS = [command(10, "ACT", 0, 0, 1, 7, 1), command(12, "ACT", 0, 1, 0, 3, 2), command(15, "PREA", 0, -1, -1, -1, 3), command(20, "RFMab", 0, -1, -1, -1, 4)]
LOG = """Frontend:
[PRAC] [1] [ACT] Row: 7 Act: 1
[PRAC] [11] <ABOState::NORMAL> Asserting ALERT_N.
[PRAC] [11] <ABOState::NORMAL> -> <ABOState::PRE_RECOVERY>
[PRAC] [2] [ACT] Row: 3 Act: 1
[PRAC] [15] <ABOState::PRE_RECOVERY> Received PREA.
[PRAC] [0] [RFM] No critical row.
[PRAC] [1] [RFM] Row: 7 Act: 1
[PRAC] [2] [RFM] Row: 3 Act: 1
[PRAC] [3] [RFM] No critical row.
[PRAC] [30] <ABOState::DELAY> -> <ABOState::NORMAL>
MemorySystem:
"""


def events(log=LOG, commands=COMMANDS):
    return prac_events.link(list(prac_events.parse(log.splitlines())), commands, 2, 2, 1)


class PracEventTests(unittest.TestCase):
    def test_events_carry_observed_or_derived_time(self):
        result, checks = events()
        found = [(e["event"], e["cycle"], e["time"]) for e in result]
        self.assertIn(("counter_update", 10, "derived"), found)
        self.assertIn(("threshold_crossing", 12, "derived"), found)
        self.assertIn(("alert", 11, "observed"), found)
        self.assertIn(("delay_end", 30, "observed"), found)
        # abo_recovery 0.3: the DELAY to NORMAL boundary is delay_end; recovery_end is no longer emitted.
        self.assertNotIn("recovery_end", {e["event"] for e in result})
        targets = [(e["row"], e["bank"], e["cycle"]) for e in result if e["event"] == "mitigation_target"]
        self.assertEqual(targets, [(7, 1, 20), (3, 2, 20)])
        self.assertEqual([(e["row"], e["cycle"]) for e in result if e["event"] == "counter_reset"], [(7, 20), (3, 20)])
        self.assertEqual(sum(e["event"] == "rfm_no_target" for e in result), 2)
        self.assertEqual(checks["rfm_lines_expected"], 4)
        self.assertEqual([e["cycle"] for e in result], sorted(e["cycle"] for e in result))

    def test_more_than_one_channel_and_out_of_range_banks_are_refused(self):
        # Audit F09: flat bank IDs carry no channel, and an out-of-range bank group aliases another rank's bank.
        second = [dict(c, address=(1,) + c["address"][1:]) if c["command"] == "RFMab" else c for c in COMMANDS]
        with self.assertRaisesRegex(EvidenceError, "one channel"):
            events(commands=second)
        aliased = [command(10, "ACT", 0, 0, 1, 7, 1), command(12, "ACT", 0, 0, 2, 3, 2)] + COMMANDS[2:]  # group 0 bank 2 is flat bank 2, group 1 bank 0
        with self.assertRaisesRegex(EvidenceError, "outside the organization"):
            events(commands=aliased)

    def test_unknown_prac_lines_are_rejected(self):
        for line in ("[PRAC] Command RFMab does not exist.", "[PRAC] [5] <ABOState::IDLE> Asserting ALERT_N.", "x [PRAC] [1] [ACT] Row: 7 Act: 1"):
            with self.assertRaises(EvidenceError):
                list(prac_events.parse([line]))

    def test_linking_checks_fail_loudly(self):
        with self.assertRaisesRegex(EvidenceError, r"\[ACT\] lines \(1\) differ"):
            events(LOG.replace("[PRAC] [2] [ACT] Row: 3 Act: 1\n", ""))
        with self.assertRaisesRegex(EvidenceError, "does not match ACT"):
            events(LOG.replace("[PRAC] [2] [ACT] Row: 3", "[PRAC] [3] [ACT] Row: 3"))
        with self.assertRaisesRegex(EvidenceError, r"\[RFM\] banks do not match"):
            events(LOG.replace("[PRAC] [3] [RFM] No critical row.", "[PRAC] [4] [RFM] No critical row."))
        with self.assertRaisesRegex(EvidenceError, "clocks disagree"):
            events(LOG.replace("[PRAC] [15]", "[PRAC] [16]"))

    def test_capabilities_are_declared_for_every_contract_event(self):
        for name in ("counter_update", "threshold_crossing", "alert", "backoff_start", "backoff_end", "mitigation_target", "counter_reset", "delay_end"):
            self.assertIn(prac_events.CAPABILITIES[name]["capability"], ("present", "absent"))
        self.assertTrue(prac_events.CAPABILITIES["backoff_start"]["provisional"])

    @needs("evidence", any((evidence.load_metadata(r)[0] or {}).get("experiment", {}) and (evidence.load_metadata(r)[0] or {}).get("experiment", {}).get("configuration") == "E_abo_debug" for r in evidence.discover()), "no E_abo_debug run in this checkout")
    def test_real_debug_run_links_every_line(self):
        run = next(r for r in evidence.discover() if ((evidence.load_metadata(r)[0] or {}).get("experiment") or {}).get("configuration") == "E_abo_debug")
        result = prac_events.run_events(run)
        checks = result["checks"]
        self.assertEqual(checks["act_lines"], checks["act_commands"])
        self.assertEqual(checks["rfm_lines"], checks["rfm_lines_expected"])
        self.assertEqual(sum(e["event"] == "alert" for e in result["events"]), sum(e["event"] == "delay_end" for e in result["events"]))
        # Observation of the E1 run in this environment, kept as a regression value.
        self.assertEqual({name: item["status"] for name, item in result["invariants"].items()}, {name: "holds_on_observed_run" for name in prac_events.INVARIANTS})

    def test_invariants_hold_fail_and_stay_inconclusive(self):
        def event(name, cycle, line, **fields):
            return {"event": name, "cycle": cycle, "line": line} | fields
        good = [
            event("counter_update", 1, 1, bank=0, row=5, count=2),
            event("alert", 2, 2),
            event("state_transition", 10, 3, state="PRE_RECOVERY", to="RECOVERY"),
            event("mitigation_target", 11, 4, bank=0, row=5, count=2),
            event("counter_reset", 11, 4, bank=0, row=5, count=0),
            event("counter_update", 20, 5, bank=0, row=5, count=1),
        ]
        out = prac_events.invariants(good, [{"command": "RFMab", "cycle": 11}], 2)
        self.assertEqual({item["status"] for item in out.values()}, {"holds_on_observed_run"})
        bad = [
            event("counter_update", 1, 1, bank=0, row=5, count=1),
            event("alert", 2, 2),
            event("state_transition", 10, 3, state="PRE_RECOVERY", to="RECOVERY"),
            event("counter_reset", 11, 4, bank=0, row=5, count=0),
            event("counter_update", 20, 5, bank=0, row=5, count=3),
        ]
        out = prac_events.invariants(bad, [{"command": "RFMab", "cycle": 5}, {"command": "RFMab", "cycle": 11}], 2)
        self.assertEqual({name: item["violation_count"] for name, item in out.items()}, {"mitigation_resets_counter": 1, "alert_has_critical_row": 1, "no_recovery_rfm_before_start": 1})
        self.assertEqual(out["no_recovery_rfm_before_start"]["violations"][0], {"alert": 2, "recovery_start": 10, "rfmab_cycle": 5})
        unverified = prac_events.invariants(good[:5], [], 2)["mitigation_resets_counter"]
        self.assertEqual((unverified["status"], unverified["unverified"]), ("inconclusive", 1))


if __name__ == "__main__":
    unittest.main()
