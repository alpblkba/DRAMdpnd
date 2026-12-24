"""View model: content package, document validation over the shared fixtures, and binding to the stored capsule (docs/contracts/view-model.md)."""

import copy
import json
import re
import sys
import tomllib
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import capsule  # noqa: E402
import reconstruction  # noqa: E402
import rules  # noqa: E402
import view_model  # noqa: E402

FIXTURES = ROOT / "tests/fixtures/view-model"
CAPSULE = ROOT / "runs/capsules/e1-refs-sweep/20261222T022145Z-fb36446bdfbd"
PAGE = ROOT / "runs/workbench/capsules" / CAPSULE.name


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def edited(document, edits):
    """The document with a list of edits applied: each names a path and either a value to set or that the item is removed."""
    document = copy.deepcopy(document)
    for edit in edits:
        *parents, last = edit["path"]
        target = document
        for part in parents:
            target = target[part]
        if edit.get("remove"):
            del target[last]
        else:
            target[last] = copy.deepcopy(edit["set"])
    return document


class Content(unittest.TestCase):
    def test_every_value_the_generator_may_emit_has_a_vocabulary_entry(self):
        axes = view_model.load_content()["vocabulary"]["axis"]
        for axis, values in view_model.ENUMS.items():
            if axis not in view_model.UNLABELLED:
                self.assertLessEqual(set(values), set(axes[axis]), axis)
        import compare
        import episodes
        measures = compare.MEASURES | compare.EPISODE_MEASURES | compare.REQUEST_MEASURES | compare.ANALYSIS_MEASURES
        self.assertEqual(set(axes["measure"]), set(measures))
        self.assertLessEqual({spec["window"] for spec in measures.values()}, set(axes["window"]))
        self.assertEqual(set(axes["boundary"]), set(episodes.BOUNDARIES))
        self.assertEqual(set(axes["overlap"]), {"refab_busy", "other_rfmab_busy"})
        for _, family, population, window, fields, columns, _ in view_model.DETAILS:
            self.assertIn(family, axes["measure"])
            self.assertIn(population, axes["population"])
            self.assertIn(window, axes["window"])
            for _, name, unit in fields:
                self.assertTrue(name in axes["statistic"] or name in axes["column"], name)
                self.assertIn(unit, axes["unit"])
            for name, unit in columns or ():
                self.assertIn(name, axes["column"])
                self.assertIn(unit, axes["unit"])

    def test_entries_are_complete_drafts(self):
        package = view_model.load_content()
        self.assertRegex(package["vocabulary"]["version"] + " " + package["glossary"]["version"], r"^\d+\.\d+ \d+\.\d+$")
        entries = [entry for axis in package["vocabulary"]["axis"].values() for entry in axis.values()]
        self.assertTrue(all(set(entry) == {"technical", "plain", "explanation", "review"} for entry in entries))
        terms = list(package["glossary"]["term"].values())
        self.assertTrue(all(set(entry) == {"technical", "plain", "definition", "rules", "review"} for entry in terms))
        self.assertTrue(all(entry["review"] == "draft" and all(value for key, value in entry.items() if key != "rules") for entry in entries + terms))

    def test_statistic_and_claim_labels_are_the_contract_s(self):
        axes = view_model.load_content()["vocabulary"]["axis"]
        self.assertEqual({key: entry["plain"] for key, entry in axes["statistic"].items()}, {"min": "Shortest", "median": "Median", "mean": "Mean", "max": "Longest", "count": "Episodes"})
        self.assertEqual({key: entry["plain"] for key, entry in axes["claim_level"].items()}, {"controlled": "Like-for-like comparison", "exploratory": "Informal comparison"})
        self.assertEqual(len({axes["measure"][name]["plain"] for name in ("recovery_latency", "alert_latency", "request_latency")}), 3)

    def test_glossary_terms_cite_registered_rules_and_say_when_a_rule_is_pending(self):
        verification = {rule["id"]: rule["verification"] for rule in rules.load()["rule"]}
        for name, entry in view_model.load_content()["glossary"]["term"].items():
            with self.subTest(term=name):
                self.assertLessEqual(set(entry["rules"]), set(verification))
                pending = any(verification[rule] == "pending" for rule in entry["rules"])
                self.assertEqual(pending, "comes from published descriptions and has not been checked against the DDR5 standard" in entry["definition"])

    def test_details_name_only_glossary_terms(self):
        terms = set(view_model.load_content()["glossary"]["term"])
        self.assertLessEqual({term for item in view_model.DETAILS for term in item[-1]} | {"controller_cycle"} | set(reconstruction.TERMS), terms)


