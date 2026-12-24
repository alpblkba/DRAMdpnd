"""The noun-verb commands (docs/contracts/cli.md): routing, streams, exit codes, reports, help and the generated references. No test starts a container."""

import contextlib
import copy
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
import atlas  # noqa: E402
import capsule  # noqa: E402
import cli  # noqa: E402
import cli_model  # noqa: E402
import cli_reference  # noqa: E402
import evidence  # noqa: E402
import experiments  # noqa: E402
import reports  # noqa: E402
import terminal  # noqa: E402
import test_cli_transcripts as transcripts  # noqa: E402
import test_synthetic_runs as synthetic  # noqa: E402
import view_model  # noqa: E402
from test_cli_compat import load_cli  # noqa: E402
from test_synthetic_runs import RUN_E, RUN_E4  # noqa: E402
from test_tiers import needs  # noqa: E402

REAL = "e1-refs-sweep"
HOSTILE = "a\x1b[31m\r\x08\x9b\u202eb\x1b]8;;http://x\x1b\\link\nforged: line"
SHOWN = "a\\x1b[31m\\r\\x08\\x9b\\u202eb\\x1b]8;;http://x\\x1b\\link\\nforged: line"


def numbers(text):
    """Every number that stands on its own in a text, as it is written."""
    return set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])", text))


def fixture_document():
    return json.loads((ROOT / "tests/fixtures/view-model/synthetic.json").read_text())


class Routing(unittest.TestCase):
    """The tables of the contract, with every handler replaced, so that nothing runs."""

    def route(self, *argv):
        host, called = load_cli(), []
        note = lambda name, value=0: lambda *arguments: called.append(name) or value
        names = ("status", "doctor", "runs", "inspect_run", "verify_run", "compare_runs", "abo_runs", "align_runs", "capsule_command", "open_command", "atlas_command", "rules_check", "ramviz", "execute", "simulate")
        with contextlib.ExitStack() as stack:
            for name in names:
                stack.enter_context(mock.patch.object(host, name, note(name)))
            stack.enter_context(mock.patch.object(host, "run_path", lambda run: called.append(f"run {run}") or Path(run)))
            stack.enter_context(mock.patch.object(host, "analyze", note("analyze", {})))
            stack.enter_context(mock.patch.object(host, "analysis_text", note("text", "")))
            stack.enter_context(mock.patch.object(cli, "main", note("new tree", 9)))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            code = host.main(list(argv))
        return (code, *called)

    def test_every_ambiguous_argument_list_reaches_the_command_of_the_table(self):
        for argv, expected in (
                ("analyze prac", (0, "run prac", "analyze")), ("analyze prac --summary", (0, "run prac", "analyze", "text")), ("analyze align", (0, "run align", "analyze")),
                ("analyze prac RUN", (9, "new tree")), ("analyze RUN --json", (9, "new tree")), ("analyze RUN", (0, "run RUN", "analyze")),
                ("runs", (0, "runs")), ("runs list", (9, "new tree")), ("runs verify RUN", (9, "new tree")), ("verify RUN", (0, "run RUN", "verify_run")), ("inspect RUN", (0, "run RUN", "inspect_run")),
                ("", (9, "new tree")), ("help", (9, "new tree")), ("--help", (9, "new tree")), ("help runs", (9, "new tree")), ("--version", (9, "new tree")),
                ("capsule show NAME", (9, "new tree")), ("capsule list", (9, "new tree")), ("capsule check NAME", (0, "capsule_command")), ("capsule build", (0, "capsule_command")), ("capsule", (0, "capsule_command")), ("capsule nothing", (0, "capsule_command")),
                ("atlas check R --capsule N", (0, "atlas_command")), ("atlas register R", (0, "atlas_command")), ("atlas evaluate R --capsule N", (9, "new tree")),
                ("rules check", (0, "rules_check")), ("rules check --pending", (0, "rules_check")), ("rules list", (9, "new tree")), ("rules show X", (9, "new tree")),
                ("wmb", (0, "execute")), ("wmb --relative", (0, "execute")), ("wmb --experiment e1/A_abo", (0, "execute")), ("wmb ramviz", (2,)), ("wmb perfetto", (2,)), ("wmb --help", (9, "new tree")), ("run wmb", (9, "new tree")), ("run wmb --experiment e1/A_abo", (9, "new tree")),
                ("ramulator ramviz", (0, "ramviz")), ("status", (0, "status")), ("env status", (9, "new tree")), ("doctor", (0, "doctor")), ("env doctor", (9, "new tree")),
                ("compare A B", (0, "compare_runs")), ("abo RUN", (0, "abo_runs")), ("align A B", (0, "align_runs")), ("open capsule N", (0, "open_command")),
                ("nothing list", (9, "new tree")), ("nothing", (9, "new tree"))):
            with self.subTest(argv=argv):
                self.assertEqual(self.route(*argv.split()), expected)

    def test_an_unknown_first_word_is_an_unknown_command_even_before_a_known_verb(self):
        code, out, err = cli.answer(["nothing", "list"], None)
        self.assertEqual((code, out, err), (2, cli_model.overview(), "unknown command 'nothing'\n"))
        self.assertEqual(cli.answer(["glosary"], None)[2], "unknown command 'glosary'\nThe closest command is glossary.\n")

    def test_a_mistyped_verb_is_suggested_and_nothing_runs(self):
        with mock.patch.object(cli, "handler", side_effect=AssertionError("ran")):
            for argv, near in ((["runs", "shwo", RUN_E], "show"), (["experiment", "chek", "e1"], "check"), (["env", "docter"], "doctor")):
                code, out, err = cli.answer(argv, None)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(f"the closest to {argv[1]} is {near}", err)
                self.assertTrue(err.startswith("usage: "))


