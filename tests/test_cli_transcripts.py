"""Replays every recorded command line transcript in a temporary workspace and compares the bytes, the exit code and the files written.

tests/fixtures/cli/*.json holds transcripts of invented runs. runs/transcripts/*.json holds transcripts of the runs on this machine and stays out of the repository. A file is a list of cases: `name`, `argv`, `prepare` (steps from PREPARE), `environment` (only what the case adds) and `terminal` (which of stdin, stdout and stderr are one). `python3 tests/test_cli_transcripts.py --record` runs the cases that have no result yet and stores what they do; it never replaces a recorded result.

A text that depends on the workspace or on the content of a file is stored as a token in angle brackets, and the replay computes the token's value from the files it finds. `mask` names the host fields of `doctor` that are not compared. migrations.json lists every recorded behaviour that has changed on purpose: `commands` holds the result that replaces a recorded one, and `interpreter` holds both results on a Python without tomllib.
"""

import concurrent.futures
import contextlib
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
from test_tiers import needs  # noqa: E402
import evidence  # noqa: E402
import test_synthetic_runs as synthetic  # noqa: E402

FIXTURES = ROOT / "tests/fixtures/cli"
PRIVATE = ROOT / "runs/transcripts"
MIGRATIONS = FIXTURES / "migrations.json"
VERSION = f"{sys.version_info.major}.{sys.version_info.minor}"
STREAMS = ("stdin", "stdout", "stderr")
PLAIN = "Frontend:\n  impl: BHO3\nMemorySystem:\n  DRAM:\n    timing:\n      preset: {preset}\n"


def plain_run(root, name, artifact="wmb", preset="DDR5_3200AN", files=(), **changes):
    """A run of three commands."""
    fields = 9 if artifact == "wmb" else 8
    lines = ["10, ACT, 0, 0, 0, 1, 7, 0, 4096", "20, RD, 0, 0, 0, 1, 7, 0, 4096", "30, PRE, 0, 0, 0, 1, 7, 0, 4096"]
    outputs = {"commands/trace.ch0": "".join(", ".join(line.split(", ")[:fields]) + "\n" for line in lines),
               "stdout.txt": "Frontend:\n  insts_recorded_core_0: 512\nMemorySystem:\n  total_num_read_requests: 1\n  total_num_write_requests: 0\n  memory_system_cycles: 40\n"} | dict(files)
    return synthetic.record(root / "runs" / artifact / name, {"config.yaml": PLAIN.format(preset=preset), "ordinary.trace": "4 4096\n"}, outputs, **changes)


def other_runs(root):
    """One run per evidence status and execution status, and one per kind of trace."""
    plain_run(root, "plain")
    plain_run(root, "other-tree", "qprac")
    plain_run(root, "no-clock", "chronus", "Invented")
    plain_run(root, "failed", files={"stderr.txt": "first line\nsimulator stopped\n"}, execution_status="FAILED", exit_status=124)
    plain_run(root, "incomplete", execution_status="INCOMPLETE", exit_status=None)
    plain_run(root, "other-revision", source_revision="0" * 40)
    altered = plain_run(root, "altered")
    (altered / "stdout.txt").write_text((altered / "stdout.txt").read_text() + "  added: 1\n")
    legacy = plain_run(root, "legacy")
    metadata = json.loads((legacy / "metadata.json").read_text())
    for key in ("schema_version", "run_id", "execution_status", "environment", "output_hashes", "output_manifest_sha256"):
        del metadata[key]
    (legacy / "metadata.json").write_text(json.dumps(metadata))
    (root / "runs/wmb/no-metadata").mkdir()
    synthetic.record(root / "runs/ramulator/binary", {"config.py": "# invented\n", "ordinary.trace": "4 4096\n"}, {"commands.ram2bin": synthetic.binary_trace(), "stats.json": '{"frontend": {}, "memory_system": {"cycles": 40}}'})
    for number, path in enumerate(sorted((root / "runs").glob("*/*"))):
        if path.parent.name != "capsules":
            os.utime(path, (1767225600 + number, 1767225600 + number))


