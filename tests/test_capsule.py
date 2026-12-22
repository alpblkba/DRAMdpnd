import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import test_suite_isolation  # noqa: E402,F401
import capsule  # noqa: E402
import measures  # noqa: E402

# Synthetic capsules only: an invented definition, invented values and an invented run identity.
SPEC = {"version": "0.1", "role": "output", "value": "a test-only count"}
RUN = {"run_id": "20260101T000000Z-aaaaaa", "artifact": "wmb", "evidence_status": "VALID", "metadata_sha256": "1" * 64, "output_manifest_sha256": "4" * 64, "simulator_revision": "abc1234",
       "simulator_sha256": "5" * 64, "configuration_sha256": "2" * 64, "stimulus_sha256": {"s.trace": "3" * 64}, "started_at": "2026-01-01T00:00:00+00:00", "registration": None,
       "experiment": {"name": "x", "configuration": "c1"}}


def manifest_and_files(run=RUN, instance=None):
    instance = instance or measures.instance("test_count", SPEC, G=10)
    files = {f"outputs/{run['run_id']}.json": {"test_count": {"instance": instance, "output": measures.result("observed", {"count": 3}, {})}},
             f"configuration/{run['run_id']}.json": {"Top/refs": "1"}, "limitations.json": {}}
    manifest = {"format_version": capsule.FORMAT_VERSION, "name": "synthetic", "created_at": "2026-01-02T00:00:00+00:00", "runs": [run], "pairs": [], "analysis_parameters": {"storm_gap": 10, "window": None},
                "definitions": {"measures": {"test_count": {"version": "0.1", "role": "output", "hash": measures.spec_hash(SPEC)}}, "components": {"parser": "6" * 64}, "instances": {instance["hash"]: instance}},
                "register": {"sha256": "7" * 64, "version": 1, "rules": {}}, "dramdpnd": {"revision": None, "working_tree_differs": True}}
    return manifest, files, instance


def make(root, **options):
    manifest, files, instance = manifest_and_files(**options)
    return capsule.seal(Path(root), manifest, files), instance


def rewrite_manifest(folder, change):
    manifest = json.loads((folder / "manifest.json").read_text())
    change(manifest)
    (folder / "manifest.json").write_text(json.dumps(manifest))