class Model(unittest.TestCase):
    def test_every_new_command_has_a_handler_and_is_documented(self):
        contract = (ROOT / "docs/contracts/cli.md").read_text()
        for command in cli_model.COMMANDS:
            with self.subTest(command=command.path):
                self.assertTrue(command.examples and all(example.split("(")[-1].startswith("dramdpnd ") for example in command.examples))
                self.assertLessEqual(set(command.codes), set(cli_model.EXITS))
                if not command.kept and command.path != "help":
                    self.assertTrue(callable(cli.handler(command)))
                if command.schema:
                    self.assertIn(f"`{command.schema}`", contract)
        self.assertEqual({command.path for command in cli_model.COMMANDS if "csv" in command.output}, set(cli_model.ROWS))
        self.assertLessEqual({command.path.split()[0] for command in cli_model.COMMANDS if not (command.kept and command.other)} - {"ramulator"}, set(cli_model.GROUPS))

    def test_every_command_named_in_a_hint_or_an_error_exists(self):
        for command in cli_model.COMMANDS:
            for form in (*command.following, command.recover[0], *([command.other] if command.other else [])):
                with self.subTest(command=command.path, form=form):
                    self.assertIsNotNone(cli.find(form.split())[0])

    def test_help_starts_with_an_example_and_names_every_option(self):
        for command in cli_model.COMMANDS:
            if command.kept:
                continue
            with self.subTest(command=command.path):
                code, out, err = cli.answer([*command.path.split(), "--help"], None) if command.path != "help" else (0, cli_model.describe(command), "")
                self.assertEqual((code, err), (0, ""))
                self.assertTrue(out.startswith("Example"))
                for flags, _ in command.switches:
                    self.assertIn(flags[0], out)
        self.assertEqual(cli.answer(["help", "capsule", "show"], None), cli.answer(["capsule", "show", "--help"], None))
        self.assertIn("dramdpnd runs show", cli.answer(["help", "runs"], None)[1])
        self.assertIn("ordinary workload starts at once", cli.answer(["help", "wmb"], None)[1])
        self.assertEqual(cli.answer(["help", "nothing"], None)[0], 2)

    def test_the_generated_references_match_the_model(self):
        self.assertEqual(cli_reference.stale(), [])
        with mock.patch.object(cli_model, "GROUPS", cli_model.GROUPS), mock.patch.object(cli_reference, "NOTE", "changed"):
            self.assertEqual(cli_reference.stale(), ["docs/cli.md", "docs/dramdpnd.1"])

    def test_the_completions_parse_and_the_bash_one_completes(self):
        for shell in ("bash", "zsh"):
            if shutil.which(shell):
                result = subprocess.run([shell, "-n"], input=cli_reference.completion(shell), capture_output=True, text=True, check=False)
                self.assertEqual((result.returncode, result.stderr), (0, ""), shell)
        for typed, expected in (("ru", ["runs", "rules", "run"]), ("runs ", ["list", "show", "verify", "analyze"]), ("capsule s", ["show"]), ("run ", ["ramulator", "chronus", "qprac", "wmb"]), ("run wmb --e", ["--experiment"]), ("runs list --format ", ["jsonl", "csv"]), ("env d", ["doctor"]), ("completion z", ["zsh"]), ("experiment show e1 --j", ["--json"])):
            words = ["dramdpnd", *typed.split(" ")]
            script = cli_reference.completion("bash") + f"COMP_WORDS=({' '.join(repr(word) for word in words)}); COMP_CWORD={len(words) - 1}; _dramdpnd; printf '%s\\n' \"${{COMPREPLY[@]}}\""
            result = subprocess.run(["bash", "--norc", "-c", script], capture_output=True, text=True, check=False)
            found = [word for word in result.stdout.split() if not (typed.endswith(" ") and word.startswith("--"))]
            self.assertEqual((found, result.stderr), (expected, ""), typed)


class Terminal(unittest.TestCase):
    def test_control_characters_become_visible_and_json_keeps_them(self):
        self.assertEqual(terminal.clean(HOSTILE), SHOWN)
        for character in [*map(chr, range(0x20)), "\x7f", *map(chr, range(0x80, 0xa0)), *"\u061c\u200e\u200f\u2028\u2029\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"]:
            self.assertTrue(terminal.clean(character).isprintable(), hex(ord(character)))
        self.assertEqual(terminal.clean("ölçüm 測定"), "ölçüm 測定")
        self.assertEqual(json.loads(terminal.envelope("s", {"a": HOSTILE})), {"schema": "s", "data": {"a": HOSTILE}})
        self.assertEqual(terminal.printable("a\nb\x1b"), "a\nb\\x1b")
        self.assertEqual(json.loads(terminal.rows_as("jsonl", [{"a": HOSTILE}], ("a",)))["a"], HOSTILE)
        self.assertEqual(list(csv.reader(io.StringIO(terminal.rows_as("csv", [{"a": HOSTILE, "b": ["x", "y"], "c": None}], ("a", "b", "c"))))), [["a", "b", "c"], [SHOWN, "x y", ""]])

    def test_a_table_never_cuts_a_value(self):
        with mock.patch.object(sys, "stdout", io.StringIO()) as out:
            self.assertEqual(terminal.table(["a", "bb"], [["x" * 200, 1]]), "a" + " " * 201 + "bb\n" + "x" * 200 + "  1\n")
            out.isatty = lambda: True
            self.assertEqual(terminal.table(["a", "bb"], [["x" * 200, 1]]), "a: " + "x" * 200 + "\nbb: 1\n\n")