def capsules(root, name="synthetic"):
    return sorted(path for path in (root / "runs/capsules" / name).glob("*") if (path / "manifest.json").is_file())


def write(relative, text):
    def step(root):
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(text)
    return step


def append(relative, text):
    return lambda root: (root / relative).write_text((root / relative).read_text() + text)


def altered_capsule(root):
    path = capsules(root)[0] / f"outputs/{synthetic.RUN_E4}.json"
    path.write_text(path.read_text().replace("observed", "OBSERVED", 1))


def annotate(text):
    return lambda root: (capsules(root)[0] / "annotations.json").write_text(json.dumps({"intent": text, "findings": "An invented finding."}))


def linked_runs(root):
    (root / "runs").rename(root / "elsewhere")
    (root / "runs").symlink_to(root / "elsewhere")


def run_command(*arguments):
    def step(root):
        result = synthetic.cli(root, *arguments)
        if result.returncode:
            raise AssertionError(result.stderr)
    return step


def executable(relative, body):
    def step(root):
        write(relative, f"#!/bin/sh\n{body}\n")(root)
        (root / relative).chmod(0o755)
    return step


RECORD = """id = "synthetic.example"
version = 1
statement = "an invented statement"
diagnostic = false
registration = "retrospective"
registered_at = 2026-01-01T12:00:00+00:00
experiment = "e1"
configurations = ["E_abo_debug", "E4_abo_debug"]
predicate = "preds:PREDICATE"
failure_interpretation = "invented"
tolerance = { kind = "minimum", minimum = 1, justification = "invented" }

[analysis]
G = { value = 9000, justification = "invented" }

[pairs]
configurations = [["E_abo_debug", "E4_abo_debug"]]

[[rests_on]]
rule = "analysis.abo_storm"
answer = "invented answer"
basis = "derived"

[[measure]]
key = "phase"
name = "NAME"
version = "MEASURE_VERSION"
"""
PREDICATES = """def always(values, parameters, analysis, tolerance):
    return True


def never(values, parameters, analysis, tolerance):
    return False
"""


def atlas_record(predicate="always", name="rank_offsets"):
    def step(root):
        import atlas
        text = RECORD.replace("PREDICATE", predicate).replace("NAME", name).replace("MEASURE_VERSION", atlas.default_definitions()[name]["version"])
        write("atlas/example.toml", text)(root)
        write("atlas/preds.py", PREDICATES)(root)
    return step


def workloads(root):
    definition = json.loads((root / "experiments/e1/experiment.json").read_text())
    for name in definition["workloads"]:
        write(f"{definition['workload_dir']}/{name}", "0 0\n")(root)


def edit_definition(change):
    def step(root):
        path = root / "experiments/e1/experiment.json"
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data))
    return step


VIEWER = '''class VisualizerError(Exception):
    pass


class VisualizerServer:
    link = "http://localhost:1/invented"

    def __init__(self, traces):
        if FAILS:
            raise VisualizerError("invented viewer failure")

    def start(self):
        pass

    def wait(self):
        return 0
'''


def one_contract(root):
    for path in (root / "docs/contracts").glob("*.md"):
        path.unlink()
    write("docs/contracts/invented.md", "Text that cites rule:prac.alert.threshold.\n")(root)


def viewer(fails=False):
    def step(root):
        write("external/ramulator2/visualizer/.output/server/index.mjs", "")(root)
        write("external/ramulator2/python/ramulator/__init__.py", "")(root)
        write("external/ramulator2/python/ramulator/visualizer.py", VIEWER.replace("FAILS", str(fails)))(root)
    return step


