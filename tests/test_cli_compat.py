"""Recorded behaviour of the existing command line: no arguments, help, --help, an unknown command and `ui --no-open`. A declared addition is listed in ADDED and nowhere else."""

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

# Standard output of the four text invocations at d0e20f1, byte for byte.
HELP = """\
Usage: dramdpnd {chronus|qprac|wmb|ramulator|status|doctor|runs|ui|help}
       dramdpnd {inspect|verify|analyze|perfetto|figures} RUN_ID
       dramdpnd ARTIFACT --experiment EXPERIMENT/CONFIGURATION [--relative] [--registration SNAPSHOT]
       dramdpnd atlas register RECORD
       dramdpnd atlas check RECORD... --capsule NAME[/CAPSULE_ID] [--json]
       dramdpnd capsule build NAME --runs RUN... [--pairs A:B...] [--intervention PATH] [--storm-gap CYCLES] [--window CYCLES]
       dramdpnd capsule check NAME[/CAPSULE_ID] [--json]
       dramdpnd compare RUN_A RUN_B [--json] [--intervention PATH] [--warmup CYCLES] [--context N] [--episodes] [--no-cache]
       dramdpnd analyze RUN_ID --summary; dramdpnd ARTIFACT --relative
       dramdpnd abo RUN_ID [--tail BASE_RUN] [--requests RUN_ID] [--storm-gap CYCLES] [--window CYCLES] [--json] [--no-cache]; dramdpnd align RUN_A RUN_B [--core NAME] [--json] [--no-cache]
       dramdpnd rules check [--pending]
       dramdpnd ui --no-open
       dramdpnd ramulator ramviz
Artifact commands run one bounded ordinary workload. Existing runs are never overwritten.
Example: dramdpnd runs; dramdpnd inspect 20261125T015002Z-8747a8
ramulator ramviz opens an existing validated upstream RAM2BIN recording.
"""
# Usage lines added since, each with the recorded line it follows.
ADDED = {"       dramdpnd ramulator ramviz\n": "       dramdpnd open capsule NAME[/CAPSULE_ID] [--view VIEW] [--pair RUN_A:RUN_B] [--measure OUTPUT_KEY] [--print]\n"}


def expected():
    lines = []
    for line in HELP.splitlines(keepends=True):
        lines += [line, *([ADDED[line]] if line in ADDED else [])]
    return "".join(lines)


def load_cli():
    loader = importlib.machinery.SourceFileLoader("dramdpnd_cli", str(ROOT / "bin/dramdpnd"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("dramdpnd_cli", loader))
    writes, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = writes
    return module


class RecordedBehaviour(unittest.TestCase):
    def test_text_invocations_keep_their_bytes_and_exit_codes(self):
        for arguments, code in (([], 0), (["help"], 0), (["--help"], 0), (["not-a-command"], 2)):
            with self.subTest(arguments=arguments):
                result = subprocess.run([str(ROOT / "bin/dramdpnd"), *arguments], cwd=ROOT, capture_output=True, check=False)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (code, expected().encode(), b""))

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
