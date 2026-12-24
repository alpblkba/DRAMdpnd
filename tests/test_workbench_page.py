"""Renderer bundle consistency, tokens and page assembly (docs/frontend.md)."""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import capsule  # noqa: E402
import view_model  # noqa: E402
import workbench_page  # noqa: E402
from test_cli_compat import load_cli  # noqa: E402


def copied_workbench(folder):
    return Path(shutil.copytree(ROOT / "workbench", Path(folder) / "workbench", ignore=shutil.ignore_patterns("node_modules")))


class Bundle(unittest.TestCase):
    def test_the_bundle_matches_its_manifest_and_its_sources(self):
        self.assertEqual(workbench_page.bundle_problems(), ([], []))

    def test_changed_outputs_and_changed_sources_are_told_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = copied_workbench(folder)
            self.assertEqual(workbench_page.bundle_problems(copy), ([], []))
            (copy / "src/main.ts").write_text("export {};\n")
            (copy / "src/model/added.ts").write_text("export {};\n")
            (copy / "src/styles/layout.css").unlink()
            integrity, stale = workbench_page.bundle_problems(copy)
            self.assertEqual((integrity, stale), ([], ["src/main.ts changed after the bundle was built", "src/model/added.ts was added after the bundle was built", "src/styles/layout.css was removed after the bundle was built"]))
            with (copy / "bundle/renderer.js").open("a") as handle:
                handle.write(";")
            self.assertEqual(workbench_page.bundle_problems(copy)[0], ["renderer.js differs from the hash recorded when it was built"])
            for text in ("not json", "[]", '{"outputs": 1, "inputs": {}}'):
                (copy / "bundle/provenance.json").write_text(text)
                self.assertTrue(workbench_page.bundle_problems(copy)[0], text)

    def test_the_manifest_records_tools_and_no_machine_details(self):
        text = (ROOT / "workbench/bundle/provenance.json").read_text()
        record, package = json.loads(text), json.loads((ROOT / "workbench/package.json").read_text())
        self.assertEqual(set(record["tools"]), {"node", "npm", "typescript", "esbuild"})
        self.assertEqual({name: record["tools"][name] for name in ("typescript", "esbuild")}, package["devDependencies"])
        self.assertNotRegex(text, r"/(?:Users|home|private|tmp)/|\d{4}-\d{2}-\d{2}")

    def test_the_lockfile_holds_only_the_two_tools_and_their_platform_packages(self):
        packages = {name.removeprefix("node_modules/") for name in json.loads((ROOT / "workbench/package-lock.json").read_text())["packages"] if name}
        self.assertEqual({name for name in packages if not name.startswith(("@esbuild/", "@typescript/typescript-"))}, {"esbuild", "typescript"})

    def test_sizes_stay_within_budget(self):
        self.assertLessEqual((ROOT / "workbench/bundle/renderer.js").stat().st_size, 150 * 1000)
        self.assertLessEqual((ROOT / "workbench/bundle/renderer.css").stat().st_size, 30 * 1000)


class Embedding(unittest.TestCase):
    def test_no_text_can_end_the_data_element_and_every_text_survives(self):
        for case in json.loads((ROOT / "tests/fixtures/view-model/adversarial.json").read_text())["cases"]:
            text = workbench_page.embedded({case["text"]: [case["text"], "<!--", "]]>"]})
            self.assertNotRegex(text, "[<>&\u2028\u2029]")
            self.assertEqual(json.loads(text), {case["text"]: [case["text"], "<!--", "]]>"]})
        with self.assertRaises(ValueError):
            workbench_page.embedded({"value": float("nan")})

    def test_the_policy_allows_exactly_the_two_inline_texts(self):
        page = workbench_page.assemble({"text": "</script><script>alert(1)</script>"})
        policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page)[1]
        rules = dict(part.strip().split(" ", 1) for part in policy.split(";"))
        script, styles = re.search(r"<script>(.*?)</script>", page, re.S)[1], re.search(r"<style>(.*?)</style>", page, re.S)[1]
        self.assertEqual(rules, {"default-src": "'none'", "script-src": workbench_page.source_hash(script), "style-src": workbench_page.source_hash(styles), "img-src": "data:", "base-uri": "'none'", "form-action": "'none'"})
        self.assertEqual((page.count("<script"), page.count("</script>")), (2, 2))
        self.assertLess(page.index("Content-Security-Policy"), page.index("<style>"))
        self.assertEqual(script, (ROOT / "workbench/bundle/renderer.js").read_text())

    def test_a_bundle_that_could_end_its_element_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = copied_workbench(folder)
            (copy / "bundle/renderer.js").write_text("'</SCRIPT>'")
            with self.assertRaises(workbench_page.PageError):
                workbench_page.assemble({}, copy)