class Capsules(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="dramdpnd-capsule-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.identity = lambda run_id: dict(RUN)

    def test_a_sealed_capsule_is_valid_and_its_documentation_is_reported_apart(self):
        folder, _ = make(self.root)
        result = capsule.check(folder, self.identity)
        self.assertEqual((result["status"], result["issues"], result["documentation"], result["native_verification"]), ("VALID", [], "incomplete", {RUN["run_id"]: "verified"}))
        self.assertEqual((result["manifest_sha256"], result["capsule_id"]), (capsule.manifest_hash(folder), folder.name))
        self.assertEqual(folder.name, capsule.capsule_id(json.loads((folder / "manifest.json").read_text())))

    def test_annotations_complete_the_documentation_without_changing_identity_or_evidence(self):
        folder, _ = make(self.root)
        before = capsule.manifest_hash(folder)
        (folder / "annotations.json").write_text(json.dumps({"intent": "test intent", "findings": "test findings"}))
        result = capsule.check(folder, self.identity)
        self.assertEqual((result["status"], result["documentation"], result["manifest_sha256"], result["capsule_id"]), ("VALID", "complete", before, folder.name))
        (folder / "annotations.json").write_text("[1]")
        self.assertEqual((capsule.check(folder, self.identity)["status"], capsule.check(folder, self.identity)["documentation"]), ("VALID", "malformed"))

    def test_a_manifest_with_only_identity_and_annotation_fields_is_invalid(self):
        # format_version, capsule_id, intent and findings alone were once accepted as VALID.
        folder = self.root / "20260101T000000Z-000000000000"
        folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps({"format_version": capsule.FORMAT_VERSION, "capsule_id": folder.name, "intent": "x", "findings": "y"}))
        result = capsule.check(folder, self.identity)
        self.assertEqual(result["status"], "INVALID")
        self.assertIn("manifest field runs is missing or not a list", result["issues"])

    def test_malformed_manifests_give_diagnostics_not_exceptions(self):
        folder = self.root / "20260101T000000Z-000000000000"
        folder.mkdir()
        for text, issue in (("[1]", "manifest is not a JSON object"), ("{", "manifest unreadable"), (json.dumps({"format_version": capsule.FORMAT_VERSION, "runs": "x"}), "manifest field capsule_id is missing")):
            with self.subTest(text=text):
                (folder / "manifest.json").write_text(text)
                result = capsule.check(folder, self.identity)
                self.assertEqual(result["status"], "INVALID")
                self.assertTrue(result["issues"][0].startswith(issue), result["issues"])

    def test_changing_manifest_content_breaks_the_identity(self):
        # A changed manifest once kept its capsule identity.
        folder, _ = make(self.root)
        rewrite_manifest(folder, lambda manifest: manifest.update(name="changed"))
        self.assertIn("is not the identity its content implies", capsule.check(folder, self.identity)["issues"][0])
        moved = make(self.root / "other")[0].rename(self.root / "other" / "20260102T000000Z-ffffffffffff")
        self.assertIn("differs from the directory", " ".join(capsule.check(moved, self.identity)["issues"]))

    def test_structurally_incomplete_evidence_is_invalid(self):
        cases = {
            "no run": (lambda m: m.update(runs=[]), "the manifest records no run"),
            "run lacks fields": (lambda m: m["runs"][0].pop("simulator_sha256"), "run record 1 lacks simulator_sha256"),
            "outputs not inventoried": (lambda m: m["files"].pop(f"outputs/{RUN['run_id']}.json"), f"run {RUN['run_id']}: outputs/{RUN['run_id']}.json is not in the file inventory"),
            "unsafe path": (lambda m: m["files"].update({"../x.json": "0" * 64}), "file inventory entry '../x.json' is not a safe relative path with a SHA-256"),
            "no definitions": (lambda m: m["definitions"].update(instances={}), "definitions needs non-empty measures, components and instances"),
            "pair without run": (lambda m: m.update(pairs=[{"a": RUN["run_id"], "b": "missing"}]), "names a run the manifest does not record"),
        }
        for name, (change, issue) in cases.items():
            with self.subTest(name=name):
                manifest, files, _ = manifest_and_files()
                manifest = json.loads(json.dumps(manifest))
                manifest["files"] = {relative: "0" * 64 for relative in files}
                change(manifest)
                manifest["capsule_id"] = capsule.capsule_id(manifest)
                folder = self.root / name.replace(" ", "-") / manifest["capsule_id"]
                folder.mkdir(parents=True)
                (folder / "manifest.json").write_text(json.dumps(manifest))
                result = capsule.check(folder, self.identity)
                self.assertEqual(result["status"], "INVALID")
                self.assertTrue(any(issue in item for item in result["issues"]), result["issues"])

    def test_a_stored_output_whose_instance_the_manifest_does_not_list_is_invalid(self):
        listed = measures.instance("test_count", SPEC, G=10)
        manifest, files, _ = manifest_and_files(instance=measures.instance("test_count", SPEC, G=11))
        manifest["definitions"]["instances"] = {listed["hash"]: listed}
        folder = capsule.seal(self.root, manifest, files)
        self.assertIn("is not the one the manifest lists", capsule.check(folder, self.identity)["issues"][0])

    def test_nested_content_of_the_wrong_type_gives_diagnostics_not_exceptions(self):
        # An instance hash holding a list once raised TypeError; a configuration array was VALID and failed later in a reader.
        second = dict(RUN, run_id="20260101T000001Z-bbbbbb")

        def outputs(files, change):
            entry = files[f"outputs/{RUN['run_id']}.json"]["test_count"]
            change(entry)

        cases = {
            "instance hash list": (lambda m, f: outputs(f, lambda e: e["instance"].update(hash=[1])), "definition instance hash is not a SHA-256"),
            "instance parameters list": (lambda m, f: outputs(f, lambda e: (e["instance"].update(parameters=[1]), m["definitions"]["instances"].update({e["instance"]["hash"]: e["instance"]}))), "parameters is not an object"),
            "configuration array": (lambda m, f: f.update({f"configuration/{RUN['run_id']}.json": [1, 2]}), f"configuration/{RUN['run_id']}.json: is not a JSON object"),
            "registration list": (lambda m, f: m["runs"][0].update(registration=[1]), "registration is neither absent nor an object"),
            "listed instance not an object": (lambda m, f: m["definitions"]["instances"].update({"0" * 64: [1]}), "definitions.instances entry"),
            "pair contract array": (lambda m, f: (m["runs"].append(second), m["pairs"].append({"a": RUN["run_id"], "b": second["run_id"]}), f.update({f"pairs/{RUN['run_id']}__{second['run_id']}.json": [1],
                                    f"outputs/{second['run_id']}.json": f[f"outputs/{RUN['run_id']}.json"], f"configuration/{second['run_id']}.json": {}})), "has no contract object"),
        }
        for name, (change, issue) in cases.items():
            with self.subTest(name=name):
                manifest, files, _ = manifest_and_files()
                manifest, files = json.loads(json.dumps(manifest)), json.loads(json.dumps(files))
                change(manifest, files)
                folder = capsule.seal(self.root / name.replace(" ", "-"), manifest, files)
                result = capsule.check(folder, lambda run_id: None)
                self.assertEqual(result["status"], "INVALID")
                self.assertTrue(any(issue in item for item in result["issues"]), result["issues"])

    def test_a_tampered_added_or_removed_file_makes_the_capsule_invalid(self):
        folder, _ = make(self.root)
        path = folder / f"outputs/{RUN['run_id']}.json"
        path.write_text(path.read_text().replace('"count":3', '"count":4'))
        self.assertEqual(capsule.check(folder, self.identity)["issues"], [f"outputs/{RUN['run_id']}.json: hash differs from the manifest"])
        (folder / "extra.json").write_text("{}")
        (folder / "limitations.json").unlink()
        issues = capsule.check(folder, self.identity)["issues"]
        self.assertIn("extra.json: not listed in the manifest", issues)
        self.assertIn("limitations.json: missing", issues)

    def test_run_evidence_that_changed_is_invalid_and_absent_evidence_is_a_limitation(self):
        folder, _ = make(self.root)
        self.assertIn(f"run {RUN['run_id']}: metadata_sha256 differs from the capsule", capsule.check(folder, lambda run_id: dict(RUN, metadata_sha256="3" * 64))["issues"])
        self.assertIn(f"run {RUN['run_id']}: native evidence is INVALID", capsule.check(folder, lambda run_id: dict(RUN, evidence_status="INVALID"))["issues"])
        absent = capsule.check(folder, lambda run_id: None)
        self.assertEqual((absent["status"], absent["native_verification"]), ("VALID", {RUN["run_id"]: "unavailable"}))
        self.assertIn("not on this machine", absent["limitations"][0])

    def test_a_capsule_is_never_modified_and_an_unknown_format_is_refused(self):
        make(self.root)
        with self.assertRaises(capsule.CapsuleError):
            make(self.root)
        manifest, files, _ = manifest_and_files()
        folder = capsule.seal(self.root / "old", dict(manifest, format_version="0.1"), files)
        self.assertIn("capsule format '0.1' is not the expected", capsule.check(folder, self.identity)["issues"][0])

    def test_a_stored_output_is_read_only_under_its_expected_definition_version_and_hash(self):
        folder, instance = make(self.root)
        self.assertEqual(capsule.read_output(folder, RUN["run_id"], "test_count", instance)["value"], {"count": 3})
        with self.assertRaisesRegex(capsule.CapsuleError, r"computed under test_count 0\.1 .*expects 0\.2"):
            capsule.read_output(folder, RUN["run_id"], "test_count", dict(instance, version="0.2"))
        with self.assertRaisesRegex(capsule.CapsuleError, "expects 0.1"):
            capsule.read_output(folder, RUN["run_id"], "test_count", measures.instance("test_count", SPEC, G=11))

    def test_references_resolve_to_the_newest_capsule_and_reject_paths(self):
        folder, _ = make(self.root / "synthetic")
        later = self.root / "synthetic" / "20990101T000000Z-0123456789ab"
        shutil.copytree(folder, later)
        self.assertEqual(capsule.resolve("synthetic", self.root), later)
        for bad in ("../x", "synthetic/../../etc", "a/b/c", "synthetic/not-an-id"):
            with self.assertRaises(capsule.CapsuleError):
                capsule.resolve(bad, self.root)


if __name__ == "__main__":
    unittest.main()