class DocumentValidation(unittest.TestCase):
    def test_the_synthetic_document_is_valid(self):
        document = fixture("synthetic")
        self.assertEqual(view_model.problems(document), [])
        self.assertTrue(all("synthetic" in item["output_key"] for item in document["measures"]) and all("synthetic" in run["configuration"] for run in document["runs"]))
        self.assertEqual((len(document["runs"]), len(document["comparisons"])), (4, 3))

    def test_every_case_is_judged_as_recorded(self):
        for name in ("structural", "scientific"):
            data = fixture(name)
            for case in data["cases"]:
                with self.subTest(file=name, case=case["name"]):
                    found = view_model.problems(edited(fixture("synthetic"), case["edits"]))
                    self.assertEqual(not found, case["valid"], found[:3])
                    if not case["valid"]:
                        self.assertTrue(any(case["expect"] in problem for problem in found), found[:3])

    def test_scientific_cases_pass_the_structural_layer(self):
        for case in fixture("scientific")["cases"]:
            document = edited(fixture("synthetic"), case["edits"])
            with self.subTest(case=case["name"]):
                self.assertEqual(view_model.structure_problems(document) or view_model.reference_problems(document), [])

    def test_adversarial_documents_differ_from_their_twins_only_in_the_stated_strings(self):
        for case in fixture("adversarial")["cases"]:
            with self.subTest(case=case["name"]):
                self.assertEqual([edit["path"] for edit in case["hostile"]], [edit["path"] for edit in case["benign"]])
                for side in ("hostile", "benign"):
                    self.assertEqual(view_model.problems(edited(fixture("synthetic"), case[side])), [])

    def test_all_problems_are_reported_together(self):
        document = edited(fixture("synthetic"), [{"path": ["extra"], "set": 1}, {"path": ["generated_at"], "set": 5}, {"path": ["runs", 0, "artifact"], "remove": True}])
        self.assertEqual(len(view_model.problems(document)), 3)

    def test_the_caller_s_profile_decides_what_a_document_may_leave_out(self):
        whole, stated = fixture("synthetic"), [{"section": "episodes", "reason": "Synthetic reason."}]
        left, silent = whole | {"episodes": None, "omitted": stated}, whole | {"episodes": None}
        judge = lambda document, profile: [problem for problem in view_model.problems(document, profile) if "leaves out" in problem]
        self.assertEqual((judge(whole, "page"), judge(whole, "terminal_report"), judge(left, "terminal_report")), ([], [], []))
        refused = "the document leaves out episodes, which the page profile does not allow"
        self.assertEqual((judge(left, "page"), judge(silent, "page")[0]), ([refused], refused))
        self.assertEqual(judge(silent, "terminal_report"), ["the document leaves out episodes and states that it leaves out nothing"])
        self.assertEqual(judge(whole | {"omitted": stated}, "terminal_report"), ["the document leaves out nothing and states that it leaves out episodes"])
        with self.assertRaises(KeyError):
            view_model.problems(whole, "everything")

    def test_no_statement_lets_another_section_be_left_out(self):
        document = fixture("synthetic")
        for section in set(view_model.SCHEMA) - {"episodes", "omitted", "view_model_version"}:
            for omitted in ([{"section": section, "reason": "Synthetic reason."}], [{"section": "episodes", "reason": "Synthetic reason."}, {"section": section, "reason": "Synthetic reason."}]):
                for changed in (document | {"omitted": omitted}, document | {"omitted": omitted, section: None}, {key: value for key, value in (document | {"omitted": omitted}).items() if key != section}):
                    for profile in view_model.PROFILES:
                        self.assertTrue(view_model.problems(changed, profile), (section, profile))

    def test_no_omission_metadata_opens_a_profile_that_forbids_the_omission(self):
        for omitted in ([], [{"section": "episodes", "reason": ""}], [{"section": "episodes", "reason": "allowed by the page profile"}] * 2, [{"section": "", "reason": ""}], [{"section": "terminal_report", "reason": "terminal_report"}]):
            self.assertTrue(view_model.problems(fixture("synthetic") | {"episodes": None, "omitted": omitted}), omitted)

    def test_non_documents_are_problems(self):
        for value in (None, [], "text", 3):
            self.assertTrue(view_model.problems(value))

    def test_user_and_host_names_are_found_without_being_repeated(self):
        for name, target in (("synthetic-operator", "getpass.getuser"), ("synthetic-machine.local", "socket.gethostname")):
            with mock.patch(f"view_model.{target}", lambda name=name: name):
                found = view_model.privacy_problems({"text": f"made by {name}"})
            self.assertEqual(len([problem for problem in found if "name" in problem]) > 0, True)
            self.assertFalse(any(name in problem for problem in found))