def result(status="VALID", version=capsule.FORMAT_VERSION, issues=()):
    return {"status": status, "format_version": version, "issues": list(issues)}


class Selection(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ids = [f"2026010{day}T000000Z-00000000000{day}" for day in (1, 2, 3)]
        for name in self.ids:
            (self.root / "sample" / name).mkdir(parents=True)
            (self.root / "sample" / name / capsule.MANIFEST).write_text("{}")
        self.results = {}
        for patch in (mock.patch.object(capsule, "CAPSULES", self.root), mock.patch.object(capsule, "check", lambda folder: self.results[Path(folder).name])):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_only_valid_candidate_is_selected_and_the_others_are_explained(self):
        self.results = dict(zip(self.ids, (result("INVALID", "0.1", ["old format"]), result(), result("INVALID", issues=["a file differs"]))))
        folder, _, excluded = workbench_page.select("sample")
        self.assertEqual((folder.name, excluded), (self.ids[1], [f"excluded sample/{self.ids[0]}: old format", f"excluded sample/{self.ids[2]}: a file differs"]))

    def test_no_or_several_valid_candidates_need_an_exact_identity(self):
        for results, count in (((result(), result(), result("INVALID")), 2), ((result("INVALID"),) * 3, 0)):
            self.results = dict(zip(self.ids, results))
            with self.assertRaisesRegex(workbench_page.PageError, f"{count} valid capsules under sample; name one as NAME/CAPSULE_ID") as caught:
                workbench_page.select("sample")
            self.assertEqual(caught.exception.code, 2)

    def test_an_exact_identity_is_taken_or_refused_as_it_checks(self):
        self.results = dict(zip(self.ids, (result(), result("INVALID", issues=["a file differs"]), result())))
        self.assertEqual(workbench_page.select(f"sample/{self.ids[0]}")[0].name, self.ids[0])
        with self.assertRaisesRegex(workbench_page.PageError, "is INVALID: a file differs") as caught:
            workbench_page.select(f"sample/{self.ids[1]}")
        self.assertEqual(caught.exception.code, 1)
        for reference in ("sample/20260109T000000Z-000000000009", "other", "../sample", "sample/../sample"):
            with self.assertRaises(capsule.CapsuleError):
                workbench_page.select(reference)


class Route(unittest.TestCase):
    document = json.loads((ROOT / "tests/fixtures/view-model/synthetic.json").read_text())

    def test_the_address_names_the_requested_view(self):
        base = "#/capsule/synthetic-fixture/synthetic-capsule/"
        for target, expected in (({}, "overview"), ({"view": "evidence"}, "evidence"), ({"view": "measure"}, "measure"), ({"measure": "synthetic_beta.list"}, "measure/synthetic_beta.list"), ({"pair": "synthetic-run-w:synthetic-run-x"}, "comparison/synthetic-run-w:synthetic-run-x")):
            self.assertEqual(workbench_page.route(self.document, **target), base + expected)

    def test_unknown_and_misplaced_targets_are_refused(self):
        for target in ({"measure": "none"}, {"pair": "synthetic-run-w:synthetic-run-y"}, {"view": "evidence", "measure": "synthetic_beta.list"}, {"view": "measure", "pair": "synthetic-run-w:synthetic-run-x"}):
            with self.assertRaises(workbench_page.PageError) as caught:
                workbench_page.route(self.document, **target)
            self.assertEqual(caught.exception.code, 2)


CAPSULE = ROOT / "runs/capsules/e1-refs-sweep/20261222T022145Z-fb36446bdfbd"


class OpenCommand:
    """Runs `open capsule` with its page and renderer in a temporary directory. A subclass says where the capsule or the document comes from."""

    def run_open(self, *arguments, change=None, terminal=False, environment=()):
        cli = load_cli()
        with tempfile.TemporaryDirectory() as folder:
            copy, output = copied_workbench(folder), Path(folder).resolve() / "page/index.html"
            if change:
                change(copy)
            real_write, real_source = workbench_page.write, workbench_page.renderer_source
            out, err = io.StringIO(), io.StringIO()
            out.isatty = lambda: terminal
            with mock.patch.object(workbench_page, "write", lambda *a, **k: real_write(*a, output=output, directory=copy, **k)), mock.patch.object(workbench_page, "renderer_source", lambda directory=copy: real_source(directory)), \
                    self.source(), mock.patch.object(cli.webbrowser, "open") as browser, \
                    mock.patch.dict(os.environ, dict(environment)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                if "CI" not in dict(environment):
                    os.environ.pop("CI", None)
                code = cli.main(["open", "capsule", *arguments])
            return code, out.getvalue(), err.getvalue(), output.read_text() if output.is_file() else None, browser.call_count, output


class OpenSynthetic(OpenCommand, unittest.TestCase):
    """The command on the committed synthetic document, which stands in for the capsule and its document."""

    @contextlib.contextmanager
    def source(self):
        def build(folder, check=None, renderer=None, page_directory=None):
            document = json.loads((ROOT / "tests/fixtures/view-model/synthetic.json").read_text())
            document["sources"]["renderer"] = renderer
            self.assertEqual(view_model.problems(document), [])
            return document
        with mock.patch.object(workbench_page, "select", lambda reference: (Path("synthetic/20260101T000000Z-000000000000"), {}, [])), mock.patch.object(view_model, "build", build):
            yield

    def test_the_page_holds_the_document_and_the_address_names_the_view(self):
        code, out, err, page, opened, output = self.run_open("synthetic", "--view", "evidence", "--print", terminal=True)
        self.assertEqual((code, opened), (0, 0))
        source = json.loads((ROOT / "tests/fixtures/view-model/synthetic.json").read_text())["sources"]["capsule"]
        self.assertEqual(out, f"{output.as_uri()}#/capsule/{source['name']}/{source['capsule_id']}/evidence\n")
        self.assertEqual(json.loads(re.search(r'id="view-model">(.*?)</script>', page, re.S)[1])["sources"]["capsule"], source)

    def test_a_browser_opens_only_on_a_terminal_outside_ci(self):
        for terminal, environment, count in ((True, [], 1), (False, [], 0), (True, [("CI", "1")], 0), (True, [("CI", "")], 0)):
            self.assertEqual(self.run_open("synthetic", terminal=terminal, environment=environment)[4], count, (terminal, environment))

    def test_a_bundle_that_differs_from_its_manifest_writes_no_page(self):
        code, out, err, page, _, _ = self.run_open("synthetic", "--print", change=lambda copy: (copy / "bundle/renderer.css").write_text("body{}"))
        self.assertEqual((code, out, page), (1, "", None))
        self.assertIn("does not match its provenance manifest: renderer.css differs", err)

    def test_a_stale_renderer_writes_a_page_that_says_so(self):
        code, _, err, page, _, _ = self.run_open("synthetic", "--print", change=lambda copy: (copy / "src/main.ts").write_text("export {};\n"))
        self.assertEqual(code, 0)
        self.assertIn("warning: the renderer bundle is older than its sources (src/main.ts changed after the bundle was built)", err)
        self.assertIn('"state":"stale"', page)

    def test_a_refused_view_writes_nothing(self):
        for arguments in (("--measure", "none"), ("--pair", "a:b"), ("--measure", "none", "--view", "evidence")):
            found = self.run_open("synthetic", *arguments)
            self.assertEqual((found[0], found[1], found[3]), (2, "", None), arguments)


@needs("evidence", CAPSULE.is_dir(), "the e1-refs-sweep capsule is not on this machine")
class Open(OpenCommand, unittest.TestCase):
    """The command on the stored capsule. The native comparison is left to `capsule check`."""
    @classmethod
    def setUpClass(cls):
        cls.checked = capsule.check(CAPSULE, identity=lambda run: None)

    def source(self):
        return mock.patch.object(capsule, "check", lambda path: self.checked if Path(path) == CAPSULE else result("INVALID", "0.1", ["old format"]))

    def test_print_writes_the_page_and_prints_its_address_only(self):
        code, out, err, page, opened, output = self.run_open("e1-refs-sweep", "--measure", "recovery_latency.derived_end", "--print", terminal=True)
        self.assertEqual((code, opened), (0, 0))
        self.assertEqual(out, f"{output.as_uri()}#/capsule/e1-refs-sweep/{CAPSULE.name}/measure/recovery_latency.derived_end\n")
        self.assertIn(f"open: selected e1-refs-sweep/{CAPSULE.name}\n", err)
        self.assertLess(len(page.encode()), 5 * 1000 * 1000)
        data = re.search(r'id="view-model">(.*?)</script>', page, re.S)[1]
        self.assertLess(len(data.encode()), 3 * 1000 * 1000)
        for private in (str(Path.home()), "private/", "tracelog", "docker"):
            self.assertNotIn(private, page)

    def test_a_browser_opens_only_on_a_terminal_outside_ci(self):
        self.assertEqual(self.run_open("e1-refs-sweep", terminal=True)[4], 1)
        self.assertEqual(self.run_open("e1-refs-sweep", terminal=False)[4], 0)
        self.assertEqual(self.run_open("e1-refs-sweep", terminal=True, environment=[("CI", "")])[4], 0)

    def test_a_bundle_that_differs_from_its_manifest_writes_no_page(self):
        code, out, err, page, _, _ = self.run_open("e1-refs-sweep", "--print", change=lambda copy: (copy / "bundle/renderer.css").write_text("body{}"))
        self.assertEqual((code, out, page), (1, "", None))
        self.assertIn("does not match its provenance manifest: renderer.css differs", err)

    def test_a_stale_renderer_writes_a_page_that_says_so(self):
        code, _, err, page, _, _ = self.run_open("e1-refs-sweep", "--print", change=lambda copy: (copy / "src/main.ts").write_text("export {};\n"))
        self.assertEqual(code, 0)
        self.assertIn("warning: the renderer bundle is older than its sources (src/main.ts changed after the bundle was built)", err)
        self.assertIn('"state":"stale"', page)

    def test_refusals_write_nothing(self):
        for arguments, code in ((("e1-refs-sweep", "--measure", "none"), 2), (("no-such-capsule",), 2)):
            found = self.run_open(*arguments)
            self.assertEqual((found[0], found[1], found[3]), (code, "", None))


# Every pair of tokens that text or a graphic is drawn with; text needs 4.5:1 and a graphic 3:1.
TEXT = [(ink, surface) for ink in ("text", "text-secondary", "link") for surface in ("surface", "surface-raised", "surface-sealed")]
GRAPHIC = [(mark, "surface") for mark in ("series", "axis", "line-strong", "focus")] + [("line-strong", "surface-raised"), ("series", "surface-raised"), ("line-strong", "surface-sealed"), ("focus", "surface-raised"), ("focus", "surface-sealed")]


def luminance(colour):
    parts = [int(colour[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    return sum(weight * (part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4) for weight, part in zip((0.2126, 0.7152, 0.0722), parts))


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class Tokens(unittest.TestCase):
    def test_every_token_pair_has_enough_contrast_in_both_themes(self):
        self.assertAlmostEqual(contrast("#000000", "#ffffff"), 21)
        light, dark = (dict(re.findall(r"--([\w-]+):\s*(#[0-9a-f]{6});", part)) for part in (ROOT / "workbench/src/styles/tokens.css").read_text().split("prefers-color-scheme: dark"))
        self.assertEqual(set(light), set(dark))
        for theme, values in (("light", light), ("dark", dark)):
            for pairs, limit in ((TEXT, 4.5), (GRAPHIC, 3)):
                for ink, surface in pairs:
                    with self.subTest(theme=theme, ink=ink, surface=surface):
                        self.assertGreaterEqual(contrast(values[ink], values[surface]), limit)


if __name__ == "__main__":
    unittest.main()