# Changes to the workspace before a command runs. Each case names the ones it needs, in order.
PREPARE = {
    "second capsule": lambda root: synthetic.seal(root, gap=9001),
    "altered capsule": altered_capsule,
    "annotated capsule": annotate("An invented intent."),
    "private path in the notes": annotate("See /" + "Users/invented/notes."),
    "malformed notes": lambda root: (capsules(root)[0] / "annotations.json").write_text("{"),
    "no native runs": lambda root: shutil.rmtree(root / "runs/wmb"),
    "altered bundle": append("workbench/bundle/renderer.css", "body{}"),
    "changed renderer source": append("workbench/src/main.ts", "export {};\n"),
    "linked runs": linked_runs,
    "one name in two trees": lambda root: shutil.copytree(root / "runs/wmb/plain", root / "runs/qprac/plain"),
    "source checkout": lambda root: (root / "external/wmb").mkdir(parents=True),
    "simulator binary": write("external/wmb/PRACLeak/ramulator2/build-linux/ramulator2", "invented\n"),
    "experiment workloads": workloads,
    "atlas record": atlas_record(),
    "atlas record that fails": atlas_record("never"),
    "atlas record without a window": atlas_record(name="refresh_collision"),
    "registered record": run_command("atlas", "register", "atlas/example.toml"),
    "malformed record": write("atlas/bad.toml", "id = 1\n"),
    "malformed snapshot": write("atlas/bad.json", "{}"),
    "malformed definition": write("experiments/e1/experiment.json", "{"),
    "definition without workloads": edit_definition(lambda data: data.pop("workload_dir")),
    "definition with a long timeout": edit_definition(lambda data: data.update(timeout_seconds=9000)),
    "plotting stand-in": executable(".venv/bin/python", 'echo "figures of $2"\nexit 3'),
    "unregistered citation": write("docs/contracts/invented.md", "Text that cites rule:invented.rule.\n"),
    "one invented contract": one_contract,
    "malformed register": write("rules/prac.toml", "="),
    "viewer checkout": lambda root: (root / "external/ramulator2").mkdir(parents=True),
    "modified viewer checkout": write("stand-ins/upstream-modified", ""),
    "viewer": viewer(),
    "failing viewer": viewer(True),
    "no upstream run": lambda root: shutil.rmtree(root / "runs/ramulator"),
}


def snapshot(root):
    return {path.relative_to(root).as_posix(): evidence.sha256(path) for path in root.rglob("*") if path.is_file() and not path.is_symlink() and "stand-ins" not in path.relative_to(root).parts}


def tokens(root):
    """{text: token} for what a command prints about this workspace: its path, and identities that follow from the content of its files."""
    out = {str(root): "<workspace>", evidence.sha256(root / "rules/prac.toml"): "<sha256 of rules/prac.toml>"}
    for folder in sorted((root / "runs/capsules").glob("*")):
        for number, path in enumerate(capsules(root, folder.name), 1):
            label = f"{folder.name} {number}"
            digest = evidence.sha256(path / "manifest.json")
            out |= {path.name: f"<id of {label}>", digest: f"<manifest sha256 of {label}>", f"-{digest[:12]}.json": f"-<short manifest sha256 of {label}>.json"}
    for path in (root / "atlas").glob("*.snapshot.json"):
        out[json.loads(path.read_text())["snapshot_sha256"]] = f"<snapshot sha256 of {path.name}>"
    return out


def replace_all(text, table):
    for key in sorted(table, key=len, reverse=True):
        text = text.replace(key, table[key])
    return text


