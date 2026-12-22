import copy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import test_suite_isolation  # noqa: E402,F401
import rules  # noqa: E402

BASE = {
    "register": {"module": "test", "version": 1},
    "source": [{"id": "tree", "kind": "simulator_tree", "revision": "abc1234"}, {"id": "std", "kind": "jedec_standard", "revision": "to confirm"}],
    "rule": [
        {"id": "a.pending", "version": 1, "defined_by": "jedec", "verification": "pending", "implementation": [{"tree": "tree", "locator": "x.cpp:1", "relation": "unknown"}]},
        {"id": "a.verified", "version": 1, "defined_by": "controller_policy", "verification": "verified", "verified_against": ["tree"], "primary": [{"source": "tree", "locator": "x.cpp:2"}]},
        {"id": "a.derived", "version": 1, "defined_by": "first_principles", "verification": "derived", "assumptions": ["periodic"]},
    ],
    "parameter": [{"id": "N", "rule": "a.verified", "unit": "ACT", "binding": [{"tree": "tree", "experiment": "x", "configurations": ["c"], "value": 1, "provenance": ["config_derived"]}]}],
}


def problems(change=None, files=()):
    register = copy.deepcopy(BASE)
    if change:
        change(register)
    return rules.check(register, files)


class RegisterChecks(unittest.TestCase):
    def test_the_project_register_passes_with_its_citations_and_e1_timing(self):
        self.assertEqual(rules.check(rules.load(), rules.cited_files(), ROOT / "experiments/e1"), [])

    def test_a_minimal_register_passes(self):
        self.assertEqual(problems(), [])

    def test_ids_are_unique(self):
        self.assertIn("rule a.pending: duplicate id", problems(lambda r: r["rule"].append(dict(r["rule"][0]))))

    def test_versions_are_integers(self):
        self.assertIn("rule a.pending: version must be an integer", problems(lambda r: r["rule"][0].update(version="1")))

    def test_field_values_come_from_their_vocabularies(self):
        def change(r):
            r["rule"][0]["defined_by"] = "simulator"
            r["rule"][1]["verification"] = "checked"
            r["rule"][0]["implementation"][0]["relation"] = "matches"
            r["parameter"][0]["binding"][0]["provenance"] = ["guess"]
            r["source"][0]["kind"] = "blog"
        found = problems(change)
        for text in ("defined_by 'simulator'", "verification 'checked'", "relation 'matches'", "provenance classes", "kind 'blog'"):
            self.assertTrue(any(text in item for item in found), text)

    def test_verified_needs_a_revision_and_a_primary_locator_without_a_gap(self):
        message = "rule a.verified: verified needs verified_against and a primary locator without a gap"
        self.assertIn(message, problems(lambda r: r["rule"][1].pop("verified_against")))
        self.assertIn(message, problems(lambda r: r["rule"][1]["primary"][0].update(locator="x.cpp; line to record")))
        self.assertIn(message, problems(lambda r: r["rule"][1]["primary"][0].update(locator="Section 3; to confirm")))

    def test_derived_needs_first_principles_or_analysis_and_assumptions(self):
        message = "rule a.derived: derived needs defined_by first_principles or analysis and a nonempty assumptions list"
        self.assertIn(message, problems(lambda r: r["rule"][2].update(defined_by="jedec")))
        self.assertIn(message, problems(lambda r: r["rule"][2].update(assumptions=[])))

    def test_normative_content_needs_a_verified_jedec_rule_and_one_of_its_clause_locators(self):
        message = "parameter N: normative content needs a verified jedec rule and a normative_locator that is one of its clause locators"

        def clause(r):
            r["source"][1]["revision"] = "rev B"
            r["rule"].append({"id": "a.clause", "version": 1, "defined_by": "jedec", "verification": "verified", "verified_against": ["std"], "primary": [{"source": "std", "locator": "clause 1.2"}]})
            r["parameter"][0]["rule"] = "a.clause"

        def normative(locator="clause 1.2", provenance=False, **extra):
            def change(r):
                clause(r)
                if provenance:
                    r["parameter"][0]["binding"][0]["provenance"].append("normative_specification")
                else:
                    r["parameter"][0]["normative_value"] = 1
                if locator is not None:
                    r["parameter"][0]["normative_locator"] = locator
                r["parameter"][0].update(extra)
            return change
        self.assertNotIn(message, problems(normative()))
        self.assertNotIn(message, problems(normative(provenance=True)))
        self.assertIn(message, problems(normative(locator=None)))
        self.assertIn(message, problems(normative(locator="clause 9.9")))
        self.assertIn(message, problems(normative(provenance=True, locator="clause 9.9")))
        self.assertIn(message, problems(normative(rule="a.pending")))
        # A verified controller policy carries no normative value, whatever its locator.
        self.assertIn(message, problems(lambda r: r["parameter"][0].update(normative_value=1, normative_locator="x.cpp:2")))
        self.assertIn(message, problems(lambda r: r["parameter"][0]["binding"][0]["provenance"].append("normative_specification")))

    def test_verified_rules_cite_registered_sources_of_a_fitting_kind_with_a_revision(self):
        self.assertIn("rule a.verified: verified_against 'other' is not a registered source", problems(lambda r: r["rule"][1].update(verified_against=["tree", "other"])))
        self.assertIn("rule a.verified: verified needs verified_against and a primary locator without a gap", problems(lambda r: r["rule"][1].update(verified_against="tree")))
        self.assertIn("rule a.verified: verified_against tree has no identified revision", problems(lambda r: r["source"][0].update(revision="to record")))
        self.assertIn("rule a.verified: verified_against tree has no identified revision", problems(lambda r: r["source"][0].pop("revision")))
        self.assertIn("rule a.verified: primary source 'std' is not in verified_against", problems(lambda r: r["rule"][1]["primary"].append({"source": "std", "locator": "clause 1"})))
        self.assertIn("rule a.verified: a mechanism_paper rule cannot be verified against simulator_tree source tree", problems(lambda r: r["rule"][1].update(defined_by="mechanism_paper")))

    def test_a_jedec_rule_is_never_verified_against_a_simulator_source(self):
        self.assertIn("rule a.verified: a jedec rule cannot be verified against simulator_tree source tree", problems(lambda r: r["rule"][1].update(defined_by="jedec")))
        self.assertIn("rule a.pending: a jedec rule cannot be verified against simulator_tree source tree",
                      problems(lambda r: r["rule"][0].update(verification="verified", verified_against=["tree"], primary=[{"source": "tree", "locator": "x.cpp:1"}], implementation=[])))

    def test_dependencies_name_other_registered_rules_without_cycles(self):
        self.assertIn("rule a.derived: depends_on 'a.missing' is not another registered rule", problems(lambda r: r["rule"][2].update(depends_on=["a.missing"])))
        self.assertIn("rule a.derived: depends_on 'a.derived' is not another registered rule", problems(lambda r: r["rule"][2].update(depends_on=["a.derived"])))

        def loop(r):
            r["rule"][2]["depends_on"] = ["a.verified"]
            r["rule"][1]["depends_on"] = ["a.derived"]
        found = problems(loop)
        self.assertIn("rule a.derived: depends_on forms a cycle", found)
        self.assertIn("rule a.verified: depends_on forms a cycle", found)
        self.assertEqual(problems(lambda r: r["rule"][2].update(depends_on=["a.verified", "a.pending"])), [])

    def test_a_rule_names_only_registered_parameters(self):
        self.assertEqual(problems(lambda r: r["rule"][0].update(parameters=["N"])), [])
        self.assertIn("rule a.pending: parameter 'tXYZ' is not a registered parameter", problems(lambda r: r["rule"][0].update(parameters=["N", "tXYZ"])))

    def test_parameter_references_and_bindings_are_complete(self):
        self.assertIn("parameter N: rule a.missing is not registered", problems(lambda r: r["parameter"][0].update(rule="a.missing")))
        self.assertIn("parameter N: unit is missing", problems(lambda r: r["parameter"][0].pop("unit")))
        self.assertIn("parameter N: binding tree std has no identified revision", problems(lambda r: r["parameter"][0]["binding"][0].update(tree="std")))
        self.assertIn("parameter N: a binding names its experiment and a numeric value", problems(lambda r: r["parameter"][0]["binding"][0].pop("experiment")))
        self.assertIn("parameter N: a binding names its experiment and a numeric value", problems(lambda r: r["parameter"][0]["binding"][0].update(value="1")))

    def test_two_bindings_for_one_configuration_are_rejected_even_with_equal_values(self):
        message = "parameter N: c of x on tree has more than one binding"
        for value in (1, 2):
            self.assertIn(message, problems(lambda r, value=value: r["parameter"][0]["binding"].append({"tree": "tree", "experiment": "x", "configurations": ["d", "c"], "value": value, "provenance": ["config_derived"]})))
        self.assertNotIn(message, problems(lambda r: r["parameter"][0]["binding"].append({"tree": "tree", "experiment": "y", "configurations": ["c"], "value": 2, "provenance": ["config_derived"]})))

    def test_an_implementation_of_a_pending_rule_has_unknown_relation(self):
        self.assertIn("rule a.pending: an implementation of a pending rule has relation unknown, not conforms", problems(lambda r: r["rule"][0]["implementation"][0].update(relation="conforms")))


