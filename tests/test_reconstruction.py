"""Episodes recomputed from native evidence for a view model (docs/contracts/view-model.md)."""

import copy
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import capsule  # noqa: E402
import compare  # noqa: E402
import evidence  # noqa: E402
import reconstruction  # noqa: E402
import rules  # noqa: E402
import view_model  # noqa: E402

CAPSULE = ROOT / "runs/capsules/e1-refs-sweep/20261222T022145Z-fb36446bdfbd"
TIMING = {"tRFC": {"cycles": 100}, "tRFM": {"cycles": 50}}


def command(line, cycle, name, rank, *rest):
    return {"cycle": cycle, "command": name, "address": (0, rank, *(rest or (-1, -1, -1, -1))), "source": "commands/trace.ch0", "source_line": line}


# One invented episode on two ranks: alert at 1000, one operation per rank at 1070 and 1071, return to normal at 1130.
COMMANDS = [command(1, 899, "REFab", 1), command(2, 940, "REFab", 1), command(3, 950, "RFMab", 0), command(4, 960, "RFMab", 1), command(5, 1010, "RD", 0, 2, 3, 70, 8), command(6, 1040, "PREA", 0), command(7, 1041, "PREA", 1),
            command(8, 1070, "RFMab", 0), command(9, 1071, "RFMab", 1), command(10, 1125, "REFab", 0), command(11, 1130, "ACT", 0, 2, 3, 71, 0), command(12, 1131, "REFab", 1)]
RECORD = {"start": 1000, "backoff_start": 1040, "recovery_start": 1068, "rfm_issues": [[1070, 0], [1071, 1]], "backoff_end": 1071, "last_rfm": 1071, "derived_end_rank": {0: 1120, 1: 1121}, "derived_end": 1121, "delay_end": 1130, "delay_end_act_rank": 0}


class Episode(unittest.TestCase):
    def setUp(self):
        self.episode = reconstruction.episode("run", 4, "not_clean", RECORD, COMMANDS, TIMING)

    def test_boundaries_carry_lane_relation_and_command(self):
        found = [(item["boundary"], item["lane"], item["cycle"], item["relation"], item["command"], item["command_link"]) for item in self.episode["boundaries"]]
        self.assertEqual(found, [
            ("alert", "channel", 1000, "observed", None, None),
            ("backoff_start", "channel", 1040, "observed", "line-6", "issue"),
            ("recovery_start", "channel", 1068, "observed", None, None),
            ("rfm_issue", "rank 0", 1070, "observed", "line-8", "issue"),
            ("rfm_issue", "rank 1", 1071, "observed", "line-9", "issue"),
            ("backoff_end", "channel", 1071, "observed", "line-9", "same_cycle"),
            ("derived_end_rank", "rank 0", 1120, "derived", "line-8", "computed_from"),
            ("derived_end_rank", "rank 1", 1121, "derived", "line-9", "computed_from"),
            ("derived_end", "channel", 1121, "derived", "line-9", "computed_from"),
            ("delay_end", "channel", 1130, "observed", "line-11", "same_cycle")])
        self.assertEqual([item["boundary"] for item in self.episode["boundaries"] if item["provisional"]], ["backoff_start"])

    def test_overlaps_are_associated_and_exclude_the_episode_s_own_operations(self):
        # The refresh at 899 ends at 999, the operation at 950 ends exactly at the alert and the refresh at 1131 starts after the last boundary.
        found = [(item["kind"], item["lane"], item["start"], item["end"], item["command"]) for item in self.episode["overlaps"]]
        self.assertEqual(found, [("refab_busy", "rank 1", 940, 1040, None), ("other_rfmab_busy", "rank 1", 960, 1010, None), ("refab_busy", "rank 0", 1125, 1225, "line-10")])
        self.assertEqual({item["relation"] for item in self.episode["overlaps"]}, {"associated"})

    def test_an_act_that_is_not_identified_is_not_linked(self):
        last = reconstruction.episode("run", 4, "not_clean", RECORD | {"delay_end_act_rank": None}, COMMANDS, TIMING)["boundaries"][-1]
        self.assertEqual((last["boundary"], last["command"], last["command_link"]), ("delay_end", None, None))

    def test_the_command_table_is_bounded_and_keeps_every_linked_command(self):
        self.assertEqual((self.episode["commands"]["total"], len(self.episode["commands"]["rows"])), (7, 7))
        self.assertEqual(self.episode["commands"]["rows"][0]["address"], ["0", "0", "2", "3", "70", "8"])
        self.assertEqual(self.episode["commands"]["rows"][1]["address"], ["0", "0", "all", "all", "all", "all"])
        for limit, expected in ((2, ["line-6", "line-8", "line-9", "line-10", "line-11"]), (6, ["line-5", "line-6", "line-8", "line-9", "line-10", "line-11"])):
            with mock.patch.object(reconstruction, "COMMAND_LIMIT", limit):
                commands = reconstruction.episode("run", 4, "not_clean", RECORD, COMMANDS, TIMING)["commands"]
            self.assertEqual((commands["total"], [row["id"] for row in commands["rows"]]), (7, expected))


