"""Recorded behaviour of the existing command line: no arguments, help, --help, an unknown command and `ui --no-open`."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
import workbench  # noqa: E402

def load_cli():
    loader = importlib.machinery.SourceFileLoader("dramdpnd_cli", str(ROOT / "bin/dramdpnd"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("dramdpnd_cli", loader))
    writes, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = writes
    return module


class Interpreter(unittest.TestCase):
    def test_an_older_python_is_refused_before_anything_needs_it(self):
        case = json.loads((ROOT / "tests/fixtures/cli/migrations.json").read_text())["interpreter"]
        cli, err = load_cli(), io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            cli.require_python(tuple(case["version"]))
        self.assertEqual({"exit_code": caught.exception.code, "stdout": [], "stderr": [err.getvalue()]}, case["after"])
        for version in ((3, 11, 0), (3, 14, 6, "final", 0), (4, 0, 0)):
            cli.require_python(version)

    def test_the_guard_runs_before_every_import_but_sys(self):
        text = (ROOT / "bin/dramdpnd").read_text()
        self.assertEqual([line for line in text.split("\nrequire_python()\n")[0].splitlines() if line.startswith(("import ", "from "))], ["import sys"])


class RecordedBehaviour(unittest.TestCase):
    def test_text_invocations_keep_their_bytes_and_exit_codes(self):
        # The bytes were declared changed (docs/contracts/cli.md) and are in tests/fixtures/cli/migrations.json. The stream and the exit code are not.
        for arguments, code, start, error in (([], 0, b"DRAMdpnd ", b""), (["help"], 0, b"Usage: dramdpnd", b""), (["--help"], 0, b"Usage: dramdpnd", b""), (["not-a-command"], 2, b"Usage: dramdpnd", b"unknown command 'not-a-command'\n")):
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, str(ROOT / "bin/dramdpnd"), *arguments], cwd=ROOT, capture_output=True, check=False)
                self.assertEqual((result.returncode, result.stdout[:len(start)], result.stderr), (code, start, error))

    def test_ui_no_open_prints_the_relative_path_and_writes_only_the_page(self):
        cli = load_cli()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "scripts").mkdir()
            shutil.copy(ROOT / "scripts/workbench-template.html", root / "scripts")
            before = {path for path in root.rglob("*")}
            out, err = io.StringIO(), io.StringIO()
            data = {"generated_at": "2026-01-01T00:00:00+00:00", "runs": [], "text": "</script>&"}
            with mock.patch.object(cli, "ROOT", root), mock.patch.object(workbench, "ROOT", root), mock.patch.object(workbench, "build_data", lambda: data), mock.patch.object(cli.webbrowser, "open") as browser, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["ui", "--no-open"])
            self.assertEqual((code, out.getvalue(), err.getvalue()), (0, "runs/workbench/index.html\n", ""))
            browser.assert_not_called()
            self.assertEqual({str(path.relative_to(root)) for path in set(root.rglob("*")) - before if path.is_file()}, {"runs/workbench/index.html"})
            head, tail = (ROOT / "scripts/workbench-template.html").read_text().split("__DRAMDPD_DATA__")
            page = (root / "runs/workbench/index.html").read_text()
            self.assertTrue(page.startswith(head) and page.endswith(tail))
            self.assertEqual(json.loads(page[len(head):len(page) - len(tail)]), data)


if __name__ == "__main__":
    unittest.main()