def play(case, template):
    """Run one case in its own copy of `template` and return what it did in the form a transcript stores."""
    with tempfile.TemporaryDirectory(prefix="dramdpnd-transcript-") as folder:
        root = Path(folder).resolve() / "workspace"
        copy_tree(template, root)
        for step in case.get("prepare", []):
            PREPARE[step](root)
        before = snapshot(root)
        arguments = [replace_all(argument, {token: text for text, token in tokens(root).items()}) for argument in case["argv"]]
        code, out, err = start([sys.executable, str(root / "bin/dramdpnd"), *arguments], root, synthetic.environment(root, case.get("environment", {})), case.get("terminal", []))
        after = snapshot(root)
        if (root / "stand-ins/docker-was-run").exists():
            raise AssertionError(f"{case['name']}: the command started a container")
        table = tokens(root)
        opened = root / "stand-ins/browser-opened"
        result = {"exit_code": code, "stdout": text_of(out, case, table), "stderr": text_of(err, case, table),
                  "files": sorted(re.sub(r"(runs/event-cache/)[0-9a-f]{64}$", r"\1<entry>", replace_all(name, table)) for name in after if after[name] != before.get(name)),
                  "removed": sorted(replace_all(name, table) for name in before if name not in after),
                  "opened": [replace_all(line, table) for line in opened.read_text().splitlines()] if opened.exists() else []}
        if any("usage: dramdpnd" in re.sub(r"\x1b\[[\d;]*m", "", "".join(result[name])) for name in ("stdout", "stderr")):
            result["interpreter"] = VERSION  # argparse words and colours its messages differently in each minor version
        return result


def text_of(data, case, table):
    """Lines with their ends. Line numbers of the program are left out: of a traceback only the first and last lines are kept."""
    text = re.sub(r"(scripts/\w+\.py):\d+", r"\1:<line>", replace_all(data.decode(), table))
    text = re.sub(r"(Traceback \(most recent call last\):\n).*?\n(?=[A-Za-z_][\w.]*(?:Error|Exception|Interrupt)\b)", r"\1", text, flags=re.S)
    for field in case.get("mask", []):
        text = re.sub(rf"^({re.escape(field)}: ).*$", r"\1<masked>", text, flags=re.M)
    return text.splitlines(keepends=True)


def copy_tree(source, target):
    """A copy that keeps times and links; on macOS the files share their blocks until one of them changes."""
    if sys.platform == "darwin" and subprocess.run(["/bin/cp", "-cRp", str(source), str(target)], capture_output=True, check=False).returncode == 0:
        return
    shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True)