class Commands(unittest.TestCase):
    """Every new command in a workspace with invented runs and stand-ins for the programs it starts."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = transcripts.make_template(cls.folder.name)

    def tearDown(self):
        self.assertFalse((self.root / "stand-ins/docker-was-run").exists(), "a command started a container")

    def run_cli(self, *argv, **environment):
        result = synthetic.cli(self.root, *argv, **environment)
        self.assertNotIn("\x1b", result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def data(self, *argv, code=0):
        result = self.run_cli(*argv, "--json")
        self.assertEqual(result.returncode, code, result.stderr)
        found = json.loads(result.stdout)
        self.assertEqual(set(found), {"schema", "data"})
        self.assertEqual(found["schema"], cli.find(list(argv))[0].schema)
        return found["data"]

    def copy(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve() / "workspace"
        transcripts.copy_tree(self.root, root)
        return root

    def fields(self, schema):
        """The field names that the contract's table gives a schema."""
        row = next(line for line in (ROOT / "docs/contracts/cli.md").read_text().splitlines() if line.startswith(f"| `{schema}`"))
        return set(re.findall(r"`([a-z_]+)`", row))

    def test_the_forms_that_share_an_analysis_give_the_same_result(self):
        for new, old in ((("runs", "analyze", RUN_E), ("analyze", RUN_E)), (("analyze", "prac", RUN_E), ("abo", RUN_E, "--json")), (("analyze", "align", RUN_E, RUN_E4), ("align", RUN_E, RUN_E4, "--json"))):
            with self.subTest(new=new):
                found, before = self.data(*new), json.loads(self.run_cli(*old).stdout)
                for item in (found, before):
                    item.pop("cache", None)  # whether a trace was read from the cache depends on the earlier command
                self.assertEqual(found, before)
        self.assertEqual(self.run_cli("runs", "analyze", RUN_E).stdout, self.run_cli("analyze", RUN_E, "--summary").stdout)

    def test_the_lists_keep_the_rows_of_the_first_forms(self):
        rows = self.data("runs", "list")["runs"]
        self.assertEqual([[row["artifact"], row["run_id"], row["execution_status"], row["evidence_status"]] for row in rows], [line.split()[:4] for line in self.run_cli("runs").stdout.splitlines()[1:]])
        for name in ("runs list", "capsule list", "rules list", "experiment list"):
            with self.subTest(name=name):
                data = self.data(*name.split())
                rows = next(value for value in data.values() if isinstance(value, list))
                self.assertTrue(rows)
                self.assertEqual([json.loads(line) for line in self.run_cli(*name.split(), "--format", "jsonl").stdout.splitlines()], rows)
                table = list(csv.DictReader(io.StringIO(self.run_cli(*name.split(), "--format", "csv").stdout)))
                self.assertEqual([list(row) for row in table], [list(cli_model.ROWS[name])] * len(rows))
                self.assertEqual([list(row) for row in rows], [list(cli_model.ROWS[name])] * len(rows))
                both = self.run_cli(*name.split(), "--json", "--format", "csv")
                self.assertEqual((both.returncode, both.stdout), (2, ""))

    def test_the_documented_fields_are_the_fields(self):
        for argv in (("runs", "list"), ("runs", "show", RUN_E), ("runs", "verify", RUN_E), ("capsule", "list"), ("rules", "list"), ("glossary",), ("experiment", "list"), ("experiment", "show", "e1"), ("experiment", "check", "e1"), ("env", "status"), ("env", "doctor")):
            with self.subTest(argv=argv):
                data = self.data(*argv)
                documented = self.fields(cli.find(list(argv))[0].schema)
                self.assertLessEqual(set(data), documented)
                for value in data.values():
                    if isinstance(value, list) and value and isinstance(value[0], dict) and argv != ("rules", "list"):
                        self.assertLessEqual(set(value[0]), documented)

    def test_a_check_reports_and_exits_1_when_it_fails(self):
        root = self.copy()
        (root / f"runs/wmb/{RUN_E}/stdout.txt").write_text("changed\n")
        for argv, field in ((("runs", "verify", RUN_E), "evidence_status"), (("capsule", "list", "--check"), "capsules")):
            result = synthetic.cli(root, *argv, "--json")
            self.assertEqual(result.returncode, 1, argv)
            self.assertIn("INVALID", json.dumps(json.loads(result.stdout)["data"][field]))
            text = synthetic.cli(root, *argv)
            self.assertEqual(text.returncode, 1)
            self.assertIn("INVALID", text.stdout)
        unchecked = synthetic.cli(root, "capsule", "list")
        self.assertEqual(unchecked.returncode, 0)
        self.assertIn("None of these capsules was checked", unchecked.stdout)
        shown = synthetic.cli(root, "capsule", "show", "synthetic/" + json.loads(synthetic.cli(root, "capsule", "list", "--json").stdout)["data"]["capsules"][0]["capsule_id"], "--json")
        self.assertEqual((shown.returncode, shown.stdout), (1, ""))
        self.assertIn("failed: dramdpnd capsule show", shown.stderr)

    def test_an_error_has_three_parts_and_leaves_stdout_empty(self):
        for argv, start in ((("runs", "show"), "usage:"), (("analyze", "prac", RUN_E, "--storm-gap", "0"), "usage:"), (("analyze", "prac", RUN_E, "--window", "x"), "usage:"), (("runs", "show", "nothing"), "refused:"), (("runs", "list", "--nope"), "usage:"), (("rules", "show", "prac.alert.treshold"), "refused:"), (("glossary", "nothing"), "refused:"), (("experiment", "show", "nothing"), "refused:"),
                            (("experiment", "check", "../e1"), "refused:"), (("capsule", "show", "nothing"), "refused:"), (("capsule", "show", "../x"), "refused:"), (("analyze", "prac", "nothing"), "refused:"), (("run", "wmb"), "usage:"), (("run", "nothing", "--experiment", "e1/A_abo"), "usage:"),
                            (("run", "wmb", "--experiment", "e1/nothing"), "refused:"), (("run", "qprac", "--experiment", "e1/A_abo"), "refused:"), (("run", "wmb", "--experiment", "e1/A_abo", "--registration", "nothing.json"), "refused:"), (("completion", "fish"), "usage:"), (("atlas", "evaluate", "nothing.toml", "--capsule", "synthetic"), "refused:"),
                            (("runs", "show", HOSTILE), "refused:")):
            with self.subTest(argv=argv):
                result = self.run_cli(*argv, *(["--quiet"] if start == "refused:" else []))
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                lines = result.stderr.splitlines()
                self.assertEqual([line.split(":")[0] for line in lines], [start[:-1], "  Reason", "  Next"], result.stderr)
        self.assertIn("the closest is prac.alert.threshold", self.run_cli("rules", "show", "prac.alert.treshold").stderr)

    def test_run_is_refused_before_a_container_and_passes_the_exit_code_through(self):
        host = load_cli()
        options = cli_model.parse(cli_model.BY_PATH["run"], ["wmb", "--experiment", "e1/A_abo", "--relative"])
        with mock.patch.object(host, "load_experiment"), mock.patch.object(host, "simulate", return_value=17) as simulate, mock.patch.object(host, "call", side_effect=AssertionError("Docker was reached")):
            self.assertEqual(cli.run(options, host), (17, None, None))
        simulate.assert_called_once_with("wmb", True, "e1/A_abo", None)
        with mock.patch.object(host, "load_experiment", side_effect=KeyError("workload_dir")):
            code, out, err = cli.answer(["run", "wmb", "--experiment", "e1/A_abo"], host)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("has no workload_dir", err)

    def test_a_closed_pipe_keeps_the_code_and_prints_no_traceback(self):
        root = self.copy()
        (root / f"runs/wmb/{RUN_E}/stdout.txt").write_text("changed\n")
        for argv, code in ((("glossary",), 0), (("runs", "verify", RUN_E, "--quiet"), 1)):
            reader, writer = os.pipe()
            os.close(reader)
            process = subprocess.run([sys.executable, str(root / "bin/dramdpnd"), *argv], cwd=root, env=synthetic.environment(root), stdout=writer, stderr=subprocess.PIPE, text=True, check=False)
            os.close(writer)
            self.assertEqual((process.returncode, process.stderr), (code, ""), argv)
        reader, writer = os.pipe()
        os.close(reader)
        both = subprocess.run([sys.executable, str(root / "bin/dramdpnd"), "runs", "verify", RUN_E], cwd=root, env=synthetic.environment(root), stdout=writer, stderr=writer, check=False)
        os.close(writer)
        self.assertEqual(both.returncode, 1)

    def test_an_unexpected_error_is_one_line_with_a_stored_traceback(self):
        root = self.copy()
        (root / "content/glossary.toml").write_text("[term.x]\ntechnical = 'x'\n")
        result = synthetic.cli(root, "glossary")
        self.assertEqual((result.returncode, result.stdout, result.stderr.count("\n")), (70, "", 1))
        self.assertTrue(result.stderr.startswith("internal error: KeyError"))
        self.assertIn("Traceback", (root / result.stderr.split(" is in ")[1].strip()).read_text())
        debug = synthetic.cli(root, "glossary", DRAMDPND_DEBUG="1")
        self.assertEqual((debug.returncode, debug.stdout), (70, ""))
        self.assertIn("Traceback", debug.stderr)

    def test_an_interrupt_ends_with_130(self):
        with mock.patch.object(cli, "handler", return_value=mock.Mock(side_effect=KeyboardInterrupt)), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["glossary"], None), 130)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", "interrupted\n"))

    def test_output_does_not_depend_on_the_locale_or_the_time_zone(self):
        for argv in (("glossary",), ("runs", "list"), ("runs", "show", RUN_E), ("rules", "list")):
            base = self.run_cli(*argv, "--quiet")
            for changes in ({"LC_ALL": "C"}, {"LC_ALL": "tr_TR.UTF-8", "LANG": "tr_TR.UTF-8"}, {"LC_ALL": "en_US.ISO8859-1", "PYTHONUTF8": "0"}, {"TZ": "Pacific/Kiritimati"}):
                with self.subTest(argv=argv, changes=changes):
                    self.assertEqual(self.run_cli(*argv, "--quiet", **changes).stdout, base.stdout)

    def play(self, *argv, terminals=("stdout", "stderr"), **environment):
        code, out, err = transcripts.start([sys.executable, str(self.root / "bin/dramdpnd"), *argv], self.root, synthetic.environment(self.root, {"COLUMNS": "300"} | environment), terminals)
        self.assertEqual(code, 0, err)
        self.assertNotIn(b"\x1b", out + err)
        return out.decode(), err.decode()

    def test_progress_and_hints(self):
        plain = self.run_cli("runs", "show", RUN_E)
        self.assertRegex(plain.stderr, r"\AVerifying the run\nVerifying the run: done after \d+\.\d s\n\Z")
        out, err = self.play("runs", "show", RUN_E)
        self.assertEqual(out, plain.stdout)
        self.assertRegex(err, rf"\AVerifying the run\rVerifying the run, done after \d+\.\d s\nNext: dramdpnd runs analyze {RUN_E}\n\Z")
        self.assertEqual(self.run_cli("runs", "show", RUN_E, CI="1", NO_COLOR="1", TERM="dumb").stdout, plain.stdout)
        for changes in ({"CI": "1"}, {"TERM": "dumb"}, {"CI": "1", "NO_COLOR": "1", "TERM": "dumb"}):
            self.assertRegex(self.play("runs", "show", RUN_E, **changes)[1], r"\AVerifying the run\nVerifying the run: done after \d+\.\d s\n\Z")
        self.assertNotIn("\r", self.play("runs", "show", RUN_E, NO_COLOR="1")[1])
        self.assertEqual(self.play("runs", "show", RUN_E, "--quiet")[1], "")
        self.assertNotIn("Next:", self.play("runs", "show", RUN_E, "--json")[1])
        self.assertNotIn("Next:", self.play("runs", "show", RUN_E, terminals=("stderr",))[1])

    def test_a_narrow_terminal_never_cuts_an_identifier(self):
        for argv in (("runs", "list"), ("capsule", "list"), ("capsule", "show", "synthetic"), ("rules", "list"), ("experiment", "show", "e1")):
            plain = self.run_cli(*argv).stdout
            known = set(re.findall(r"\d{8}T\d{6}Z-[0-9a-f]+|[a-z0-9]+(?:\.[a-z_0-9]+)+|[0-9a-f]{64}", plain))
            self.assertTrue(known)
            for columns in ("40", "200"):
                with self.subTest(argv=argv, columns=columns):
                    out = self.play(*argv, COLUMNS=columns)[0]
                    self.assertEqual({item for item in known if item not in out}, set())

    def test_a_reference_that_leads_elsewhere_is_refused(self):
        root = self.copy()
        shutil.move(root / f"runs/wmb/{RUN_E}", root / "outside")
        (root / f"runs/wmb/{RUN_E}").symlink_to(root / "outside")
        for argv in (("runs", "show", RUN_E), ("runs", "verify", f"../wmb/{RUN_E4}"), ("runs", "analyze", str(root / f"runs/wmb/{RUN_E4}")), ("capsule", "show", "../capsules/synthetic"), ("capsule", "show", str(root)), ("capsule", "show", "synthetic/.."), ("atlas", "evaluate", "x.toml", "--capsule", "../synthetic"), ("experiment", "show", "..")):
            with self.subTest(argv=argv):
                result = synthetic.cli(root, *argv, "--quiet")
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertTrue(result.stderr.startswith("refused: "))

    def test_a_compatibility_form_gets_no_progress_and_no_hint_on_a_terminal(self):
        for argv in (("runs",), ("inspect", RUN_E), ("abo", RUN_E)):
            self.assertEqual(self.play(*argv)[1], "", argv)

    def test_progress_starts_within_a_tenth_of_a_second_of_the_command_model(self):
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            start = time.monotonic()
            with terminal.Progress("Working"):
                self.assertEqual(out.getvalue(), "Working\n")
                self.assertLess(time.monotonic() - start, 0.1)

    def test_the_orientation_lists_directories_and_verifies_nothing(self):
        root = self.copy()
        for path in root.glob("runs/*/*/metadata.json"):
            path.write_text("not JSON")
        start = time.monotonic()
        result = synthetic.cli(root)
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn(f"runs {sum(path.is_dir() for artifact in evidence.ARTIFACTS for path in root.glob(f'runs/{artifact}/*'))}, capsules 1, experiments 1", result.stdout)
        with mock.patch.object(evidence, "verify", side_effect=AssertionError), mock.patch.object(capsule, "check", side_effect=AssertionError):
            cli.orientation()

    def test_the_version_names_the_revision_and_the_state_of_the_files(self):
        self.assertRegex(self.run_cli("--version").stdout, r"\Adramdpnd [0-9a-f]+; the working tree (is the same|differs from it)\n\Z|\Adramdpnd revision unknown: ")
        answer = lambda code, text: mock.Mock(returncode=code, stdout=text)
        for state, words in (("", "is the same"), (" M a\n", "differs from it")):
            with mock.patch("workspace.call", side_effect=[answer(0, "abc\n"), answer(0, state)]) as call, mock.patch("shutil.which", return_value="git"):
                self.assertEqual(cli.version(), f"dramdpnd abc; the working tree {words}\n")
            self.assertTrue(all("--no-optional-locks" in item.args for item in call.call_args_list))
        with mock.patch("workspace.call", return_value=answer(128, "")), mock.patch("shutil.which", return_value="git"):
            self.assertIn("not a git checkout", cli.version())

    # Reports

    def test_runs_show(self):
        metadata = json.loads((self.root / f"runs/wmb/{RUN_E}/metadata.json").read_text())
        data, text = self.data("runs", "show", RUN_E), self.run_cli("runs", "show", RUN_E).stdout
        self.assertEqual((data["run_id"], data["source_revision"], data["exit_code"], data["experiment"]["configuration"], data["stderr"]), (RUN_E, metadata["source_revision"], 0, "E_abo_debug", None))
        self.assertLessEqual(numbers(text), numbers(json.dumps(metadata)))
        self.assertIn("VALID (Run record intact)", text)

    def test_runs_show_ends_with_stderr_after_a_failed_run_and_shows_control_characters(self):
        root = self.copy()
        run = root / f"runs/wmb/{RUN_E}"
        metadata = json.loads((run / "metadata.json").read_text())
        metadata.update(execution_status="FAILED", exit_status=3, source_repository=HOSTILE)
        (run / "metadata.json").write_text(json.dumps(metadata))
        (run / "stderr.txt").write_text("".join(f"line {number}\n" for number in range(20)) + "last \x1b[2J\n")
        result = synthetic.cli(root, "runs", "show", RUN_E)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(result.stdout.split("Last lines of stderr.txt\n")[1].startswith("  line 11\n") and "  last \\x1b[2J\n" in result.stdout)
        self.assertIn(SHOWN, result.stdout)
        data = json.loads(synthetic.cli(root, "runs", "show", RUN_E, "--json").stdout)["data"]
        self.assertEqual((data["source_repository"], data["exit_code"], data["stderr"][-1]), (HOSTILE, 3, "last \x1b[2J"))

    def test_the_rule_register_is_printed_as_stored(self):
        register = tomllib.loads((ROOT / "rules/prac.toml").read_text())
        data, text = self.data("rules", "list"), self.run_cli("rules", "list").stdout
        self.assertEqual(data["verification"], {name: sum(rule["verification"] == name for rule in register["rule"]) for name in data["verification"]})
        self.assertEqual(sum(data["verification"].values()), len(register["rule"]))
        for rule in register["rule"]:
            self.assertIn(f"  {rule['id']} ", text)
        self.assertLessEqual(numbers(text), numbers(json.dumps(register)) | {str(count) for count in data["verification"].values()})
        rule = next(rule for rule in register["rule"] if rule["id"] == "prac.alert.threshold")
        shown = self.run_cli("rules", "show", rule["id"]).stdout
        self.assertIn(rule["decides"], shown)
        self.assertIn(rule["implementation"][0]["locator"], shown)
        self.assertIn("binding: 256 in e1", shown)
        self.assertLessEqual(numbers(shown), numbers(json.dumps(register)))
        self.assertEqual(self.data("rules", "show", rule["id"])["rule"], rule)

    def test_the_glossary_shows_its_review_state(self):
        terms = tomllib.loads((ROOT / "content/glossary.toml").read_text())["term"]
        everything = self.run_cli("glossary").stdout
        self.assertEqual(everything.count("  review: "), len(terms))
        self.assertLessEqual(numbers(everything), numbers(json.dumps(terms)))
        for key, term in terms.items():
            self.assertIn(term["definition"], everything)
        one = self.run_cli("glossary", "ALERT").stdout
        self.assertTrue(one.startswith("alert: ") and "  review: draft\n" in one and "prac.alert.threshold pending" in one)

    def test_experiment_show_lists_what_differs_and_names_a_binding_for_information(self):
        data, text = self.data("experiment", "show", "e1"), self.run_cli("experiment", "show", "e1").stdout
        from compare import flatten_yaml
        flat = {name: flatten_yaml((ROOT / f"experiments/e1/{name}.yaml").read_text()) for name in data["configurations"]}
        for row in data["differences"]:
            self.assertEqual(row["values"], {name: values.get(row["key"]) for name, values in flat.items()})
        shown = {row["key"] for row in data["differences"]}
        self.assertEqual(shown, {key for values in flat.values() for key in values if len({other.get(key) for other in flat.values()}) > 1})
        refs = next(row for row in data["differences"] if row["key"].endswith("/abo_recovery_refs"))
        self.assertEqual({(item["configuration"], item["parameter"], item["value"]) for item in refs["bindings"] if item["configuration"].startswith("E")}, {("E_abo_debug", "R", 1), ("E2_abo_debug", "R", 2), ("E4_abo_debug", "R", 4)})
        self.assertIn("named by the register's binding of R: rule prac.abo.rfm_per_abo, verification pending; locator experiments/e1/*.yaml, abo_recovery_refs", text)
        self.assertIn("no register binding names this key", text)
        self.assertIn("The definition does not say which difference is the intended one.", text)
        self.assertLessEqual(numbers(text), numbers(json.dumps([flat, json.loads((ROOT / "experiments/e1/experiment.json").read_text()), tomllib.loads((ROOT / "rules/prac.toml").read_text())])))

    def test_two_bindings_of_one_key_are_said(self):
        row = {"key": "a/b", "values": {"x": "1", "y": "2"}, "bindings": [{"configuration": "x", "parameter": name, "rule": "r", "verification": "pending", "locator": "l"} for name in ("P", "Q")]}
        text = reports.experiment_report({"experiment": "e", "artifact": "wmb", "description": None, "workloads": [], "workload_dir": "d", "generator": "g", "timeout_seconds": 1, "configurations": ["x", "y"], "differences": [row]})
        self.assertIn("more than one binding names this key for x", text)

    def test_experiment_check_separates_an_invalid_definition_from_missing_workloads(self):
        root = self.copy()
        path = root / "experiments/e1/experiment.json"
        definition = json.loads(path.read_text())
        def check(change):
            path.write_text(json.dumps(definition | change))
            before = {item: item.stat().st_mtime_ns for item in root.rglob("*") if item.is_file() and "event-cache" not in item.parts}
            result = synthetic.cli(root, "experiment", "check", "e1", "--json")
            self.assertEqual({item: item.stat().st_mtime_ns for item in root.rglob("*") if item.is_file() and "event-cache" not in item.parts}, before)
            return result.returncode, json.loads(result.stdout)["data"]
        shutil.rmtree(root / "experiments/e1/traces", ignore_errors=True)
        code, data = check({})
        self.assertEqual((code, data["valid"], data["problems"], data["missing_workloads"], data["generator"]), (0, True, [], definition["workloads"], definition["generator"]))
        text = synthetic.cli(root, "experiment", "check", "e1")
        self.assertIn(f"{definition['generator']} makes them.", text.stdout)
        code, data = check({"artifact": "nothing", "configurations": ["A_abo", "absent", "../e1/A_abo"], "timeout_seconds": 0, "generator": "experiments/e1/absent.py", "workloads": [], "workload_dir": 3})
        self.assertEqual((code, data["valid"], len(data["problems"])), (1, False, 7), data["problems"])
        self.assertEqual(synthetic.cli(root, "experiment", "show", "e1").returncode, 2)
        listed = json.loads(synthetic.cli(root, "experiment", "list", "--json").stdout)["data"]
        self.assertEqual((listed["experiments"], list(listed["excluded"])), ([], ["e1"]))
        path.write_text("{")
        result = synthetic.cli(root, "experiment", "check", "e1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not valid", result.stdout)

    def test_a_configuration_that_show_cannot_read_and_a_repeated_name_are_invalid(self):
        root = self.copy()
        folder = root / "experiments/e1"
        definition, configuration = (folder / "experiment.json").read_text(), (folder / "A_abo.yaml").read_text()
        repeated = json.loads(definition)["configurations"] + ["A_abo"]
        for change, yaml, problem in (({}, configuration + "Frontend:\n  invented: 1\n", "experiments/e1/A_abo.yaml: configuration line"), ({}, "\tinvented: 1\n", "tab in indentation"), ({}, b"\xff", "experiments/e1/A_abo.yaml"),
                                      ({"artifact": []}, configuration, "artifact [] is not one of"), ({"artifact": {}}, configuration, "artifact {} is not one of"), ({"configurations": repeated}, configuration, "configuration A_abo is listed 2 times"),
                                      ({"generator": "a\0b"}, configuration, "generator 'a\\x00b' is not a file"), ({"workload_dir": "a\0b"}, configuration, "workload_dir is not a path"), ({"workloads": ["a\0b"]}, configuration, "workloads is not a list of file names")):
            with self.subTest(problem=problem):
                (folder / "experiment.json").write_text(json.dumps(json.loads(definition) | change))
                (folder / "A_abo.yaml").write_bytes(yaml if isinstance(yaml, bytes) else yaml.encode())
                result = synthetic.cli(root, "experiment", "check", "e1", "--json")
                self.assertEqual(result.returncode, 1, result.stderr)
                data = json.loads(result.stdout)["data"]
                self.assertEqual((data["valid"], len(data["problems"])), (False, 1), data["problems"])
                self.assertIn(problem, data["problems"][0])
                shown = synthetic.cli(root, "experiment", "show", "e1")
                self.assertEqual((shown.returncode, shown.stdout), (2, ""))
                self.assertIn(data["problems"][0], shown.stderr)
                self.assertEqual(json.loads(synthetic.cli(root, "experiment", "list", "--json").stdout)["data"]["excluded"], {"e1": data["problems"][0]})
        (folder / "experiment.json").write_text(definition)
        (folder / "A_abo.yaml").write_text(configuration)
        self.assertEqual(synthetic.cli(root, "experiment", "check", "e1").returncode, 0)

    def test_an_experiment_that_leads_outside_is_refused(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name)
        shutil.copytree(ROOT / "experiments/e1", target / "e1", ignore=shutil.ignore_patterns("traces"))
        def linked(prepare):
            root = self.copy()
            prepare(root / "experiments")
            return [synthetic.cli(root, "experiment", verb, name) for verb in ("check", "show") for name in ("e1",)]
        def whole(folder):
            shutil.rmtree(folder / "e1")
            (folder / "e1").symlink_to(target / "e1")
        def one(name):
            def prepare(folder):
                (folder / "e1" / name).unlink()
                (folder / "e1" / name).symlink_to(target / "e1" / name)
            return prepare
        def traces(folder):
            shutil.rmtree(folder / "e1/traces", ignore_errors=True)
            (folder / "e1/traces").symlink_to(target)
        for prepare in (whole, one("experiment.json"), one("A_abo.yaml"), traces):
            for result in linked(prepare):
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertIn("leads out of experiments/", result.stderr)

    def test_atlas_evaluate_prints_integrity_first_and_stores_the_evaluation(self):
        root = self.copy()
        transcripts.atlas_record()(root)
        result = synthetic.cli(root, "atlas", "evaluate", "atlas/example.toml", "--capsule", "synthetic")
        self.assertEqual(result.returncode, 0, result.stderr)
        labels = [line.split()[0] for line in result.stdout.splitlines() if not line.startswith(" ")]
        self.assertEqual(labels, ["Evidence", "Record", "Result", "Stored"])
        stored = json.loads((root / result.stdout.splitlines()[-1].split()[-1]).read_text())
        self.assertLessEqual(numbers(result.stdout), numbers(json.dumps(stored) + json.dumps(stored["capsule"]) + result.stdout.splitlines()[-1]))
        transcripts.atlas_record("never")(root)
        data = json.loads(synthetic.cli(root, "atlas", "evaluate", "atlas/example.toml", "--capsule", "synthetic", "--json").stdout)["data"]
        self.assertEqual((data["evaluations"][0]["verdict"], set(data)), ("violated_in_run", {"capsule", "evaluations", "summary"}))
        (root / f"runs/wmb/{RUN_E}/stdout.txt").write_text("changed\n")
        broken = synthetic.cli(root, "atlas", "evaluate", "atlas/example.toml", "--capsule", "synthetic")
        self.assertEqual(broken.returncode, 1)
        self.assertIn("not_supported: capsule_invalid", broken.stdout)

    def test_capsule_show_prints_the_checked_document(self):
        result, document = self.run_cli("capsule", "show", "synthetic"), self.data("capsule", "show", "synthetic")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(view_model.problems(document, "terminal_report"), [])
        self.assertTrue(view_model.problems(document))
        self.assertEqual([item["section"] for item in document["omitted"]], ["episodes"])
        self.assertLessEqual(numbers(result.stdout), numbers(json.dumps(document)))
        source = document["sources"]["capsule"]
        self.assertTrue(result.stdout.endswith(f"dramdpnd open capsule {source['name']}/{source['capsule_id']}\n"))
        for argv in (("--pair", "a:b"), ("--measure", "nothing"), ("--pair", f"{RUN_E}:{RUN_E4}", "--measure", "abo_delay")):
            refused = self.run_cli("capsule", "show", "synthetic", *argv)
            self.assertEqual((refused.returncode, refused.stdout), (2, ""), argv)