class Choice(unittest.TestCase):
    def test_the_first_episodes_of_each_group_are_taken_by_index(self):
        self.assertEqual(reconstruction.choose([9, 1, 2, 5], range(12)), [("clean", 1), ("clean", 2), ("clean", 5), ("not_clean", 0), ("not_clean", 3), ("not_clean", 4)])
        self.assertEqual(reconstruction.choose([], [7]), [("not_clean", 7)])

    def test_the_state_needs_verified_evidence_and_every_recorded_definition(self):
        manifest = {"definitions": {"components": {"one": "a", "two": "b"}}}
        self.assertEqual(reconstruction.differing_definitions(manifest, {"one": "a", "two": "b", "new": "c"}), [])
        self.assertEqual(reconstruction.differing_definitions(manifest, {"one": "x"}), ["one", "two"])
        states = [reconstruction.state_of("run", {"run": native}, differing) for native, differing in (("verified", []), ("verified", ["one"]), ("unavailable", []), ("unavailable", ["one"]))]
        self.assertEqual(states, ["available", "definition_mismatch", "data_unavailable", "data_unavailable"])

    def test_a_capsule_without_the_stored_classification_has_no_section(self):
        self.assertIsNone(reconstruction.section({"runs": [{"run_id": "run"}]}, {"run": "verified"}, {"run": {}}, {}, {}, {}))
        self.assertEqual(reconstruction.established({"runs": [{"run_id": "run"}]}, {"run": "verified"}, {"run": {}}, {}, {}), {})


class RegisterPart(unittest.TestCase):
    """A duration's binding is found by parameter, source tree, experiment, configuration and unit, and the verification of its rule is stated apart."""
    RUN = {"run_id": "run", "simulator_revision": "abc1234def", "experiment": {"name": "e", "configuration": "C"}}

    def register(self, **changes):
        binding = {"tree": "sim@abc1234", "experiment": "e", "configurations": ["B", "C"], "value": 50, "locator": "model.cpp:1"}
        parameter = {"id": "tRFM", "rule": "some.rule", "unit": "nCK"}
        return {"rule": [{"id": "some.rule", "verification": "pending"}], "parameter": [parameter | {key: value for key, value in changes.items() if key in ("id", "unit")} | {"binding": [binding | {key: value for key, value in changes.items() if key in binding}]}]}

    def test_a_binding_and_the_verification_of_its_rule_are_two_statements(self):
        self.assertEqual(reconstruction.register_part("tRFM", self.RUN, self.register()), {"register_binding": {"value": 50, "unit": "nCK", "tree": "sim@abc1234"}, "rule": {"rule": "some.rule", "verification": "pending"}, "note": None})

    def test_every_part_of_the_identity_counts_and_the_locator_does_not(self):
        for changes in ({"tree": "sim@def"}, {"tree": "sim"}, {"experiment": "f"}, {"configurations": ["B"]}, {"unit": "ns"}, {"id": "tRFC", "locator": "configuration, tRFM"}):
            with self.subTest(changes=changes):
                part = reconstruction.register_part("tRFM", self.RUN, self.register(**changes))
                self.assertEqual((part["register_binding"], part["note"]), (None, "The register holds no binding of tRFM in nCK for this run's source tree, experiment and configuration."))

    def test_two_bindings_for_one_run_are_refused(self):
        register = self.register()
        register["parameter"][0]["binding"] *= 2
        with self.assertRaisesRegex(evidence.EvidenceError, "binds tRFM more than once"):
            reconstruction.register_part("tRFM", self.RUN, register)