class Display(unittest.TestCase):
    def test_conversion_is_exact_decimal_with_half_even_rounding(self):
        self.assertEqual(view_model.nanoseconds(625, 625), "390.6")
        self.assertEqual(view_model.nanoseconds(1, 250), "0.2")
        self.assertEqual(view_model.nanoseconds(3, 250), "0.8")
        self.assertEqual(view_model.nanoseconds(1185, 625), "740.6")
        self.assertEqual(view_model.rounded(2554.05), str(Decimal("2554.05").quantize(Decimal("0.1"), "ROUND_HALF_EVEN")))
        self.assertEqual(view_model.display(625, "cycle", None)["secondary"], None)
        self.assertEqual(view_model.display(None, "cycle", 625), {"primary": None, "secondary": None, "conversion": None, "note": None})

    def test_an_unknown_reason_is_shown_verbatim_and_unclassified(self):
        self.assertEqual(view_model.reason("storms", "inconclusive", "a new text"), {"reason_class": "unclassified", "text": "a new text", "engine_recorded": True})
        self.assertEqual(view_model.reason("storms", "inconclusive", None), {"reason_class": "evidence_insufficient", "text": view_model.NO_REASON, "engine_recorded": False})
        self.assertIsNone(view_model.reason("storms", "observed", None))