class CapsuleReport(unittest.TestCase):
    """The report of the committed invented document."""

    def test_every_number_is_in_the_document(self):
        document = fixture_document()
        known = numbers(json.dumps(document))
        for arguments in ({}, *({"pair": item["id"]} for item in document["comparisons"]), *({"measure": item["output_key"]} for item in document["measures"])):
            with self.subTest(arguments=arguments):
                text = reports.capsule_report(document, **arguments)
                self.assertTrue(numbers(text))
                self.assertLessEqual(numbers(text), known)
        changed = copy.deepcopy(document)
        changed["measures"][0]["per_run"][0]["quantities"][0]["display"]["primary"] = "987654321 cycles"
        self.assertIn("987654321", numbers(reports.capsule_report(changed)) - known)

    def test_the_parts_of_the_report(self):
        document = fixture_document()
        text = reports.capsule_report(document)
        positions = [text.index(f"\n{title}") for title in ("Evidence\n", "Runs\n", "Pair ", "Measure ", "Coverage\n", "Limitations\n")]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(text.count("draft wording"), 1)
        for item in document["statements"]:
            self.assertIn(item["text"], text)
        for run in document["runs"]:
            self.assertIn(run["run_id"], text)
        vocabulary = document["vocabulary"]["claim_level"]
        self.assertIn(f"exploratory ({vocabulary['exploratory']['plain']})", text)

    def test_one_pair_or_measure_is_selected_with_its_rows(self):
        document = fixture_document()
        pair, measure = document["comparisons"][0], document["measures"][1]
        text = reports.capsule_report(document, pair=pair["id"])
        self.assertEqual((text.count("\nPair "), text.count("\nMeasure ")), (1, 0))
        self.assertIn(f"--pair {pair['id']}\n", text)
        text = reports.capsule_report(document, measure=measure["output_key"])
        self.assertEqual((text.count("\nPair "), text.count("\nMeasure ")), (0, 1))
        self.assertIn(f"--measure {measure['output_key']}\n", text)

    def test_control_characters_in_a_document_are_visible(self):
        document = fixture_document()
        document["statements"][0]["text"] = HOSTILE
        document["runs"][0]["configuration"] = HOSTILE
        text = reports.capsule_report(document)
        self.assertIn(SHOWN, text)
        self.assertEqual(terminal.printable(text), text)