@needs("evidence", CAPSULE.is_dir(), "the e1-refs-sweep capsule is not on this machine")
class RealCapsule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = capsule.load_manifest(CAPSULE)
        cls.runs = [run["run_id"] for run in cls.manifest["runs"]]
        cls.outputs = {run: json.loads((CAPSULE / f"outputs/{run}.json").read_text()) for run in cls.runs}
        checked = capsule.check(CAPSULE, identity=lambda run: None)
        # One run is recomputed, and the reconstruction verifies its native evidence itself. The others stand for runs that are not on this machine.
        cls.native = {run: "verified" if run == cls.runs[-1] else "unavailable" for run in cls.runs}
        cls.check = checked | {"native_verification": cls.native}
        try:
            evidence.run_path(cls.runs[-1])
        except evidence.EvidenceError as error:
            raise unittest.SkipTest("evidence: the native evidence is not on this machine") from error
        real, cls.calls = reconstruction.established, []
        with mock.patch.object(reconstruction, "established", lambda *arguments: cls.calls.append(real(*arguments)) or cls.calls[-1]):
            cls.document = view_model.build(CAPSULE, check=cls.check)
        cls.found, cls.register = cls.calls[0], rules.load()
        cls.section = cls.document["episodes"]

    def bound(self, section, native=None, current=None, register=None, found=None):
        return reconstruction.binding_problems(section, self.manifest, native or self.native, self.outputs, current or compare.definitions(), register or self.register, self.found if found is None else found)

    def test_one_build_recomputes_once_and_shares_nothing_with_the_document(self):
        self.assertEqual((len(self.calls), list(self.found)), (1, self.runs[-1:]))
        self.assertIsNot(self.section["runs"][-1]["episodes"], self.found[self.runs[-1]]["episodes"])
        self.assertIsNot(self.section["runs"][-1]["episodes"][0]["boundaries"][0], self.found[self.runs[-1]]["episodes"][0]["boundaries"][0])

    def test_each_duration_agrees_in_the_evidence_the_register_and_the_document(self):
        found = {item["name"]: (item["cycles"], item["register_binding"], item["printed_by_run"], item["note"], item["rule"]["verification"]) for item in self.section["runs"][-1]["durations"]}
        binding = lambda value: {"value": value, "unit": "nCK", "tree": "pracleak@c4809a8"}
        verification = {rule["id"]: rule["verification"] for rule in self.register["rule"]}
        self.assertEqual(found, {"tRFC": (471, binding(471), None, None, verification["ddr5.refresh.timing"]), "tRFM": (560, binding(560), 560, None, verification["ddr5.rfm.duration_and_spacing"])})

    def test_a_run_without_a_register_binding_says_so(self):
        register = copy.deepcopy(self.register)
        next(item for item in register["parameter"] if item["id"] == "tRFM")["binding"] = []
        section = reconstruction.section(self.manifest, self.native, self.outputs, compare.definitions(), register, self.found)
        self.assertEqual([(item["name"], item["register_binding"] is None, item["note"] is None) for item in section["runs"][-1]["durations"]], [("tRFC", False, True), ("tRFM", True, False)])
        self.assertEqual(self.bound(section, register=register), [])

    def test_each_run_states_whether_it_was_recomputed(self):
        self.assertEqual([(row["state"], len(row["episodes"])) for row in self.section["runs"]], [("data_unavailable", 0), ("data_unavailable", 0), ("available", 6)])

    def test_the_choice_follows_the_stored_classification(self):
        clean = self.outputs[self.runs[-1]][reconstruction.CLASSIFICATION]["output"]["value"]["abos"]
        found = self.section["runs"][-1]["episodes"]
        self.assertEqual([item["index"] for item in found if item["group"] == "clean"], clean[:3])
        self.assertEqual([item["index"] for item in found if item["group"] == "not_clean"], [index for index in range(max(clean)) if index not in clean][:3])

    def test_the_stored_group_agrees_with_the_recomputed_overlaps(self):
        # The classification looks from the back-off start to the derived end, which is shorter than the episode shown.
        for item in self.section["runs"][-1]["episodes"]:
            at = {part["boundary"]: part["cycle"] for part in item["boundaries"]}
            inside = [part for part in item["overlaps"] if part["start"] < at["derived_end"] and part["end"] > at["backoff_start"]]
            self.assertEqual(bool(inside), item["group"] == "not_clean", item["id"])

    def test_the_cited_lines_are_the_native_trace_s(self):
        self.assertEqual(self.bound(self.section), [])
        run, episodes, durations = lambda s: s["runs"][-1], lambda s: s["runs"][-1]["episodes"], lambda s: s["runs"][-1]["durations"]
        part = lambda s, name: next(item for episode in episodes(s) for item in episode["boundaries"] + episode["overlaps"] if name in (item.get("boundary"), item.get("kind")))
        length = {item["name"]: item["cycles"] for item in durations(self.section)}
        other = lambda s: next(row["id"] for row in episodes(s)[0]["commands"]["rows"] if row["command"] != "RFMab")
        edits = {"differs from the native trace": lambda s: episodes(s)[0]["commands"]["rows"][0].update(cycle=1),
                 "the choice does not follow": lambda s: episodes(s).pop(0), "choice does not follow from the stored": lambda s: episodes(s).pop(), "does not follow from the stored classification": lambda s: episodes(s)[-1].update(index=episodes(s)[-1]["index"] + 1),
                 "and the episodes it covers": lambda s: episodes(s).reverse(), "from the stored classification and the episodes": lambda s: run(s).update(episodes=episodes(s)[:3]), "state another definition or rule": lambda s: s.update(per_group=2),
                 "state does not follow": lambda s: s["runs"][0].update(state="available"), "runs differ": lambda s: s["runs"].pop(), "the reconstructed runs differ": lambda s: s["runs"][0].update(configuration="another"),
                 "the durations are not those": lambda s: durations(s).pop(), "560 in the register and 561 in the document": lambda s: durations(s)[1].update(cycles=561),
                 "how tRFM was derived differs": lambda s: durations(s)[1].update(printed_by_run=None), "how tRFC was derived": lambda s: durations(s)[0].update(source="another line"),
                 "what the register says about tRFM differs": lambda s: durations(s)[1].update(register_binding=None), "what the register says about tRFC": lambda s: durations(s)[0]["rule"].update(verification="conflicting"),
                 "is not tRFM after its RFMab": lambda s: part(s, "derived_end").update(cycle=part(s, "derived_end")["cycle"] - length["tRFM"] + length["tRFC"]), "not tRFM after": lambda s: part(s, "derived_end_rank").update(command=other(s)),
                 "is not a REFab interval of tRFC": lambda s: part(s, "refab_busy").update(end=part(s, "refab_busy")["start"] + length["tRFM"]), "an episode differs from the recomputed one": lambda s: part(s, "alert").update(text="another wording")}
        for expected, change in edits.items():
            changed = copy.deepcopy(self.section)
            change(changed)
            with self.subTest(case=expected):
                self.assertTrue(any(expected in problem for problem in self.bound(changed)), self.bound(changed))

    def test_the_section_is_judged_by_the_recomputation_and_the_register_it_is_given(self):
        run, register = self.runs[-1], copy.deepcopy(self.register)
        next(item for item in register["parameter"] if item["id"] == "tRFM")["binding"][0]["value"] = 559
        self.assertTrue(any("tRFM is 560 cycles in the recomputation, 559 in the register and 560 in the document" in problem for problem in self.bound(self.section, register=register)))
        self.assertEqual(self.bound(self.section, found={}), [f"episodes of {run}: nothing was recomputed from the native evidence"])
        first = self.found[run]["episodes"][3]["index"]
        fewer = {run: self.found[run] | {"covered": [index for index in self.found[run]["covered"] if index != first]}}
        self.assertEqual(self.bound(self.section, found=fewer), [f"episodes of {run}: the choice does not follow from the stored classification and the episodes it covers"])

    def test_a_group_with_fewer_episodes_than_the_rule_takes_must_show_them_all(self):
        run = self.runs[-1]
        kept = self.found[run]["episodes"][3]["index"]
        clean = self.outputs[run][reconstruction.CLASSIFICATION]["output"]["value"]["abos"]
        few = {run: self.found[run] | {"covered": [*clean, kept], "episodes": self.found[run]["episodes"][:4]}}
        short = copy.deepcopy(self.section)
        del short["runs"][-1]["episodes"][4:]
        self.assertEqual(self.bound(short, found=few), [])
        del short["runs"][-1]["episodes"][3]
        self.assertTrue(any("the choice does not follow" in problem for problem in self.bound(short, found=few)))

    def test_a_changed_definition_shows_no_episode(self):
        changed = compare.definitions() | {"timing": "0" * 64}
        with mock.patch.object(compare, "definitions", lambda: changed):
            document = view_model.build(CAPSULE, check=self.check)
        row = document["episodes"]["runs"][-1]
        self.assertEqual((row["state"], row["differing_definitions"], row["episodes"]), ("definition_mismatch", ["timing"], []))
        self.assertTrue(any("state does not follow" in problem for problem in self.bound(self.section, current=changed)))

    def test_a_document_that_leaves_the_section_out_is_refused(self):
        self.assertIn("the reconstructed episodes are left out", self.bound_document(self.document | {"episodes": None}))
        self.assertNotIn("the reconstructed episodes are left out", self.bound_document(self.document | {"episodes": None}, "terminal_report"))

    def bound_document(self, document, profile="page"):
        return view_model.binding_problems(document, CAPSULE, ROOT / "runs/workbench/capsules" / CAPSULE.name, self.check, self.found, profile)

    def test_a_document_cannot_state_its_own_native_verification(self):
        changed = copy.deepcopy(self.document)
        changed["check"]["native_verification"][-1]["state"] = "unavailable"
        changed["episodes"]["runs"][-1].update(state="data_unavailable", durations=[], episodes=[])
        self.assertEqual(view_model.problems(changed), [])
        found = self.bound_document(changed)
        self.assertTrue(any("the recorded check differs" in problem for problem in found) and any("the state does not follow" in problem for problem in found), found)

    def test_a_terminal_report_reads_no_native_evidence(self):
        with mock.patch.object(reconstruction, "established", side_effect=AssertionError("native evidence was read")):
            document = view_model.build(CAPSULE, check=self.check, profile="terminal_report")
        self.assertEqual((document["episodes"], [item["section"] for item in document["omitted"]]), (None, ["episodes"]))
        same = {key: value for key, value in document.items() if key not in ("episodes", "omitted", "generated_at", "check")}
        self.assertEqual(same, {key: self.document[key] for key in same})
        self.assertTrue(any("the page profile does not allow" in problem for problem in view_model.problems(document)))

    def test_a_classification_that_differs_stops_the_page(self):
        with mock.patch.object(reconstruction.evidence, "text_events", lambda *_: iter(())), mock.patch("episodes.run_abo_recovery", lambda run: {"episode_records": [], "timing": TIMING}), \
                mock.patch("abo_analysis.recovery_classification", lambda *_: {"pairs": {"derived_end": {"abos": [0]}}}), self.assertRaisesRegex(evidence.EvidenceError, "recomputed classification differs"):
            reconstruction.recompute(self.runs[-1], [1], {}, (evidence.CACHE["enabled"], evidence.EVENT_CACHE))

    def test_a_sealed_configuration_with_other_durations_stops_the_page(self):
        sealed = json.loads((CAPSULE / f"configuration/{self.runs[-1]}.json").read_text())
        timing = {name: {"cycles": item["cycles"], "evidence_class": "config_derived", "source": "", "printed_by_run": None} for name, item in ((part["name"], part) for part in self.found[self.runs[-1]]["durations"])}
        for changes in ({"MemorySystem/DRAM/RFM/BRC": "4"}, {"MemorySystem/DRAM/impl": "DDR5"}):
            with self.subTest(changes=changes), mock.patch.object(reconstruction.evidence, "text_events", lambda *_: iter(())), mock.patch("episodes.run_abo_recovery", lambda run: {"episode_records": [], "timing": timing}), \
                    mock.patch("abo_analysis.recovery_classification", lambda *_: {"pairs": {"derived_end": {"abos": []}}}), self.assertRaisesRegex(evidence.EvidenceError, "the sealed configuration gives other durations"):
                reconstruction.recompute(self.runs[-1], [], sealed | changes, (evidence.CACHE["enabled"], evidence.EVENT_CACHE))


if __name__ == "__main__":
    unittest.main()
