"""Hand-written run fixtures test the comparison engine, not simulator behavior."""

import json
import re
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import compare
import measures
import evidence

CONFIG = """Frontend:
  impl: BHO3
  num_expected_insts: 512
  traces:
    - ordinary.trace
MemorySystem:
  DRAM:
    timing:
      preset: DDR5_3200AN
  RowPolicy:
    cap: 1
  plugins:
    - ControllerPlugin:
        impl: TraceRecorder
        path: commands/trace
"""
TRACE = ["10, ACT, 0, 0, 0, 1, 7, 0, 4096", "20, RD, 0, 0, 0, 1, 7, 0, 4096", "30, PRE, 0, 0, 0, 1, 7, 0, 4096"]


def make(root, name, trace=TRACE, artifact="wmb", config=CONFIG, insts=512, legacy=False, extra_stats=""):
    run = root / artifact / name
    (run / "commands").mkdir(parents=True)
    (run / "config.yaml").write_text(config)
    (run / "ordinary.trace").write_text("4 4096\n")
    (run / "stdout.txt").write_text(f"Frontend:\n  insts_recorded_core_0: {insts}\n{extra_stats}MemorySystem:\n  total_num_read_requests: 1\n  total_num_write_requests: 0\n  memory_system_cycles: 40\n")
    width = 9 if artifact == "wmb" else 8
    (run / "commands/trace.ch0").write_text("".join(", ".join(line.split(", ")[:width]) + "\n" for line in trace))
    outputs = {item: evidence.sha256(run / item) for item in ("stdout.txt", "commands/trace.ch0")}
    (run / "outputs.sha256").write_text("".join(f"{digest}  {item}\n" for item, digest in sorted(outputs.items())))
    image = "sha256:" + "b" * 64
    metadata = {"schema_version": 2, "run_id": name, "artifact": artifact, "source_repository": "https://example.invalid/" + artifact, "source_revision": evidence.PINS[artifact], "execution_status": "SUCCESS", "started_at": "2026-12-10T00:00:00Z", "completed_at": "2026-12-10T00:00:01Z", "wall_seconds": 1.0, "command": ["synthetic", "-w", f"/workspace/runs/{artifact}/{name}", image], "exit_status": 0, "simulator_executable": "synthetic", "simulator_sha256": "a" * 64, "environment": {"kind": "test", "image": "synthetic", "image_id": image}, "host": {"system": "test", "architecture": "test"}, "configuration": {"file": "config.yaml", "sha256": evidence.sha256(run / "config.yaml")}, "workloads": [{"file": "ordinary.trace", "sha256": evidence.sha256(run / "ordinary.trace")}], "native_output_files": list(outputs), "output_hashes": outputs, "output_manifest_sha256": evidence.sha256(run / "outputs.sha256")}
    if legacy:
        for key in ("schema_version", "run_id", "execution_status", "environment", "output_hashes", "output_manifest_sha256"):
            metadata.pop(key)
    (run / "metadata.json").write_text(json.dumps(metadata))
    return run


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def pair(self, b_kwargs=None, **options):
        a = make(self.root, "a")
        b = make(self.root, "b", **(b_kwargs or {}))
        return compare.compare(a, b, **options)

    def test_identical_streams_are_controlled_with_declared_no_intervention(self):
        result = self.pair(intervention=[])
        self.assertEqual(result["commands"]["command_alignment"]["outcome"], "identical")
        self.assertEqual(result["commands"]["command_alignment"]["common_prefix_length"], 3)
        self.assertEqual({name: m["claim_level"] for name, m in result["measures"].items()}, dict.fromkeys(compare.MEASURES, "controlled"))
        self.assertEqual(result["contract"]["workload_equivalence"]["assessment"], "satisfied")

    def test_first_divergence_reports_both_records_and_context(self):
        changed = [TRACE[0], "25, RD, 0, 0, 0, 2, 7, 0, 4160", TRACE[2]]
        alignment = self.pair({"trace": changed}, intervention=[], context=1)["commands"]["command_alignment"]
        self.assertEqual((alignment["outcome"], alignment["index"], alignment["common_prefix_length"]), ("diverged", 1, 1))
        self.assertEqual((alignment["record_a"]["cycle"], alignment["record_b"]["cycle"], alignment["cycle_difference_b_minus_a"]), (20, 25, 5))
        self.assertEqual([e["index"] for e in alignment["context"]["a"]], [0, 1, 2])
        self.assertEqual(alignment["context"]["resource_counts_before_index"], {"0/0/0/1": 1})

    def test_shorter_stream_is_an_early_end_not_a_mismatch(self):
        alignment = self.pair({"trace": TRACE + ["40, ACT, 0, 0, 0, 1, 8, 0, 4096"]}, intervention=[])["commands"]["command_alignment"]
        self.assertEqual((alignment["outcome"], alignment["index"], alignment["ended"], alignment["continues"]), ("early_end", 3, "a", "b"))
        self.assertNotIn("record_a", alignment)

    def test_unexpected_configuration_difference_is_flagged_until_declared(self):
        b = {"config": CONFIG.replace("cap: 1", "cap: 4")}
        fields = self.pair(b, intervention=[])["contract"]
        self.assertEqual(fields["controlled_variables"]["assessment"], "violated")
        self.assertEqual(fields["controlled_variables"]["evidence"][0]["unexpected_differences"], [{"path": "config/MemorySystem/RowPolicy/cap", "a": "1", "b": "4"}])
        fields = compare.compare(self.root / "wmb/a", self.root / "wmb/b", intervention=["config/MemorySystem/RowPolicy/cap"])["contract"]
        self.assertEqual((fields["intervention"]["basis"], fields["intervention"]["assessment"]), ("checked", "satisfied"))
        self.assertEqual(fields["controlled_variables"]["assessment"], "satisfied")

    def test_checked_and_violated_and_unknown_stay_independent(self):
        fields = self.pair(intervention=["config/MemorySystem/RowPolicy/cap"])["contract"]
        self.assertEqual((fields["intervention"]["basis"], fields["intervention"]["assessment"]), ("declared", "inconclusive"))
        make(self.root, "c", config=CONFIG.replace("cap: 1", "cap: 4").replace("preset: DDR5_3200AN", "preset: DDR5_6400B"))
        fields = compare.compare(self.root / "wmb/a", self.root / "wmb/c", intervention=["config/MemorySystem/RowPolicy/cap"])["contract"]
        self.assertEqual((fields["intervention"]["basis"], fields["intervention"]["assessment"]), ("checked", "violated"))
        self.assertEqual(fields["intervention"]["evidence"][0]["other_differences"], ["config/MemorySystem/DRAM/timing/preset"])
        fields = compare.compare(self.root / "wmb/a", self.root / "wmb/b")["contract"]
        self.assertEqual((fields["intervention"]["basis"], fields["intervention"]["assessment"]), ("unknown", "inconclusive"))
        self.assertEqual((fields["observation_window"]["basis"], fields["observation_window"]["assessment"]), ("unknown", "inconclusive"))
        with self.assertRaises(ValueError):
            compare.field("unknown", "satisfied", [])
        with self.assertRaises(ValueError):
            compare.field("unknown", "violated", [])

    def test_declared_window_is_an_assumption(self):
        result = self.pair(intervention=[], warmup=5)
        self.assertEqual((result["contract"]["observation_window"]["basis"], result["contract"]["observation_window"]["assessment"]), ("declared", "satisfied"))
        self.assertEqual(compare.compare(self.root / "wmb/a", self.root / "wmb/b", intervention=[], warmup=99)["contract"]["observation_window"]["assessment"], "violated")
        # The window the latency and interruption measures use ends at memory_system_cycles (40 here), not at the last command record (30).
        window = compare.compare(self.root / "wmb/a", self.root / "wmb/b", intervention=[], warmup=35)["contract"]["observation_window"]
        self.assertEqual(window["assessment"], "satisfied")
        bounds = {row["window"]: row for row in window["evidence"]}
        self.assertEqual((bounds["warmup_to_end"]["start_cycle"], bounds["warmup_to_end"]["end_cycle_a"], bounds["warmup_to_end"]["window_length_b"]), (35, 40, 5))
        self.assertEqual(bounds["warmup_to_end"]["measures"], ["alert_latency", "interruption", "recovery_latency"])
        self.assertEqual((bounds["whole_run"]["last_recorded_cycle_a"], sorted(bounds)), (30, ["core_logging_prefix", "warmup_to_end", "whole_run"]))
        self.assertEqual(compare.compare(self.root / "wmb/a", self.root / "wmb/b", intervention=[], warmup=40)["contract"]["observation_window"]["assessment"], "violated")

    def test_one_violated_dependency_makes_only_dependent_measures_exploratory(self):
        result = self.pair({"insts": 520}, intervention=[])
        self.assertEqual(result["contract"]["workload_equivalence"]["assessment"], "violated")
        self.assertEqual(result["contract"]["termination_condition"]["assessment"], "satisfied")
        self.assertEqual(result["measures"]["command_counts"]["claim_level"], "exploratory")
        self.assertEqual(result["measures"]["command_type_distribution"]["claim_level"], "exploratory")
        self.assertEqual(result["measures"]["command_alignment"]["claim_level"], "controlled")
        self.assertEqual({m["window"] for m in result["measures"].values()}, {"whole_run"})

    def test_no_wait_cores_count_in_end_state_but_not_end_condition(self):
        config = CONFIG.replace("    - ordinary.trace\n", "    - ordinary.trace\n  no_wait_traces:\n    - ordinary.trace\n")
        a = make(self.root, "nwa", config=config, extra_stats="  insts_recorded_core_1: 300\n")
        b = make(self.root, "nwb", config=config, extra_stats="  insts_recorded_core_1: 300\n")
        c = make(self.root, "nwc", config=config, extra_stats="  insts_recorded_core_1: 301\n")
        fields = compare.compare(a, b, intervention=[])["contract"]
        self.assertEqual(fields["termination_condition"]["assessment"], "satisfied")
        self.assertEqual(fields["termination_condition"]["evidence"][0]["a"]["end_condition"]["blocking_cores_reached"], {"core_0": True})
        fields = compare.compare(a, c, intervention=[])["contract"]
        self.assertEqual((fields["termination_condition"]["assessment"], fields["workload_equivalence"]["assessment"]), ("satisfied", "violated"))
        self.assertEqual(fields["termination_condition"]["evidence"][0]["b"]["end_condition"]["no_wait_cores_retired"], {"core_1": 301})

    def test_timeout_is_provenance_not_a_controlled_variable(self):
        runs = []
        for name, seconds in (("t60", 60), ("t180", 180)):
            run = make(self.root, name)
            metadata = json.loads((run / "metadata.json").read_text())
            metadata["command"][-1:-1] = ["timeout", f"{seconds}s"]
            metadata["timeout_seconds"] = seconds
            (run / "metadata.json").write_text(json.dumps(metadata))
            runs.append(run)
        result = compare.compare(*runs, intervention=[])
        self.assertEqual((result["contract"]["controlled_variables"]["assessment"], result["contract"]["intervention"]["assessment"]), ("satisfied", "satisfied"))
        self.assertEqual((result["runs"]["a"]["timeout_seconds"], result["runs"]["b"]["timeout_seconds"]), (60, 180))
        self.assertIn("<TIMEOUT>", result["runs"]["a"]["identity"]["invocation"])

    def test_scoped_workload_assesses_the_scope_and_reports_co_runners_as_outcome(self):
        def side(work, completed):
            return {"identity": {"workloads": [["probe.trace", "p"], ["aggressor.trace", work]]}, "completed_work": completed}
        def scope(digest, mapping="one_to_one"):
            return {"mapping": {"mapping": mapping}, "completed": 3, "completed_set_sha256": digest}
        same = compare.scoped_workload(side("x", {"core_1": 5}), side("x", {"core_1": 9}), scope("h"), scope("h"), "probe.trace")
        self.assertEqual(same["assessment"], "satisfied")
        self.assertEqual(same["evidence"][0]["co_runner_completed_work"]["b"], {"core_1": 9})
        self.assertEqual(compare.scoped_workload(side("x", {}), side("y", {}), scope("h"), scope("h"), "probe.trace")["assessment"], "violated")
        self.assertEqual(compare.scoped_workload(side("x", {}), side("x", {}), scope("h"), scope("g"), "probe.trace")["assessment"], "violated")
        self.assertEqual(compare.scoped_workload(side("x", {}), side("x", {}), scope("h", "undeclared"), scope("h"), "probe.trace")["assessment"], "inconclusive")

    def test_refused_evidence(self):
        a = make(self.root, "a")
        bad = make(self.root, "bad")
        (bad / "commands/trace.ch0").write_text("10, RD, 0, 0, 0, 1, 7, 0, 4096\n")
        with self.assertRaisesRegex(evidence.EvidenceError, "INVALID"):
            compare.compare(a, bad)
        pending = make(self.root, "pending")
        metadata = json.loads((pending / "metadata.json").read_text())
        metadata.update(execution_status="INCOMPLETE", exit_status=None)
        (pending / "metadata.json").write_text(json.dumps(metadata))
        with self.assertRaisesRegex(evidence.EvidenceError, "INCOMPLETE"):
            compare.compare(a, pending)

    def test_cross_artifact_pair_is_count_level_and_exploratory(self):
        a = make(self.root, "a")
        b = make(self.root, "q", artifact="qprac")
        result = compare.compare(a, b, intervention=[])
        self.assertEqual((result["comparison_level"], result["comparison_class"]), ("count", "cross-tree"))
        self.assertEqual(result["commands"]["command_alignment"]["status"], "not_aligned")
        self.assertEqual(result["commands"]["resource_counts"]["status"], "not_compared")
        self.assertEqual(result["contract"]["observation_equivalence"]["assessment"], "violated")
        self.assertTrue(all(m["claim_level"] == "exploratory" for m in result["measures"].values()))

    def test_json_is_deterministic(self):
        first = compare.to_json(self.pair(intervention=[]))
        second = compare.to_json(compare.compare(self.root / "wmb/a", self.root / "wmb/b", intervention=[]))
        self.assertEqual(first, second)
        self.assertEqual(json.loads(first)["schema_version"], compare.SCHEMA_VERSION)
        self.assertNotIn(str(self.root), first)

    def test_legacy_unverified_record_is_compared_but_exploratory(self):
        a = make(self.root, "old", legacy=True)
        b = make(self.root, "b")
        result = compare.compare(a, b, intervention=[])
        self.assertEqual(result["runs"]["a"]["evidence_status"], "UNVERIFIED")
        self.assertEqual(result["contract"]["termination_condition"]["assessment"], "inconclusive")
        self.assertTrue(all(m["claim_level"] == "exploratory" and "run evidence is not VALID for both runs" in m["reasons"] for m in result["measures"].values()))
        self.assertIn("summary", dir(compare))
        self.assertIn("UNVERIFIED", compare.summary(result))

    def test_measure_result_rules(self):
        self.assertEqual(measures.ratio(0, 0), {"value": "undefined", "numerator": 0, "denominator": 0})
        self.assertEqual(measures.ratio(1, 4)["value"], 0.25)
        with self.assertRaises(ValueError):
            measures.result("observed", 1)
        with self.assertRaises(ValueError):
            measures.result("not_modeled", 1, {}, "no timing table")
        with self.assertRaises(ValueError):
            measures.result("inconclusive", None, {})
        resources = self.pair({"trace": TRACE + ["40, REF, 0, 0, -1, -1, -1, -1, 0"]}, intervention=[])["commands"]["resource_counts"]
        self.assertEqual(resources["a"]["excluded"], {"records_without_bank_coordinates": 0})
        self.assertEqual(resources["b"]["excluded"], {"records_without_bank_coordinates": 1})
        shares = compare.compare(self.root / "wmb/a", self.root / "wmb/b", intervention=[])["commands"]["command_type_distribution"]
        self.assertEqual(shares["a"]["value"]["REF"], {"value": 0.0, "numerator": 0, "denominator": 3})

    def test_experiment_reference_is_validated_before_any_run(self):
        import subprocess
        for args, message in ((("qprac", "--experiment", "../e1"), "EXPERIMENT/CONFIGURATION"), (("qprac", "--experiment", "e1/A_abo"), "runs on wmb"), (("wmb", "--experiment", "e1/NOPE"), "not part of experiment")):
            result = subprocess.run([sys.executable, str(ROOT / "bin/dramdpnd"), *args], capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertIn(message, result.stderr)

    def test_yaml_subset_flattening(self):
        flat = compare.flatten_yaml(CONFIG)
        self.assertEqual(flat["MemorySystem/plugins/[0]/ControllerPlugin/impl"], "TraceRecorder")
        self.assertEqual(flat["Frontend/traces/[0]"], "ordinary.trace")
        with self.assertRaises(evidence.EvidenceError):
            compare.flatten_yaml("Frontend: {impl: BHO3}\n")

    def test_every_measure_has_a_role_and_hashed_definitions(self):
        hashes = compare.definitions()
        tables = compare.MEASURES | compare.EPISODE_MEASURES | compare.REQUEST_MEASURES | compare.ANALYSIS_MEASURES
        for name, spec in tables.items():
            self.assertIn(spec["role"], ("input", "output"), name)
            self.assertTrue(compare.USES[name] and all(key in hashes for key in compare.USES[name]), name)
            self.assertIn(name, compare.OBSERVES)
        self.assertEqual(sorted(name for name, spec in tables.items() if spec["role"] == "input"), ["act_row_containment", "bank_exclusivity", "mapping_support", "ordered_input", "stimulus_rows"])
        # The analysis definitions enter measurement equivalence: a change to one changes the hash its measures carry.
        for key in ("abo_storm", "mitigation_work", "recovery_classification", "refresh_collision", "mapping_support", "rank_offsets", "refresh_phase", "ordered_input", "alert_latency"):
            self.assertIn(key, hashes)

    def test_version_constants_match_their_contract_documents(self):
        documents = {"CONTRACT_VERSION": ROOT / "docs/contracts/comparison-contract.md", "FORMAT_VERSION": ROOT / "docs/contracts/capsules.md", "VIEW_MODEL_VERSION": ROOT / "docs/contracts/view-model.md"}
        found = {}
        for path in (ROOT / "scripts").glob("*.py"):
            found.update(re.findall(r'^([A-Z_]+_VERSION) = "(\d+\.\d+)"$', path.read_text(), re.M))
        self.assertEqual(set(found), set(documents), "every dotted version constant must name the document it implements")
        for name, document in documents.items():
            self.assertRegex(document.read_text(), rf"(?m)^Version: {re.escape(found[name])} ", name)

    def test_quantiles_follow_the_stated_convention_and_empty_groups_are_unavailable(self):
        self.assertEqual([measures.quantile([1, 2, 3, 4], 0.5), measures.quantile(list(range(1, 101)), 0.99), measures.quantile([5], 0.01)], [3, 100, 5])
        for name in ("alert_latency", "recovery_latency", "request_latency"):
            self.assertEqual((compare.EPISODE_MEASURES | compare.REQUEST_MEASURES)[name]["statistics"], measures.QUANTILE_RULE, name)
        self.assertIn(measures.QUANTILE_RULE, (ROOT / "docs/contracts/measures.md").read_text())
        self.assertEqual(measures.distribution([]), {"count": 0, "min": None, "median": None, "max": None, "mean": None})
        self.assertEqual((measures.shown(None, ".1f"), measures.shown(0.0, ".1f")), ("n/a", "0.0"))
        absent = measures.result("not_modeled", None, {}, "fixture")
        level = {name: absent for name in ("episode_counts", "interruption", "alert_latency", "recovery_latency")}
        level["request_latency"] = measures.result("observed", {"probe.trace": measures.result("observed", {"count": 1, "mean_ns": 1.0, "p99_ns": 1.0, "max_ns": 1.0, "logged_until_core_cycle": 5}, {})}, {})
        level["rfm_overlap"] = measures.result("observed", {"probe.trace": measures.result("observed", {"numerator": 0, "denominator": 1, "value": 0.0, "mean_overlapping_ns": None, "mean_other_ns": 1.0}, {})}, {})
        level["request_scope"] = {}
        text = "\n".join(compare.episode_lines("a", level))
        self.assertIn("mean n/a ns overlapping", text)

    def test_yaml_outside_the_subset_fails_closed(self):
        # Audit F11: one fixture per construct the subset excludes; each must raise, never flatten to a plausible map.
        cases = {
            "duplicate key": "a: 1\na: 2\n",
            "flow sequence item": "a:\n  - [1, 2]\n",
            "flow mapping item": "a:\n  - {b: 1}\n",
            "anchor on a key": "&x a: 1\n",
            "alias value": "a: 1\nb: *x\n",
            "second document": "a: 1\n---\nb: 2\n",
            "tab in indentation": "a:\n\tb: 1\n",
            "multi-line quoted scalar": "a: 'one\n  b: two'\n",
            "indented line under a scalar": "a: 1\n  b: 2\n",
            "key path collision": "a/b: 1\na:\n  b: 2\n",
            "duplicate parent mapping": "a:\n  b: 1\na:\n  c: 2\n",
            "duplicate nested parent mapping": "x:\n  a:\n    b: 1\n  a:\n    c: 2\n",
            "duplicate parent of a sequence": "a:\n  - 1\na:\n  - 2\n",
            "duplicate parent inside one sequence item": "l:\n  - a:\n      b: 1\n    a:\n      c: 2\n",
            "scalar, then mapping": "a: 1\na:\n  b: 2\n",
            "mapping, then scalar": "a:\n  b: 1\na: 2\n",
            "empty mapping, then scalar": "a:\nb: 1\na: 2\n",
        }
        for name, text in cases.items():
            with self.subTest(name), self.assertRaises(evidence.EvidenceError):
                compare.flatten_yaml(text)
        # The same key in two sequence items is two paths, not a duplicate.
        self.assertEqual(compare.flatten_yaml("l:\n  - a:\n      b: 1\n  - a:\n      b: 2\n"), {"l/[0]/a/b": "1", "l/[1]/a/b": "2"})
        plugins = "M:\n  plugins:\n" + "".join(f"    - P:\n        impl: {impl}\n" for impl in ("X", "X", "X#2"))
        with self.assertRaisesRegex(evidence.EvidenceError, "collide"):
            compare.plugin_keys(compare.flatten_yaml(plugins))

    def test_event_cache_round_trips_and_ignores_a_corrupt_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = make(root, "cached")
            saved, evidence.EVENT_CACHE = evidence.EVENT_CACHE, root / "cache"
            try:
                first = list(evidence.text_events(run, "wmb"))
                (entry,) = list(evidence.EVENT_CACHE.iterdir())
                self.assertEqual(list(evidence.text_events(run, "wmb")), first)
                entry.write_text("[[1,")
                self.assertEqual(list(evidence.text_events(run, "wmb")), first)
            finally:
                evidence.EVENT_CACHE = saved

    def test_tampered_cache_payload_is_detected_and_never_reaches_verify(self):
        # Regression fixture of audit finding F01: a cache entry rewritten to hold a command absent from the native trace.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = make(root, "tampered")
            saved, evidence.EVENT_CACHE = evidence.EVENT_CACHE, root / "cache"
            try:
                native = list(evidence.text_events(run, "wmb"))
                (entry,) = list(evidence.EVENT_CACHE.iterdir())
                entry.write_text(entry.read_text().replace("ACT", "FAKE"))
                self.assertEqual(evidence.verify(run)["status"], "VALID")
                self.assertEqual(list(evidence.text_events(run, "wmb")), native)
                self.assertNotIn("FAKE", {event["command"] for event in evidence.text_events(run, "wmb")})
                # With a valid cache entry present and the native parser yielding nothing, only a verify() that parses natively sees an empty trace.
                with unittest.mock.patch.object(evidence, "_text_trace", return_value=iter(())):
                    self.assertEqual(evidence.verify(run)["status"], "INVALID")
            finally:
                evidence.EVENT_CACHE = saved

    def test_cached_and_uncached_comparisons_are_byte_identical(self):
        a, b = make(self.root, "a"), make(self.root, "b", trace=TRACE[:2])
        saved = evidence.EVENT_CACHE, dict(evidence.CACHE)
        evidence.EVENT_CACHE = self.root / "cache"
        outputs = []
        try:
            for enabled in (True, True, False):
                evidence.CACHE.update(enabled=enabled, reads=[])
                result = compare.compare(a, b, intervention=[])
                outputs.append((result.pop("cache"), compare.to_json(result)))
        finally:
            evidence.EVENT_CACHE = saved[0]
            evidence.CACHE.clear(); evidence.CACHE.update(saved[1])
        self.assertEqual(outputs[0][1], outputs[1][1])
        self.assertEqual(outputs[0][1], outputs[2][1])
        self.assertEqual([sorted({e["status"] for e in report["entries"]}) for report, _ in outputs], [["hit", "miss"], ["hit"], []])
        self.assertFalse(outputs[2][0]["enabled"])

    def test_unavailable_measure_has_no_claim_level(self):
        # Audit F03: the synthetic runs carry no PRAC debug output, so every episode measure is not_modeled in both runs.
        result = self.pair(intervention=[], with_episodes=True)
        for name in compare.EPISODE_MEASURES:
            self.assertEqual(result["episodes"]["a"][name]["status"], "not_modeled", name)
            self.assertIsNone(result["measures"][name]["claim_level"], name)
            self.assertIn("a: not_modeled", " ".join(result["measures"][name]["reasons"]), name)
        self.assertEqual(result["measures"]["command_counts"]["claim_level"], "controlled")

    def test_two_end_latency_results_are_gated_per_end(self):
        # A run with debug events reports alert_latency and recovery_latency per end, not as one result.
        observed = {"derived_end": measures.result("observed", {"count": 1}, {}), "delay_end": measures.result("observed", {"count": 1}, {})}
        censored = dict(observed, delay_end=measures.result("inconclusive", None, {}, "every episode in the window is censored"))
        kept = compare.gate_on_status({"claim_level": "controlled", "reasons": []}, [("a", observed), ("b", observed)])
        self.assertEqual(kept["claim_level"], "controlled")
        gated = compare.gate_on_status({"claim_level": "controlled", "reasons": []}, [("a", observed), ("b", censored)])
        self.assertIsNone(gated["claim_level"])
        self.assertIn("b delay_end: inconclusive", " ".join(gated["reasons"]))

    def test_window_dependent_measure_is_exploratory_without_a_declared_window(self):
        # Audit F02: every field satisfied except an inconclusive observation window.
        fields = {name: {"basis": "checked", "assessment": "satisfied"} for name in compare.FIELDS}
        fields["observation_window"] = {"basis": "unknown", "assessment": "inconclusive"}
        measures = compare.validity(fields, ("VALID", "VALID"), compare.EPISODE_MEASURES | compare.MEASURES)
        for name in ("interruption", "alert_latency", "recovery_latency"):
            self.assertEqual(measures[name]["claim_level"], "exploratory", name)
        for name in ("command_counts", "command_alignment", "episode_counts"):
            self.assertEqual(measures[name]["claim_level"], "controlled", name)

    def test_measure_dependencies_match_the_measures_contract_table(self):
        text = (ROOT / "docs/contracts/measures.md").read_text().split("### Contract dependencies", 1)[1].split("\n\n## ", 1)[0]
        common = {"intervention", "controlled_variables"}
        code = compare.MEASURES | compare.EPISODE_MEASURES | compare.REQUEST_MEASURES | compare.ANALYSIS_MEASURES
        seen = []
        for row in [line for line in text.splitlines() if line.startswith("| ") and "`" in line.split("|")[3]]:
            also, implemented = row.split("|")[2], row.split("|")[3]
            expected = common | set(re.findall(r"`([a-z_]+)`", also))
            for name in re.findall(r"`([a-z_]+)`", implemented):
                seen.append(name)
                self.assertEqual(set(code[name]["depends_on"]), expected, name)
        self.assertEqual(sorted(seen), sorted(code))

    def test_observation_and_measurement_equivalence_are_assessed_per_measure(self):
        # Audit F08: a command-level match says nothing about request or mechanism events.
        result = self.pair(intervention=[], with_episodes=True)
        self.assertEqual(result["contract"]["observation_equivalence"]["assessment"], "satisfied")
        self.assertEqual(result["measures"]["command_counts"]["observation_equivalence"]["assessment"], "satisfied")
        for name in ("alert_latency", "recovery_latency", "episode_counts"):
            self.assertEqual(result["measures"][name]["observation_equivalence"]["assessment"], "inconclusive", name)
            self.assertIn("mechanism", result["measures"][name]["observation_equivalence"]["note"], name)
        self.assertIn("episode:abo_recovery", result["measures"]["recovery_latency"]["definition_hashes"])
        self.assertIn("command_parser", result["measures"]["command_counts"]["definition_hashes"])
        self.assertNotIn("latency_log_parser", result["measures"]["command_counts"]["definition_hashes"])

    def test_zero_or_one_frontend_needs_dropped_stimuli_and_others_do_not(self):
        dropping = CONFIG.replace("impl: BHO3", "impl: ReadWriteTrace")
        result = compare.compare(make(self.root, "rw_a", config=dropping), make(self.root, "rw_b", config=dropping), intervention=[])
        work = result["contract"]["workload_equivalence"]
        self.assertEqual(work["assessment"], "inconclusive")
        self.assertEqual(work["evidence"][0]["dropped_stimuli"]["assessment"], "inconclusive")
        ordinary = self.pair(intervention=[])["contract"]["workload_equivalence"]
        self.assertEqual((ordinary["assessment"], ordinary["evidence"][0]["dropped_stimuli"]["assessment"]), ("satisfied", "not_applicable"))

    def test_plugins_are_keyed_by_impl_and_insertion_is_one_declared_change(self):
        base = {"M/plugins/[0]/P/impl": "TraceRecorder", "M/plugins/[0]/P/path": "t"}
        inserted = {"M/plugins/[0]/P/impl": "PRAC", "M/plugins/[0]/P/debug": "true", "M/plugins/[1]/P/impl": "TraceRecorder", "M/plugins/[1]/P/path": "t"}
        a, b = compare.plugin_keys(base), compare.plugin_keys(inserted)
        self.assertEqual((a["M/plugins/order"], b["M/plugins/order"], b["M/plugins/TraceRecorder/P/path"]), ("TraceRecorder", "PRAC, TraceRecorder", "t"))
        diff = [dict(item, path="config/" + item["path"]) for item in compare.differences(a, b)]
        self.assertTrue(all(compare.explained(item, ["config/M/plugins/PRAC"]) for item in diff))
        swapped = compare.plugin_keys({"M/plugins/[0]/P/impl": "TraceRecorder", "M/plugins/[1]/P/impl": "PRAC", "M/plugins/[1]/P/debug": "true", "M/plugins/[0]/P/path": "t"})
        order = next(dict(item, path="config/" + item["path"]) for item in compare.differences(b, swapped) if item["path"] == "M/plugins/order")
        self.assertFalse(compare.explained(order, ["config/M/plugins/PRAC/P/debug"]))
        self.assertEqual(compare.plugin_keys({"M/plugins/[0]/P/impl": "X", "M/plugins/[1]/P/impl": "X"})["M/plugins/order"], "X, X#2")

    @needs("evidence", any(evidence.load_metadata(run)[0] for run in evidence.discover()), "no recorded runs in this checkout")
    def test_existing_run_records_compare_with_themselves(self):
        for run in evidence.discover():
            # shortcut: large experiment traces (E1, ~860k records) are skipped to keep the offline check fast.
            if sum(path.stat().st_size for path in run.glob("commands/trace.ch*")) + sum(path.stat().st_size for path in run.glob("*.ram2bin")) > 1_000_000:
                continue
            if evidence.load_metadata(run)[0] and evidence.verify(run)["status"] in ("VALID", "UNVERIFIED"):
                result = compare.compare(run, run, intervention=[])
                self.assertEqual(result["commands"]["command_alignment"].get("outcome", "not_aligned") in ("identical", "not_aligned"), True)

    def test_rfm_overlap_uses_half_open_rfm_interval_in_memory_cycles(self):
        # Frontend 8, memory 3: memory_cycle(c) = 3 * (c - 1) // 8 + 1. One RFMab at 100 with tRFM 10 covers [100, 110).
        overlaps = compare.overlap_counter([100], 10, 8, 3)
        self.assertTrue(overlaps(280, 20))  # lifetime [98, 105]
        self.assertFalse(overlaps(263, 23))  # [90, 99] ends before the issue
        self.assertFalse(overlaps(300, 8))  # [110, 113] starts at issue + tRFM
        self.assertTrue(overlaps(289, 0))  # [109, 109]
        self.assertFalse(overlaps(320, 20))  # [113, 120]

    def test_absent_observation_is_not_modeled_and_inconsistency_is_inconclusive(self):
        self.assertEqual(compare.absent(evidence.EvidenceError("no PRAC plugin with debug: true; the mechanism events are absent"))["status"], "not_modeled")
        self.assertEqual(compare.absent(evidence.EvidenceError("alert at cycle 5 before the previous recovery ended"))["status"], "inconclusive")
        fields = {name: {"basis": "checked", "assessment": "satisfied"} for name in compare.FIELDS}
        fields["workload_equivalence"]["assessment"] = "violated"
        levels = compare.validity(fields, ("VALID", "VALID"), compare.EPISODE_MEASURES | compare.REQUEST_MEASURES)
        # measures.md "Contract dependencies": latency and interruption do not depend on workload_equivalence; counts and request latency do.
        self.assertEqual({name: measure["claim_level"] for name, measure in levels.items()}, {"episode_counts": "exploratory", "interruption": "controlled", "alert_latency": "controlled", "recovery_latency": "controlled", "request_latency": "exploratory", "rfm_overlap": "exploratory"})


if __name__ == "__main__":
    unittest.main()