@needs("evidence", (ROOT / "runs/capsules" / REAL).is_dir(), "the recorded capsule and its runs are not on this machine")
class RealEvidence(unittest.TestCase):
    """The reports on the recorded capsule and runs. Nothing is written beside them."""

    @classmethod
    def setUpClass(cls):
        start = lambda *argv: subprocess.run([sys.executable, str(ROOT / "bin/dramdpnd"), *argv, "--quiet"], cwd=ROOT, capture_output=True, text=True, check=False)
        with ThreadPoolExecutor(2) as pool:
            cls.text, cls.json = pool.map(lambda argv: start(*argv), (("capsule", "show", REAL), ("capsule", "show", REAL, "--json")))

    def test_the_capsule_report_and_its_document(self):
        self.assertEqual((self.text.returncode, self.json.returncode, self.text.stderr, self.json.stderr), (0, 0, "", ""))
        document = json.loads(self.json.stdout)["data"]
        self.assertEqual(view_model.problems(document, "terminal_report"), [])
        self.assertLessEqual(numbers(self.text.stdout), numbers(json.dumps(document)))
        self.assertEqual(self.text.stdout, reports.capsule_report(document))
        for private in (str(ROOT), str(Path.home()), "private/"):
            self.assertNotIn(private, self.text.stdout + self.json.stdout)

    def test_the_run_report_of_every_run_of_the_capsule(self):
        document = json.loads(self.json.stdout)["data"]
        for run in document["runs"]:
            code, data, text = cli.runs_show(mock.Mock(run=run["run_id"]), None)
            metadata = (evidence.run_path(run["run_id"]) / "metadata.json").read_text()
            self.assertEqual((code, data["evidence_status"], data["source_revision"], data["experiment"]["configuration"]), (0, "VALID", run["simulator_revision"], run["configuration"]))
            self.assertLessEqual(numbers(text), numbers(metadata))

    def test_an_evaluation_of_the_real_capsule_is_stored_elsewhere(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            transcripts.atlas_record()(root)
            with mock.patch.dict(evidence.CACHE), mock.patch.object(atlas, "EVALUATIONS", root / "evaluations"), mock.patch.object(cli, "ROOT", root):
                code, data, text = cli.atlas_evaluate(mock.Mock(records=[str(root / "atlas/example.toml")], capsule=REAL), load_cli())
            result = data["evaluations"][0]
            self.assertTrue((root / result["stored_as"]).is_file())
        self.assertEqual((code, result["capsule"]["status"]), (0, "VALID"))
        self.assertTrue(text.startswith("Evidence"))
        self.assertLessEqual(numbers(text), numbers(json.dumps(data)))


if __name__ == "__main__":
    unittest.main()