class Citations(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def test_every_citation_resolves_and_the_reverse_index_is_computed(self):
        doc = self.folder / "contract.md"
        doc.write_text("The predicate follows `rule:a.pending`.\n\nAlso `rule:a.missing`.\n")
        self.assertEqual(problems(files=[doc]), [f"{doc}:3: rule:a.missing is not registered"])
        self.assertEqual(rules.pending(BASE, [doc]), [("a.pending", "jedec", [f"{doc}:1"])])
        doc.write_text("Nothing cited.\n")
        self.assertEqual(rules.pending(BASE, [doc]), [("a.pending", "jedec", [])])


class TimingDrift(unittest.TestCase):
    def test_a_binding_that_differs_from_the_derived_timing_is_drift(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        shutil.copy(ROOT / "experiments/e1/A_abo.yaml", folder / "A_abo.yaml")
        register = rules.load()
        self.assertEqual(rules.drift(register, folder), [])
        next(p for p in register["parameter"] if p["id"] == "tRFM")["binding"][0]["value"] = 559
        self.assertEqual(rules.drift(register, folder), ["drift: tRFM for A_abo: register 559, episodes.py 560"])
        for parameter in register["parameter"]:
            parameter["binding"] = [b for b in parameter.get("binding", []) if parameter["id"] != "tRP"]
        self.assertIn("drift: tRP for A_abo has no register binding (episodes.py derives 58)", rules.drift(register, folder))
        # Two bindings for one configuration are ambiguous: drift names both values instead of keeping the last one.
        register = rules.load()
        tRFM = next(p for p in register["parameter"] if p["id"] == "tRFM")
        tRFM["binding"].append(dict(tRFM["binding"][0], value=559, configurations=["A_abo"]))
        self.assertEqual(rules.drift(register, folder), ["drift: tRFM for A_abo has conflicting register bindings [559, 560]"])


if __name__ == "__main__":
    unittest.main()
