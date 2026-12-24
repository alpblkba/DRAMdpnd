"""Synthetic records, registers, experiments and capsules only. The definitions, values and predicates are invented for the tests and encode no expectation of the study."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import test_suite_isolation  # noqa: E402,F401
import atlas  # noqa: E402
import capsule  # noqa: E402
import evidence  # noqa: E402
import measures  # noqa: E402
import rules  # noqa: E402
from compare import flatten_yaml  # noqa: E402

DEFINITIONS = {"test_in": {"version": "0.1", "role": "input", "value": "an invented input"}, "test_out": {"version": "0.1", "role": "output", "value": "an invented output"},
               "abo_storm": {"version": "1", "role": "output", "value": "an invented segmentation"}}
REGISTER = '''[register]
version = 1
contract = "0.3"

[[source]]
id = "sim@abc1234"
kind = "simulator_tree"
revision = "abc1234"

[[source]]
id = "other@fff0000"
kind = "simulator_tree"
revision = "fff0000"

[[source]]
id = "paper"
kind = "paper"
revision = "to record"

[[source]]
id = "copy"
kind = "paper"
revision = "to record"

[[source]]
id = "apart"
kind = "paper"
revision = "to record"

[[source]]
id = "blank"
kind = "paper"
revision = "to record"

[[rule]]
id = "j.pending"
version = 1
defined_by = "jedec"
verification = "pending"
decides = "an invented question"
  [[rule.secondary]]
  source = "paper"
  locator = "page 1"
  independent_of = "unknown: invented"
  [[rule.secondary]]
  source = "copy"
  locator = "page 2"
  independent_of = "dependent: invented, copies the table of sim@abc1234"
  [[rule.secondary]]
  source = "apart"
  locator = "page 3"
  independent_of = "independent: invented, of sim@abc1234"
  [[rule.secondary]]
  source = "blank"
  locator = "page 4"
  independent_of = ""
  [[rule.implementation]]
  tree = "sim@abc1234"
  behavior = "invented"
  locator = "c.cpp:1"
  relation = "unknown"
  [[rule.implementation]]
  tree = "other@fff0000"
  behavior = "invented"
  locator = "c.cpp:1"
  relation = "unknown"

[[rule]]
id = "d.on_pending"
version = 1
defined_by = "first_principles"
verification = "derived"
decides = "an invented derivation over a pending rule"
depends_on = ["j.pending"]

[[rule]]
id = "c.policy"
version = 2
defined_by = "controller_policy"
verification = "verified"
verified_against = ["sim@abc1234"]
decides = "an invented policy"
  [[rule.primary]]
  source = "sim@abc1234"
  locator = "a.cpp:1"

[[rule]]
id = "d.derived"
version = 1
defined_by = "first_principles"
verification = "derived"
decides = "an invented derivation"
depends_on = ["c.policy"]

[[rule]]
id = "e.rows"
version = 1
defined_by = "experiment"
verification = "verified"
verified_against = ["sim@abc1234"]
decides = "an invented stimulus fact"
  [[rule.primary]]
  source = "sim@abc1234"
  locator = "b.cpp:1"

[[rule]]
id = "a.free"
version = 1
defined_by = "analysis"
verification = "derived"
decides = "an invented analysis rule"

[[parameter]]
id = "P"
rule = "c.policy"
unit = "nCK"
  [[parameter.binding]]
  tree = "sim@abc1234"
  experiment = "x"
  configurations = ["c1", "c2"]
  value = 7
  provenance = ["config_derived", "pinned_source"]

[[parameter]]
id = "Q"
rule = "a.free"
unit = "nCK"
  [[parameter.binding]]
  tree = "sim@abc1234"
  experiment = "x"
  configurations = ["c1", "c2"]
  value = 3
  provenance = ["config_derived"]
'''
REGISTERED_AT = "2026-06-01T00:00:00+00:00"
# Invented comparison definitions: the pair validity each measure would carry.
COMPARISONS = {name: {"measure": "storms" if name == "abo_storm" else name, "spec": {"version": "0.1", "role": spec["role"], "depends_on": ["intervention", "workload_equivalence", "observation_equivalence"]}, "hashes": {"component": "9" * 64}} for name, spec in DEFINITIONS.items()}


def changed_component():
    return {name: dict(item, hashes={"component": "8" * 64}) for name, item in COMPARISONS.items()}


PREDICATES = '''def at_least(values, parameters, analysis, tolerance):
    return all(item["out"]["count"] >= tolerance["minimum"] for item in values.values())


def residual(values, parameters, analysis, tolerance):
    return {"residual": {name: item["out"]["count"] - tolerance["minimum"] for name, item in values.items()}, "status": "computed"}
'''


def value(item):
    if isinstance(item, bool):
        return "true" if item else "false"
    if isinstance(item, (int, float)):
        return str(item)
    if isinstance(item, str):
        return json.dumps(item)
    if isinstance(item, list):
        return "[" + ", ".join(value(x) for x in item) + "]"
    return "{" + ", ".join(f"{k} = {value(v)}" for k, v in item.items()) + "}"


def toml(record):
    tables = {k: v for k, v in record.items() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)}
    lines = [f"{k} = {value(v)}" for k, v in record.items() if k not in tables]
    for name, items in tables.items():
        for item in items:
            lines += ["", f"[[{name}]]"] + [f"{k} = {value(v)}" for k, v in item.items()]
    return "\n".join(lines) + "\n"


class Atlas(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dramdpnd-atlas-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "experiments/x").mkdir(parents=True)
        (self.tmp / "experiments/x/experiment.json").write_text(json.dumps({"artifact": "sim", "workload_dir": "work", "workloads": ["s.trace"]}))
        for name, refs in (("c1", 1), ("c2", 2)):
            (self.tmp / f"experiments/x/{name}.yaml").write_text(f"Top:\n  refs: {refs}\n  mode: a\n")
        (self.tmp / "work").mkdir()
        (self.tmp / "work/s.trace").write_text("1 2\n")
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin/sim").write_bytes(b"simulator")
        self.env = {"experiments": self.tmp / "experiments", "root": self.tmp, "sources": {"sim": {"revision": "abc1234def", "binary": "bin/sim"}}}
        self.register_path = self.tmp / "register.toml"
        self.register_path.write_text(REGISTER)
        self.register = rules.load(self.register_path)
        (self.tmp / "atlas").mkdir()
        (self.tmp / "atlas/preds.py").write_text(PREDICATES)
        self.index = []

    def record(self, **changes):
        base = {"id": "t.example", "version": 1, "statement": "an invented statement", "diagnostic": False, "registration": "retrospective", "registered_at": REGISTERED_AT,
                "experiment": "x", "configurations": ["c1", "c2"], "predicate": "preds:at_least", "tolerance": {"kind": "minimum", "minimum": 4, "justification": "invented"},
                "failure_interpretation": "invented", "rests_on": [{"rule": "a.free", "answer": "invented answer", "basis": "derived"}],
                "measure": [{"key": "in", "name": "test_in", "version": "0.1", "parameters": {"window": "whole_run"}}, {"key": "out", "name": "test_out", "version": "0.1", "parameters": {}}],
                "pairs": {"configurations": [["c1", "c2"]]}}
        base.update(changes)
        base = {k: v for k, v in base.items() if v is not None}
        path = self.tmp / "atlas" / f"{base['id']}.toml"
        path.write_text(toml(base))
        return path

    def load(self, **changes):
        return atlas.load(self.record(**changes), DEFINITIONS, self.register)

    def build(self, inputs=None, outputs=None, contract="satisfied", registration=None, started="2026-07-01T00:00:00+00:00", storm=None, levels=None, stale=(), revision="abc1234def", annotate=False,
              extra=(), fields=None, components=None, pairs=((0, 1),)):
        """A sealed capsule of two runs, c1 and c2, with invented outputs; `extra` adds runs ({"configuration", "count", "experiment"}) and `pairs` names runs by position."""
        runs, files = [], {}
        for number, name in enumerate(["c1", "c2"] + [item["configuration"] for item in extra]):
            more = extra[number - 2] if number >= 2 else {}
            run_id = f"20260701T00000{number}Z-aaaaa{number}"
            runs.append({"run_id": run_id, "artifact": "sim", "evidence_status": "VALID", "metadata_sha256": "1" * 64, "output_manifest_sha256": "2" * 64, "simulator_revision": revision, "simulator_sha256": evidence.sha256(self.tmp / "bin/sim"),
                         "configuration_sha256": capsule.digest(flatten_yaml((self.tmp / f"experiments/x/{name}.yaml").read_text())), "stimulus_sha256": {"s.trace": evidence.sha256(self.tmp / "work/s.trace")},
                         "started_at": started, "registration": registration, "experiment": {"name": more.get("experiment", "x"), "configuration": name}})
            stored = {"in": (measures.instance("test_in", DEFINITIONS["test_in"], window="whole_run"), (inputs or {}).get(name, measures.result("observed", {"cyclic": True}, {}))),
                      "out": (measures.instance("test_out", DEFINITIONS["test_out"]), measures.result("observed", {"count": more["count"]}, {}) if more else (outputs or {}).get(name, measures.result("observed", {"count": 5}, {}))),
                      "storm": (measures.instance("abo_storm", DEFINITIONS["abo_storm"], **(storm or {"G": 6222, "G_basis": "default_tREFI"})), measures.result("observed", {"storms": 2}, {}))}
            files[f"outputs/{run_id}.json"] = {key: {"instance": instance, "output": output} for key, (instance, output) in stored.items()}
            files[f"configuration/{run_id}.json"] = flatten_yaml((self.tmp / f"experiments/x/{name}.yaml").read_text())
        # Pair validity per measure, as compare.validity stores it; `levels` and `stale` alter it for one measure.
        hashes = {item["measure"]: measures.spec_hash(item["spec"]) for item in COMPARISONS.values()}
        # observation_equivalence is stored per measure over the event kinds it observes, so the global field may differ.
        validity = {item["measure"]: {"claim_level": (levels or {}).get(item["measure"], "controlled"), "reasons": [f"workload_equivalence: basis checked, {contract}"] if (levels or {}).get(item["measure"]) else [],
                                      "version_hash": "0" * 64 if item["measure"] in stale else hashes[item["measure"]], "definition_hashes": item["hashes"], "observation_equivalence": {"assessment": "satisfied"}} for item in COMPARISONS.values()}
        contract_fields = {"intervention": {"assessment": "satisfied"}, "workload_equivalence": {"assessment": contract}, "observation_equivalence": {"assessment": "satisfied"}, "termination_condition": {"assessment": "satisfied"},
                           "measurement_equivalence": {"assessment": "satisfied", "evidence": [{"measures": hashes}]}} | {name: {"assessment": assessment} for name, assessment in (fields or {}).items()}
        for a, b in pairs:
            files[f"pairs/{runs[a]['run_id']}__{runs[b]['run_id']}.json"] = {"contract": contract_fields, "analysis_measures": validity, "measures": {}}
        files["limitations.json"] = {}
        instances = {instance["hash"]: instance for output in files.values() if isinstance(output, dict) for entry in output.values() if isinstance(entry, dict) and "instance" in entry for instance in [entry["instance"]]}
        manifest = {"format_version": capsule.FORMAT_VERSION, "name": "synthetic", "created_at": f"2026-07-02T00:00:{len(list((self.tmp / 'capsules').iterdir())) if (self.tmp / 'capsules').is_dir() else 0:02d}+00:00",
                    "runs": runs, "pairs": [{"a": runs[a]["run_id"], "b": runs[b]["run_id"], "intervention": []} for a, b in pairs], "analysis_parameters": {"storm_gap": None, "window": None},
                    "definitions": {"measures": {name: {"version": spec["version"], "role": spec["role"], "hash": measures.spec_hash(spec)} for name, spec in DEFINITIONS.items()}, "components": components or {"component": "9" * 64}, "instances": instances},
                    "register": capsule.register_state(self.register_path), "dramdpnd": {"revision": None, "working_tree_differs": True}}
        folder = capsule.seal(self.tmp / "capsules", manifest, files)
        if annotate:
            (folder / "annotations.json").write_text(json.dumps({"intent": "invented", "findings": "invented"}))
        self.runs = {run["run_id"]: run for run in runs}
        return folder

    def evaluate(self, record, folder, **options):
        identity = options.get("identity", lambda run_id: dict(self.runs[run_id]))
        return atlas.evaluate(record, folder, options.get("definitions", DEFINITIONS), self.register, self.register_path, identity, options.get("index", self.index), self.env, options.get("comparisons", COMPARISONS))

    def test_a_satisfied_record_reports_its_class_answers_and_hashes(self):
        result = self.evaluate(self.load(), self.build())
        self.assertEqual((result["verdict"], result["reason"], result["expectation_class"], result["claim_level"], result["exploratory"]), ("satisfied_in_scope", "predicate", "independent", "controlled", False))
        self.assertEqual(len(result["snapshot_sha256"]), 64)
        self.assertEqual(len(result["capsule"]["manifest_sha256"]), 64)
        low = self.evaluate(self.load(tolerance={"kind": "minimum", "minimum": 6, "justification": "invented"}), self.build())
        self.assertEqual(low["verdict"], "violated_in_run")

    def test_a_tampered_capsule_stops_the_evaluation(self):
        folder = self.build()
        path = next((folder / "outputs").iterdir())
        path.write_text(path.read_text().replace('"count":5', '"count":9'))
        result = self.evaluate(self.load(), folder)
        self.assertEqual((result["verdict"], result["reason"]), ("not_supported", "capsule_invalid"))

    def test_a_definition_mismatch_is_not_supported(self):
        changed = dict(DEFINITIONS, test_out={"version": "0.1", "role": "output", "value": "changed after the capsule was built"})
        result = self.evaluate(self.load(), self.build(), definitions=changed)
        self.assertEqual((result["verdict"], result["reason"]), ("not_supported", "definition_mismatch"))
        self.assertIn("expects", result["detail"][0])
        old = self.load(measure=[{"key": "in", "name": "test_in", "version": "0.1", "parameters": {"window": "whole_run"}}, {"key": "out", "name": "test_out", "version": "0.0", "parameters": {}}])
        self.assertEqual(self.evaluate(old, self.build())["reason"], "definition_mismatch")

    def test_a_not_modeled_measure_is_capability_absent(self):
        result = self.evaluate(self.load(), self.build(outputs={"c2": measures.result("not_modeled", None, {}, "invented absence")}))
        self.assertEqual((result["verdict"], result["reason"]), ("not_supported", "capability_absent"))

    def condition(self, **changes):
        return [{"reads": "measure", "measure": "in", "field": "cyclic", "comparator": "equals", "value": True, "scope": {"resource": "the invented stimulus bank", "interval": "whole_run"}} | changes]

    def test_applicability_false_unknown_and_inconclusive(self):
        record = self.load(applicability=self.condition())
        self.assertEqual(self.evaluate(record, self.build())["verdict"], "satisfied_in_scope")
        false = self.evaluate(record, self.build(inputs={"c1": measures.result("observed", {"cyclic": False}, {})}))
        self.assertEqual((false["verdict"], false["reason"]), ("not_supported", "applicability_false"))
        unknown = self.evaluate(record, self.build(inputs={"c1": measures.result("observed", {"other": 1}, {})}))
        self.assertEqual((unknown["verdict"], unknown["reason"]), ("inconclusive", "applicability_unknown"))
        self.assertIn({"condition": 1, "configuration": "c1", "result": "unknown"}, [{k: item[k] for k in ("condition", "configuration", "result")} for item in unknown["applicability"]])
        inconclusive = self.evaluate(record, self.build(inputs={"c2": measures.result("inconclusive", None, {}, "invented")}))
        self.assertEqual((inconclusive["verdict"], inconclusive["reason"]), ("inconclusive", "applicability_unknown"))
        self.assertEqual(inconclusive["applicability"][-1]["result"], "inconclusive")
        configuration = self.load(applicability=[{"reads": "configuration", "key": "Top/mode", "comparator": "equals", "value": "b", "scope": {"resource": "declared configuration", "interval": "whole_run"}}])
        self.assertEqual(self.evaluate(configuration, self.build())["reason"], "applicability_false")

    def test_an_applicability_condition_that_reads_an_output_is_rejected_on_load(self):
        for condition, message in ((self.condition(measure="out", field="count", value=5), "reads test_out, an output"),
                                   (self.condition(scope={"resource": "rows after each alert", "interval": "whole_run"}), "defined through a mechanism output"),
                                   (self.condition(scope={"resource": "the bank", "interval": [0, 10]}), "differs from the measure's window")):
            with self.subTest(message=message), self.assertRaisesRegex(atlas.RecordError, message):
                self.load(applicability=condition)

    def test_a_default_g_marks_the_evaluation_exploratory_and_an_undeclared_g_is_rejected(self):
        storm = {"key": "storm", "name": "abo_storm", "version": "1", "parameters": {}}
        measure = self.load()["measure"] + [storm]
        with self.assertRaisesRegex(atlas.RecordError, "depends on G"):
            self.load(measure=measure)
        default = self.evaluate(self.load(measure=measure, analysis={"G": {"basis": "default_tREFI", "justification": "invented"}}), self.build())
        self.assertEqual((default["verdict"], default["exploratory"], default["claim_level"]), ("satisfied_in_scope", True, "exploratory"))
        explicit = self.load(measure=measure, analysis={"G": {"value": 9000, "justification": "invented"}})
        self.assertEqual(self.evaluate(explicit, self.build())["reason"], "definition_mismatch")
        matched = self.evaluate(explicit, self.build(storm={"G": 9000, "G_basis": "explicit"}))
        self.assertEqual((matched["verdict"], matched["exploratory"]), ("satisfied_in_scope", False))

    def test_a_pair_whose_dependent_field_is_inconclusive_is_inconclusive(self):
        # The declared field is one no measure depends on, so the stored per-measure validity stays consistent with the contract.
        record = self.load(pairs={"configurations": [["c1", "c2"]], "depends_on": ["intervention", "termination_condition"]})
        self.assertEqual(self.evaluate(record, self.build())["verdict"], "satisfied_in_scope")
        result = self.evaluate(record, self.build(fields={"termination_condition": "inconclusive"}))
        self.assertEqual((result["verdict"], result["reason"]), ("inconclusive", "pair_field_not_satisfied"))
        self.assertIn("termination_condition: inconclusive", result["detail"][0])

    def test_a_diagnostic_record_reports_a_residual_and_no_verdict(self):
        result = self.evaluate(self.load(diagnostic=True, predicate="preds:residual"), self.build())
        self.assertIsNone(result["verdict"])
        self.assertEqual((result["expectation_class"], result["residual"]), ("diagnostic", {"residual": {"c1": 1, "c2": 1}, "status": "computed"}))

    def classify(self, rests_on, parameter=None):
        return self.evaluate(self.load(rests_on=rests_on, parameter=parameter), self.build())

    def test_classification_follows_the_register_and_the_trees_in_the_capsule(self):
        direct = self.classify([{"rule": "c.policy", "answer": "invented", "basis": "verified"}])
        self.assertEqual(direct["expectation_class"], "implementation_consistency")
        self.assertIn("c.policy: a controller policy of sim@abc1234", direct["class_reasons"])
        through = self.classify([{"rule": "d.derived", "answer": "invented", "basis": "derived"}])
        self.assertEqual(through["expectation_class"], "implementation_consistency")
        self.assertIn("reached from d.derived through depends_on", through["class_reasons"][0])
        pinned = self.classify([{"rule": "a.free", "answer": "invented", "basis": "derived"}], [{"name": "P", "binding": True, "justification": "invented"}])
        self.assertEqual((pinned["expectation_class"], pinned["parameters"]["c1"]["P"]), ("implementation_consistency", 7))
        self.assertIn("binding provenance pinned_source", pinned["class_reasons"][0])
        derived_only = self.classify([{"rule": "a.free", "answer": "invented", "basis": "derived"}], [{"name": "Q", "binding": True, "justification": "invented"}])
        self.assertEqual(derived_only["expectation_class"], "independent")
        secondary = self.classify([{"rule": "j.pending", "answer": "invented", "basis": "secondary", "source": "paper"}])
        self.assertEqual(secondary["expectation_class"], "implementation_consistency")
        self.assertIn("unknown independence", secondary["class_reasons"][0])
        pending = self.classify([{"rule": "d.on_pending", "answer": "invented", "basis": "derived"}])
        self.assertEqual((pending["expectation_class"], pending["jedec_rules"]), ("independent", {"j.pending": "pending"}))
        assumed = self.classify([{"rule": "j.pending", "answer": "invented", "basis": "secondary", "source": "paper"}])["assumed_answers"][0]
        self.assertEqual(assumed["presented_as"], "assumed and pending; not a fact")
        qualifier = self.classify([{"rule": "e.rows", "answer": "invented", "basis": "verified"}])
        self.assertEqual((qualifier["expectation_class"], qualifier["qualifiers"]), ("independent", [{"input_established_through": ["sim@abc1234"], "rule": "e.rows"}]))
        implementation = self.classify([{"rule": "j.pending", "answer": "invented", "basis": "implementation", "tree": "sim@abc1234"}])
        self.assertEqual(implementation["expectation_class"], "implementation_consistency")

    def test_the_snapshot_changes_with_each_bound_element(self):
        record = self.load()

        def again(record=record, definitions=DEFINITIONS, env=None, comparisons=COMPARISONS):
            return atlas.snapshot(record, definitions, rules.load(self.register_path), self.register_path, env or self.env, comparisons)["snapshot_sha256"]

        base = again()
        files = {"predicate source": (self.tmp / "atlas/preds.py", PREDICATES + "# changed\n"), "configuration": (self.tmp / "experiments/x/c1.yaml", "Top:\n  refs: 9\n  mode: a\n"),
                 "stimulus": (self.tmp / "work/s.trace", "1 3\n"), "executable": (self.tmp / "bin/sim", "rebuilt"), "register file": (self.register_path, REGISTER + "# a comment\n"),
                 "register version": (self.register_path, REGISTER.replace("[register]\nversion = 1", "[register]\nversion = 2")),
                 "cited rule version": (self.register_path, REGISTER.replace('id = "a.free"\nversion = 1', 'id = "a.free"\nversion = 2'))}
        for element, (path, text) in files.items():
            with self.subTest(element=element):
                original = path.read_bytes()
                self.assertNotEqual(path.read_text(), text)
                path.write_text(text)
                try:
                    self.assertNotEqual(again(), base)
                finally:
                    path.write_bytes(original)
                self.assertEqual(again(), base)
        with self.subTest(element="record"):
            self.assertNotEqual(again(self.load(statement="a changed statement")), base)
        with self.subTest(element="simulator revision"):
            self.assertNotEqual(again(env=dict(self.env, sources={"sim": {"revision": "fff0000", "binary": "bin/sim"}})), base)
        with self.subTest(element="analysis parameter"):
            storm = record["measure"] + [{"key": "storm", "name": "abo_storm", "version": "1", "parameters": {}}]
            first = again(self.load(measure=storm, analysis={"G": {"value": 9000, "justification": "invented"}}))
            self.assertNotEqual(first, again(self.load(measure=storm, analysis={"G": {"value": 9001, "justification": "invented"}})))
        with self.subTest(element="measurement component"):
            self.assertNotEqual(again(comparisons=changed_component()), base)
        with self.subTest(element="definition"):
            self.assertNotEqual(again(definitions=dict(DEFINITIONS, test_out={"version": "0.1", "role": "output", "value": "changed"})), base)

    def prospective(self, started="2026-07-01T00:00:00+00:00", earlier=False):
        record = self.load(registration="prospective")
        target, data = atlas.register_record(record, definitions=DEFINITIONS, register=self.register, register_path=self.register_path, env=self.env, comparisons=COMPARISONS)
        folder = self.build(registration=atlas.registration_entry(target), started=started)
        index = [{"run_id": "20260501T000000Z-bbbbbb", "started_at": "2026-05-01T00:00:00+00:00", "configuration_sha256": next(iter(self.runs.values()))["configuration_sha256"], "stimulus_sha256": next(iter(self.runs.values()))["stimulus_sha256"]}] if earlier else []
        return self.evaluate(record, folder, index=index), target

    def test_a_prospective_record_with_matching_metadata_stays_prospective(self):
        result, target = self.prospective()
        self.assertEqual((result["registration"], result["registration_notes"]), ("prospective", []))
        with self.assertRaisesRegex(atlas.RecordError, "never overwritten"):
            atlas.register_record(self.load(registration="prospective"), definitions=DEFINITIONS, register=self.register, register_path=self.register_path, env=self.env)

    def test_a_run_that_started_before_registration_demotes_the_record(self):
        result, _ = self.prospective(started="2026-05-15T00:00:00+00:00")
        self.assertEqual(result["registration"], "retrospective")
        self.assertIn("not after registered_at", result["registration_notes"][0])

    def test_an_earlier_run_of_the_same_configuration_and_stimuli_demotes_the_record(self):
        result, _ = self.prospective(earlier=True)
        self.assertEqual(result["registration"], "retrospective")
        self.assertIn("20260501T000000Z-bbbbbb", result["registration_notes"][0])

    def test_parameter_names_and_bindings_resolve_strictly(self):
        with self.assertRaisesRegex(atlas.RecordError, "'Z' is not a registered parameter"):
            self.load(parameter=[{"name": "Z", "value": 1, "justification": "invented"}])
        ambiguous = REGISTER.replace('  value = 3\n  provenance = ["config_derived"]\n', '  value = 3\n  provenance = ["config_derived"]\n  [[parameter.binding]]\n  tree = "sim@abc1234"\n  experiment = "x"\n  configurations = ["c1"]\n  value = 4\n  provenance = ["config_derived"]\n')
        self.register_path.write_text(ambiguous)
        self.register = rules.load(self.register_path)
        with self.assertRaisesRegex(atlas.RecordError, "parameter Q has an ambiguous binding"):
            self.classify([{"rule": "a.free", "answer": "invented", "basis": "derived"}], [{"name": "Q", "binding": True, "justification": "invented"}])

    def test_summaries_keep_each_verdict_apart_and_no_claim_exceeds_controlled(self):
        results = [self.evaluate(self.load(), self.build()), self.evaluate(self.load(), self.build(outputs={"c1": measures.result("not_modeled", None, {}, "invented")})),
                   self.evaluate(self.load(applicability=self.condition()), self.build(inputs={"c1": measures.result("observed", {"other": 1}, {})}))]
        zero = {verdict: 0 for verdict in atlas.VERDICTS}
        self.assertEqual(atlas.summary(results), {"confirmatory": zero, "retrospective": dict(zero, satisfied_in_scope=1, inconclusive=1, not_supported=1), "exploratory": zero, "diagnostic": {"residual": 0, "stopped": 0}})
        self.assertTrue(all(result["claim_level"] in ("exploratory", "controlled") for result in results))

    def test_the_registration_field_of_run_metadata(self):
        record = self.load()
        target, data = atlas.register_record(record, definitions=DEFINITIONS, register=self.register, register_path=self.register_path, env=self.env, comparisons=COMPARISONS)
        entry = atlas.registration_entry(target)
        self.assertEqual(entry, {"snapshot_sha256": data["snapshot_sha256"], "record": "t.example", "record_version": 1})
        run = self.tmp / "runs/sim/20260701T000000Z-cccccc"
        run.mkdir(parents=True)
        metadata = {"schema_version": 2, "artifact": "sim", "run_id": run.name, "execution_status": "INCOMPLETE", "exit_status": None, "command": ["docker", "sha256:" + "0" * 64], "started_at": "2026-07-01T00:00:00+00:00",
                    "source_repository": "invented", "simulator_executable": "bin/sim", "simulator_sha256": "1" * 64, "environment": {"kind": "k", "image": "i", "image_id": "sha256:" + "0" * 64},
                    "host": {"system": "s", "architecture": "a"}, "configuration": {"file": "config.yaml", "sha256": "2" * 64}, "workloads": [], "registration": entry}
        (run / "metadata.json").write_text(json.dumps(metadata))
        self.assertEqual(evidence.load_metadata(run), (metadata, None))
        (run / "metadata.json").write_text(json.dumps(dict(metadata, registration={"snapshot_sha256": "short", "record": "t.example"})))
        self.assertEqual(evidence.load_metadata(run), (None, "metadata.json has a malformed registration"))
        (self.tmp / "bad.json").write_text("{}")
        with self.assertRaises(atlas.RecordError):
            atlas.registration_entry(self.tmp / "bad.json")
        refused = subprocess.run([sys.executable, str(ROOT / "bin/dramdpnd"), "wmb", "--experiment", "e1/E_abo_debug", "--registration", str(self.tmp / "bad.json")], capture_output=True, text=True, check=False)
        self.assertEqual((refused.returncode, refused.stderr.strip()), (2, "wmb: registration snapshot lacks a SHA-256 and a record id"))

    # Cross-run applicability.
    def test_a_record_over_several_configurations_must_declare_pairs_that_cover_them(self):
        with self.assertRaisesRegex(atlas.RecordError, "declares the pairs that connect them"):
            self.load(pairs=None)
        with self.assertRaisesRegex(atlas.RecordError, "without a comparison: c2"):
            self.load(pairs={"configurations": [["c1", "c1"]]})

    def test_a_violated_field_that_a_measure_depends_on_blocks_the_verdict_even_with_a_partial_declaration(self):
        # The record declares only intervention; the stored validity of both measures is exploratory because workload_equivalence, a dependency of each, is violated.
        record = self.load(pairs={"configurations": [["c1", "c2"]], "depends_on": ["intervention"]})
        result = self.evaluate(record, self.build(contract="violated", levels={"test_in": "exploratory", "test_out": "exploratory"}))
        self.assertEqual((result["verdict"], result["reason"]), ("inconclusive", "pair_measure_not_controlled"))
        self.assertIn("test_out: claim level exploratory; workload_equivalence: basis checked, violated", result["detail"][1])

    def test_a_violated_field_no_selected_measure_depends_on_does_not_block(self):
        # termination_condition is in no measure's depends_on; observation_equivalence is violated globally but satisfied over each measure's own event kinds.
        result = self.evaluate(self.load(), self.build(fields={"termination_condition": "violated", "observation_equivalence": "violated"}))
        self.assertEqual((result["verdict"], result["reason"], result["claim_level"]), ("satisfied_in_scope", "predicate", "controlled"))

    def test_a_stored_controlled_level_that_contradicts_a_violated_dependency_does_not_count(self):
        # workload_equivalence is in every measure's depends_on and violated, yet the stored claim level says controlled.
        result = self.evaluate(self.load(), self.build(contract="violated"))
        self.assertEqual((result["verdict"], result["reason"]), ("inconclusive", "pair_measure_not_controlled"))
        self.assertIn("stored claim level controlled contradicts workload_equivalence: violated", result["detail"][0])

    def test_stored_pair_validity_under_other_definitions_is_a_definition_mismatch(self):
        result = self.evaluate(self.load(), self.build(stale=("test_in",)))
        self.assertEqual((result["verdict"], result["reason"]), ("not_supported", "definition_mismatch"))
        self.assertIn("test_in: stored measurement equivalence or definition hashes differ", result["detail"][0])
        missing = self.evaluate(self.load(), self.build(), definitions=DEFINITIONS)
        self.assertEqual(missing["verdict"], "satisfied_in_scope")

    # Prospective registration.
    def test_a_prospective_record_cannot_use_the_trefi_default(self):
        storm = self.load()["measure"] + [{"key": "storm", "name": "abo_storm", "version": "1", "parameters": {}}]
        with self.assertRaisesRegex(atlas.RecordError, "the tREFI default is exploratory and never registered"):
            self.load(registration="prospective", measure=storm, analysis={"G": {"basis": "default_tREFI", "justification": "invented"}})

    def test_an_exploratory_evaluation_is_never_confirmatory(self):
        storm = self.load()["measure"] + [{"key": "storm", "name": "abo_storm", "version": "1", "parameters": {}}]
        result = self.evaluate(self.load(measure=storm, analysis={"G": {"basis": "default_tREFI", "justification": "invented"}}), self.build())
        self.assertEqual((result["exploratory"], result["confirmatory"], result["claim_level"], atlas.tier(result)), (True, False, "exploratory", "exploratory"))

    def test_missing_or_altered_registration_evidence_never_gives_a_prospective_claim(self):
        record = self.load(registration="prospective")
        unregistered = self.evaluate(record, self.build(started="2026-07-01T00:00:00+00:00"))
        self.assertEqual((unregistered["registration"], unregistered["confirmatory"]), ("retrospective", False))
        self.assertIn("no registration snapshot beside the record", unregistered["registration_notes"][0])
        target, data = atlas.register_record(record, definitions=DEFINITIONS, register=self.register, register_path=self.register_path, env=self.env, comparisons=COMPARISONS)
        entry = atlas.registration_entry(target)
        tampered = json.loads(target.read_text())
        tampered["elements"]["analysis"] = {"G": 1}
        target.write_text(json.dumps(tampered))
        altered = self.evaluate(record, self.build(registration=entry))
        self.assertIn("does not match its own SHA-256", altered["registration_notes"][0])
        target.write_text(json.dumps(data))
        for label, options in (("record version", {"registration": dict(entry, record_version=2)}), ("revision", {"registration": entry, "revision": "fff0000aaa"})):
            with self.subTest(label=label):
                result = self.evaluate(record, self.build(**options))
                self.assertEqual((result["verdict"], result["registration"]), ("satisfied_in_scope", "retrospective"))
        stopped = self.evaluate(record, self.build(registration=entry), identity=lambda run_id: dict(self.runs[run_id], metadata_sha256="f" * 64))
        self.assertEqual((stopped["reason"], stopped["registration"]), ("capsule_invalid", "retrospective"))
        self.assertIn("not verified", stopped["registration_notes"][0])
        matched = self.evaluate(record, self.build(registration=entry))
        self.assertEqual((matched["registration"], matched["confirmatory"], atlas.tier(matched)), ("prospective", True, "confirmatory"))

    # Basis against the register.
    def test_a_declared_basis_must_match_the_register(self):
        for entry, message in (({"rule": "j.pending", "answer": "invented", "basis": "verified"}, "a verified basis needs a verified rule; j.pending is pending"),
                               ({"rule": "c.policy", "answer": "invented", "basis": "derived"}, "a derived basis needs a rule whose derivation the register records"),
                               ({"rule": "a.free", "answer": "invented", "basis": "implementation", "tree": "sim@abc1234"}, "with an implementation record of that rule")):
            with self.subTest(message=message), self.assertRaisesRegex(atlas.RecordError, message):
                self.load(rests_on=[entry])
        with self.assertRaisesRegex(atlas.RecordError, "an empty declaration cannot establish any class"):
            self.load(rests_on=[])

    def test_implementation_evidence_from_another_tree_does_not_apply(self):
        result = self.classify([{"rule": "j.pending", "answer": "invented", "basis": "implementation", "tree": "other@fff0000"}])
        self.assertEqual((result["verdict"], result["reason"]), ("not_supported", "source_mismatch"))

    def test_a_run_on_an_unregistered_tree_never_gives_an_independent_class(self):
        result = self.evaluate(self.load(), self.build(revision="0123456abc"))
        self.assertEqual(result["expectation_class"], "implementation_consistency")
        self.assertIn("matches no registered tree", result["class_reasons"][0])

    # Retrospective evaluation and provenance.
    def test_a_retrospective_evaluation_needs_no_executable_and_says_so(self):
        folder = self.build()
        (self.tmp / "bin/sim").unlink()
        result = self.evaluate(self.load(), folder)
        self.assertEqual((result["verdict"], result["registration"], result["snapshot_sha256"]), ("satisfied_in_scope", "retrospective", None))
        self.assertTrue(any(note.startswith("snapshot not recomputed") for note in result["registration_notes"]))

    def test_an_invalid_capsule_is_reported_before_any_snapshot_input_is_read(self):
        folder = self.build()
        path = next((folder / "outputs").iterdir())
        path.write_text(path.read_text().replace('"count":5', '"count":9'))
        (self.tmp / "bin/sim").unlink()
        (self.tmp / "experiments/x/experiment.json").unlink()
        result = self.evaluate(self.load(), folder)
        self.assertEqual((result["verdict"], result["reason"]), ("not_supported", "capsule_invalid"))

    def test_absent_native_evidence_is_a_stated_limitation_and_not_a_controlled_claim(self):
        result = self.evaluate(self.load(), self.build(), identity=lambda run_id: None)
        self.assertEqual((result["verdict"], result["claim_level"], set(result["capsule"]["native_verification"].values())), ("satisfied_in_scope", "exploratory", {"unavailable"}))
        self.assertIn("not on this machine", result["limitations"][0])

    def test_capsule_time_and_evaluation_time_registers_are_recorded_apart(self):
        folder = self.build(annotate=True)
        self.register_path.write_text(REGISTER.replace('id = "a.free"\nversion = 1', 'id = "a.free"\nversion = 2'))
        self.register = rules.load(self.register_path)
        result = self.evaluate(self.load(), folder)
        self.assertEqual((result["register"]["same"], result["register"]["rule_versions_changed"], result["capsule"]["documentation"]), (False, ["a.free"], "complete"))
        self.assertEqual(self.evaluate(self.load(), self.build())["capsule"]["documentation"], "incomplete")


    # Run selection.
    def test_a_second_run_of_one_configuration_is_refused_and_does_not_overwrite_the_first(self):
        violated = self.build(outputs={"c1": measures.result("observed", {"count": 3}, {})})
        self.assertEqual(self.evaluate(self.load(), violated)["verdict"], "violated_in_run")
        # The pair still names the first c1 run; a later c1 run with count 5 used to replace its values.
        result = self.evaluate(self.load(), self.build(outputs={"c1": measures.result("observed", {"count": 3}, {})}, extra=[{"configuration": "c1", "count": 5}]))
        self.assertEqual((result["verdict"], result["reason"], result["confirmatory"]), ("not_supported", "run_ambiguous", False))
        self.assertIn("c1: 2 runs", result["detail"][0])

    def test_pairs_are_found_by_the_selected_run_identities(self):
        # Run 2 belongs to experiment y but carries configuration c1; the only stored pair joins it with c2.
        result = self.evaluate(self.load(), self.build(extra=[{"configuration": "c1", "count": 5, "experiment": "y"}], pairs=((2, 1),)))
        self.assertEqual((result["verdict"], result["reason"]), ("not_supported", "pair_absent"))

    def test_self_comparisons_and_repeated_pairs_are_rejected(self):
        for pairs, message in (({"configurations": [["c1", "c2"], ["c2", "c2"]]}, "pairs of two different configurations"), ({"configurations": [["c1", "c2"], ["c1", "c2"]]}, "is declared twice")):
            with self.subTest(message=message), self.assertRaisesRegex(atlas.RecordError, message):
                self.load(pairs=pairs)
        for pairs, message in ((((0, 1), (0, 0)), "compares a run with itself"), (((0, 1), (0, 1)), "is recorded twice")):
            with self.subTest(message=message):
                result = self.evaluate(self.load(), self.build(pairs=pairs))
                self.assertEqual(result["reason"], "capsule_invalid")
                self.assertTrue(any(message in issue for issue in result["detail"]), result["detail"])

    # Measurement components.
    def test_stale_component_identities_are_a_definition_mismatch_for_a_single_run_record(self):
        record = self.load(configurations=["c1"], pairs=None)
        self.assertEqual(self.evaluate(record, self.build())["verdict"], "satisfied_in_scope")
        result = self.evaluate(record, self.build(components={"component": "8" * 64}))
        self.assertEqual((result["verdict"], result["reason"]), ("not_supported", "definition_mismatch"))
        self.assertIn("component", result["detail"][0])
        cross = self.evaluate(self.load(), self.build(components={"component": "8" * 64}))
        self.assertEqual(cross["reason"], "definition_mismatch")

    def test_a_component_change_after_registration_is_never_confirmatory(self):
        record = self.load(registration="prospective")
        target, _ = atlas.register_record(record, definitions=DEFINITIONS, register=self.register, register_path=self.register_path, env=self.env, comparisons=COMPARISONS)
        result = self.evaluate(record, self.build(registration=atlas.registration_entry(target)), comparisons=changed_component())
        self.assertEqual((result["registration"], result["confirmatory"]), ("retrospective", False))
        self.assertIn("components", result["registration_notes"][0])

    # Source relationships.
    def test_only_an_established_independence_of_every_tested_tree_gives_independent(self):
        for source, expected, reason in (("copy", "implementation_consistency", "depends on"), ("blank", "implementation_consistency", "unknown independence"),
                                         ("paper", "implementation_consistency", "unknown independence"), ("apart", "independent", None)):
            with self.subTest(source=source):
                result = self.classify([{"rule": "j.pending", "answer": "invented", "basis": "secondary", "source": source}])
                self.assertEqual(result["expectation_class"], expected)
                if reason:
                    self.assertIn(reason, result["class_reasons"][0])
        # The same independence names sim@abc1234 only, so a capsule on another registered tree has no established independence.
        other = self.evaluate(self.load(rests_on=[{"rule": "j.pending", "answer": "invented", "basis": "secondary", "source": "apart"}]), self.build(revision="fff0000aaa"))
        self.assertEqual(other["expectation_class"], "implementation_consistency")
        self.assertIn("unknown independence of other@fff0000", other["class_reasons"][0])


if __name__ == "__main__":
    unittest.main()