@needs("evidence", CAPSULE.is_dir(), "the e1-refs-sweep capsule is not on this machine")
class RealCapsule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The seal is checked in full; the native comparison is left to `capsule check`, which takes longer than the rest of this module.
        cls.check = capsule.check(CAPSULE, identity=lambda run: None)
        cls.document = view_model.build(CAPSULE, check=cls.check)
        cls.outputs = {run["run_id"]: json.loads((CAPSULE / f"outputs/{run['run_id']}.json").read_text()) for run in cls.document["runs"]}

    def test_it_passes_both_layers_and_keeps_every_sealed_value(self):
        self.assertEqual(view_model.problems(self.document) + view_model.binding_problems(self.document, CAPSULE, PAGE, self.check, {}), [])
        checked = 0
        for item in view_model.all_quantities(self.document):
            if item["kind"] == "setting" or item["status"] != "observed":
                continue
            stored = self.outputs[item["source"]["run_id"]][item["source"]["key"]]["output"]
            for part in item["key"]["field"].split("."):
                stored = stored[part]
            self.assertEqual((type(item["value"]), item["value"]), (type(stored), stored), item["id"])
            checked += 1
        self.assertGreater(checked, 100)

    def test_every_output_that_is_not_observed_has_a_class(self):
        expected = {(run, key) for run, outputs in self.outputs.items() for key, entry in outputs.items() if entry["output"]["status"] != "observed"}
        found = {(row["run_id"], row["output_key"]): row["reason"]["reason_class"] for row in self.document["outputs"] if row["reason"]}
        self.assertEqual(set(found), expected)
        self.assertEqual({key: value for (_, key), value in found.items()}, {"refresh_collision": "parameter_missing", "mitigation_work.bank_exclusivity": "evidence_insufficient", "mitigation_work.per_storm": "evidence_insufficient", "storms": "evidence_insufficient"})
        self.assertNotIn("unclassified", found.values())

    def test_the_pair_without_a_contract_is_reported(self):
        missing = [pair["statement"] for pair in self.document["coverage"]["pairs"] if pair["comparison"] is None]
        self.assertEqual(missing, ["No comparison contract for E2_abo_debug and E4_abo_debug"])
        self.assertIn(missing[0], self.document["charts"][0]["caption"])
        self.assertEqual(self.document["charts"][0]["claim_level"], "exploratory")

    def test_runs_with_one_instance_have_different_keys(self):
        medians = [row["quantities"][2] for row in self.document["measures"][0]["per_run"]]
        self.assertEqual(len({item["key"]["instance_sha256"] for item in medians}), 1)
        self.assertEqual(len({item["id"] for item in medians}), 3)

    def test_settings_come_from_the_sealed_configuration_and_agree_with_the_register(self):
        self.assertEqual([run["settings"][0]["value"] for run in self.document["runs"]], [1, 2, 4])
        self.assertEqual({(run["settings"][0]["evidence_class"], run["settings"][0]["parameter_class"]) for run in self.document["runs"]}, {("config_derived", "P1")})
        with mock.patch.object(view_model, "register_binding", lambda *_: {"parameter": "R", "value": 3}), self.assertRaisesRegex(view_model.ViewModelError, "binding says 3"):
            view_model.build(CAPSULE, check=self.check)

    def test_a_changed_definition_hides_its_text(self):
        import compare
        changed = compare.definitions() | {"recovery_latency": "0" * 64, "episode:abo_recovery": "0" * 64}
        with mock.patch.object(compare, "definitions", lambda: changed):
            document = view_model.build(CAPSULE, check=self.check)
        first, other = document["measures"][0], next(item for item in document["measures"] if item["family"] == "alert_latency")
        self.assertEqual((first["definition"]["text"], first["definition"]["note"], first["boundaries"]), (None, view_model.DEFINITION_UNAVAILABLE, None))
        self.assertIsNotNone(other["definition"]["text"])

    def test_boundaries_carry_relation_and_provisional_mapping(self):
        sides = next(item for item in self.document["measures"] if item["output_key"] == "recovery_latency.derived_end")["boundaries"]
        self.assertEqual([(sides[key]["name"], sides[key]["relation"], sides[key]["provisional"]) for key in ("start", "end")], [("backoff_start", "observed", True), ("derived_end", "derived", False)])

    def test_binding_finds_every_kind_of_departure_from_the_capsule(self):
        place = ["measures", 0, "per_run", 0, "quantities", 1]
        cases = {"value differs": [place + ["value"], 626], "a whole number turned into a float": [place + ["value"], 625.0], "instance, status or reason": [place + ["key", "instance_sha256"], "0" * 64], "exclusions differ": [place + ["scope", "excluded"], []], "displayed form": [place + ["display", "secondary"], "390.7 ns"],
                 "is not a sealed file": [place + ["source", "file"], "outputs/none.json"], "source key does not exist": [place + ["source", "key"], "none"], "sealed configuration": [["runs", 0, "settings", 0, "value"], 2], "register at capsule time differs": [["sources", "register_at_capsule_time", "version"], 9],
                 "limitation statements differ": [["statements", 0, "text"], "reworded"], "comparison": [["comparisons", 0, "fields", 0, "note"], "reworded"], "directory does not exist": [["runs", 0, "directory"], "runs/none"], "run-level page": [["handoff", "legacy_page"], "javascript:void"],
                 "records differ": [["measures", 7, "per_run", 0, "records", "rows", 0, 0], 99], "author's notes record": [["annotations", "documentation"], "complete"], "output list": [["outputs", 0, "status"], "not_observed"], "capsule identity": [["sources", "capsule", "manifest_sha256"], "0" * 64],
                 f"none of {self.document['runs'][0]['run_id']} is not a sealed output": [["outputs"], [*self.document["outputs"], self.document["outputs"][0] | {"output_key": "none"}]], "the set of pairs differs": [["comparisons"], self.document["comparisons"][:-1]], "statement source none.json is not a sealed file": [["statements", 0, "source", "file"], "none.json"],
                 "the current register is not the one": [["sources", "register_current", "sha256"], "0" * 64], "the runs differ from the capsule": [["runs"], self.document["runs"][:-1]], f"run {self.document['runs'][0]['run_id']} differs from the capsule": [["runs", 0, "evidence_status"], "UNVERIFIED"],
                 "its source does not match its key": [place + ["key", "output_key"], "none"], f"in {self.document['runs'][0]['run_id']}: status differs from the sealed output": [["measures", 0, "per_run", 0, "status"], "not_observed"], "field value.none does not exist": [place + ["key", "field"], "value.none"]}
        for expected, (path, value) in cases.items():
            with self.subTest(case=expected):
                found = view_model.binding_problems(edited(self.document, [{"path": path, "set": value}]), CAPSULE, PAGE, self.check, {})
                self.assertTrue(found)
                if expected != "a whole number turned into a float":
                    self.assertTrue(any(expected in problem for problem in found), found[:3])

    def test_a_document_with_a_problem_is_not_returned(self):
        content = view_model.load_content()
        del content["vocabulary"]["axis"]["status"]["not_modeled"]
        with self.assertRaisesRegex(view_model.ViewModelError, "vocabulary has no entry for status not_modeled"):
            view_model.build(CAPSULE, check=self.check, content=content)
        with self.assertRaisesRegex(view_model.ViewModelError, "capsule is INVALID"):
            view_model.build(CAPSULE, check=self.check | {"status": "INVALID", "issues": ["synthetic issue"]})

    def test_nothing_from_the_run_metadata_command_or_this_machine_is_carried(self):
        text = json.dumps(self.document)
        self.assertNotIn(str(Path.home()), text)
        self.assertNotRegex(text, r"docker|--mount|/work\b")
        self.assertLess(len(text), 3 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