def start(command, cwd, environment, terminals):
    """Run a command with a pseudo-terminal on each stream named in `terminals`; returns the exit code and the bytes of both outputs."""
    masters, handles = {}, {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    for name in terminals:
        masters[name], handles[name] = pty.openpty()
        settings = termios.tcgetattr(handles[name])
        settings[1] &= ~termios.OPOST  # the bytes the command wrote, without added carriage returns
        termios.tcsetattr(handles[name], termios.TCSANOW, settings)
    process = subprocess.Popen(command, cwd=cwd, env=environment, **handles)
    sources = {masters[name] if name in masters else getattr(process, name).fileno(): name for name in ("stdout", "stderr")}
    output = {"stdout": b"", "stderr": b""}
    try:
        while sources:
            ready, _, _ = select.select(list(sources), [], [], 0.05)
            ended = process.poll() is not None
            for handle in ready:
                try:
                    data = os.read(handle, 65536)
                except OSError:
                    data = b""
                output[sources[handle]] += data
                if not data:
                    del sources[handle]
            if ended and not ready:
                break
        return process.wait(), output["stdout"], output["stderr"]
    finally:
        for name in masters:
            os.close(masters[name])
            os.close(handles[name])
        for name in ("stdout", "stderr"):
            if getattr(process, name):
                getattr(process, name).close()


def make_template(folder):
    root = synthetic.workspace(folder)
    synthetic.add_runs(root)
    other_runs(root)
    synthetic.seal(root)
    return root


def private_template(folder, records):
    """The program with copies of the named run records and capsules of this machine."""
    root = synthetic.workspace(folder)
    for relative in records:
        (root / "runs" / relative).parent.mkdir(parents=True, exist_ok=True)
        copy_tree(ROOT / "runs" / relative, root / "runs" / relative)
    return root


def differences(expected, found):
    """What a replay did differently, as lines. Text that argparse wrote is compared only under the minor version that recorded it."""
    same = expected.get("interpreter") in (None, VERSION)
    out = []
    for key in ("exit_code", "files", "removed", "opened", "stdout", "stderr"):
        a, b = expected[key], found[key]
        if key in ("stdout", "stderr") and not same:
            a, b = bool(a), bool(b)
        if a != b:
            out.append(f"{key}: recorded {str(a)[:1500]}\n   found {str(b)[:1500]}")
    return out


def cases(folder):
    return {path.stem: json.loads(path.read_text()) for path in sorted(folder.glob("*.json")) if path != MIGRATIONS}


def migrations():
    return {item["name"]: item["after"] for item in json.loads(MIGRATIONS.read_text())["commands"]}


def run_all(selected, template, workers):
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        return list(zip(selected, pool.map(lambda case: play(case, template), selected)))


class Transcripts(unittest.TestCase):
    maxDiff = None

    def test_every_public_transcript_replays(self):
        changed = migrations()
        selected = [case for group in cases(FIXTURES).values() for case in group]
        self.assertEqual(len({case["name"] for case in selected}), len(selected))
        self.assertLessEqual(set(changed), {case["name"] for case in selected})
        with tempfile.TemporaryDirectory() as folder:
            for case, found in run_all(selected, make_template(folder), min(8, os.cpu_count() or 1)):
                with self.subTest(case=case["name"]):
                    self.assertEqual(differences(changed.get(case["name"], case["result"]), found), [])

    def test_a_changed_byte_code_or_file_is_reported(self):
        base = {"exit_code": 0, "files": [], "removed": [], "opened": [], "stdout": ["a\n"], "stderr": []}
        for key, value in (("exit_code", 1), ("files", ["x"]), ("removed", ["x"]), ("opened", ["x"]), ("stdout", ["b\n"]), ("stderr", ["a\n"])):
            self.assertEqual(len(differences(base, base | {key: value})), 1, key)
        self.assertEqual(differences(base | {"interpreter": "0.0"}, base | {"stdout": ["b\n"]}), [])
        self.assertEqual(len(differences(base | {"interpreter": "0.0"}, base | {"stdout": []})), 1)


class PrivateTranscripts(unittest.TestCase):
    maxDiff = None

    @needs("evidence", any(PRIVATE.glob("*.json")), "no transcript of the runs on this machine in runs/transcripts")
    def test_every_transcript_of_the_runs_on_this_machine_replays(self):
        changed = migrations()
        for path in sorted(PRIVATE.glob("*.json")):
            data = json.loads(path.read_text())
            with tempfile.TemporaryDirectory() as folder:
                for case, found in run_all(data["transcripts"], private_template(folder, data["records"]), 4):
                    with self.subTest(case=case["name"]):
                        self.assertEqual(differences(changed.get(case["name"], case["result"]), found), [])


def store(path, data):
    path.write_text(json.dumps(data, indent=1, ensure_ascii=True) + "\n")


def record():
    """Fill in the cases that have no result, and make the results of the declared migrations again."""
    declared = json.loads(MIGRATIONS.read_text())
    with tempfile.TemporaryDirectory() as folder:
        template = make_template(folder)
        for name, group in cases(FIXTURES).items():
            for case, found in run_all([case for case in group if "result" not in case], template, 8):
                case["result"] = found
                print(f"{name}: {case['name']}: exit {found['exit_code']}")
            store(FIXTURES / f"{name}.json", group)
            after = {case["name"]: found for case, found in run_all([case for case in group if case["name"] in migrations()], template, 8)}
            for item in declared["commands"]:
                item["after"] = after.get(item["name"], item["after"])
    store(MIGRATIONS, declared)
    for path in sorted(PRIVATE.glob("*.json")) if PRIVATE.is_dir() else []:
        data = json.loads(path.read_text())
        missing = [case for case in data["transcripts"] if "result" not in case]
        with tempfile.TemporaryDirectory() if missing else contextlib.nullcontext() as folder:
            for case, found in run_all(missing, private_template(folder, data["records"]) if missing else None, 4):
                case["result"] = found
                print(f"{path.stem}: {case['name']}: exit {found['exit_code']}")
        store(path, data)


if __name__ == "__main__":
    if sys.argv[1:] == ["--record"]:
        record()
    else:
        unittest.main()
