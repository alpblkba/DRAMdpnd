"""Hand-built run records and a temporary workspace for tests of the command line. The command streams are invented: no simulator produced them, and no value in them describes a device."""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
import evidence  # noqa: E402

BANKS = 32  # banks per rank of DDR5_16Gb_x8
TARGET = 19  # flat bank of the aggressor: rank 0, bank group 4, bank 3
ROWS = (1000, 1001, 1002, 1003)
THRESHOLD = 8
RUN_E, RUN_E4 = "20260101T000000Z-aaaaa0", "20260101T000001Z-aaaaa1"
INTERVENTION = "config/MemorySystem/BHDRAMController/plugins/PRAC/ControllerPlugin/abo_recovery_refs"


def address(row, flat, column=0):
    """A physical address that RoCoRaBaCh maps to `row` of flat bank `flat`."""
    return ((((row << 6 | column) << 1 | flat // BANKS) << 3 | flat % BANKS // 4) << 2 | flat % 4) << 6


def stream(refs, rounds):
    """(command lines, debug lines, end cycle) of `rounds` ABO recoveries with `refs` RFMab per rank: rows are activated in rotation until one counter reaches the threshold."""
    commands, log, counters, turn, cycle, refresh = [], [], {}, 0, 1000, 6222

    def command(at, name, rank, group=-1, bank=-1, row=-1, line=0):
        commands.append(f"{at}, {name}, 0, {rank}, {group}, {bank}, {row}, {0 if row >= 0 else -1}, {line}")

    def activate(at):
        nonlocal turn
        row = ROWS[turn % len(ROWS)]
        turn += 1
        command(at, "ACT", 0, 4, 3, row, address(row, TARGET))
        counters[row] = counters.get(row, 0) + 1
        log.append(f"[PRAC] [{TARGET}] [ACT] Row: {row} Act: {counters[row]}")
        command(at + 25, "RD", 0, 4, 3, row, address(row, TARGET))
        return counters[row]

    def refresh_if_due(at):
        """Issue every refresh due before `at`, after the last command; the next activation waits."""
        nonlocal refresh
        while refresh < at:
            issue = max(refresh, int(commands[-1].split(",")[0])) + 1
            for rank in (0, 1):
                command(issue + rank, "REFab", rank)
            refresh += 6222
            at = max(at, issue + 200)
        return at

    for number in range(rounds):
        if number == rounds // 2:
            cycle = refresh_if_due(cycle + 60000)
        while activate(cycle) < THRESHOLD:
            cycle = refresh_if_due(cycle + 100)
            if number % 3 == 2 and max(counters.values()) == THRESHOLD - 1:
                cycle = max(cycle, refresh - 300)  # the refresh falls inside this recovery
        alert, start = cycle + 30, cycle + 318
        log.append(f"[PRAC] [{alert}] <ABOState::NORMAL> Asserting ALERT_N.")
        log.append(f"[PRAC] [{alert}] <ABOState::NORMAL> -> <ABOState::PRE_RECOVERY>")
        for rank in (0, 1):
            command(start - 63 + rank, "PREA", rank)
            log.append(f"[PRAC] [{start - 63 + rank}] <ABOState::PRE_RECOVERY> Received PREA.")
        refresh_if_due(start)
        log.append(f"[PRAC] [{start}] <ABOState::PRE_RECOVERY> -> <ABOState::RECOVERY>")
        for repeat in range(refs):
            for rank in (0, 1):
                last = start + 1 + rank + repeat * 562
                command(last, "RFMab", rank)
                for bank in range(BANKS):
                    flat = rank * BANKS + bank
                    row = max(counters, key=counters.get) if flat == TARGET and any(counters.values()) else None
                    log.append(f"[PRAC] [{flat}] [RFM] " + ("No critical row." if row is None else f"Row: {row} Act: {counters[row]}"))
                    if row is not None:
                        counters[row] = 0
        log.append(f"[PRAC] [{last}] <ABOState::RECOVERY> -> <ABOState::DELAY>")
        cycle = last + (40 if number % 4 == 1 else 565)  # a short delay lets the next episode start while this RFMab is still busy
        activate(cycle)
        log.append(f"[PRAC] [{cycle}] <ABOState::DELAY> -> <ABOState::NORMAL>")
        cycle = refresh_if_due(cycle + 100)
    return commands, log, cycle + 7000


def prac_run(folder, name, configuration, refs=1, rounds=12):
    """Write one run record `folder`/wmb/`name` of an E1 debug configuration with a lower alert threshold; returns its directory."""
    run = Path(folder) / "wmb" / name
    commands, log, end = stream(refs, rounds)
    config = (ROOT / f"experiments/e1/{configuration}.yaml").read_text().replace("abo_threshold: 256", f"abo_threshold: {THRESHOLD}")
    traces = {"aggressor.trace": [f"0 {address(ROWS[i % 4], TARGET)}" for i in range(64)], "probe.trace": [f"0 {address(2000 + i, 40)}" for i in range(40)],
              "observer.trace": [f"3 {address(3000 + i, 8)}" for i in range(40)], "flush.trace": ["0 0"]}
    inputs = {"config.yaml": config, **{key: "\n".join(lines) + "\n" for key, lines in traces.items()}}
    statistics = ["Frontend:", "  impl: BHO3", *(f"  insts_recorded_core_{core}: {count}\n  cycles_recorded_core_{core}: 40000" for core, count in ((0, 160), (1, 64), (2, 30))),
                  "MemorySystem:", f"  total_num_read_requests: {len(commands) // 2}", "  total_num_write_requests: 0", f"  memory_system_cycles: {end}"]
    outputs = {"commands/trace.ch0": "\n".join(commands) + "\n", "latency.txt": "".join(f"{4000 + 300 * i} {180 if i % 7 else 1900 + 500 * refs} {address(2000 + i, 40)}\n" for i in range(30)),
               "stderr.txt": "", "stdout.txt": "\n".join(["[Ramulator::DDR5-VRR] nRFM1: 560", *log, *statistics]) + "\n"}
    return record(run, inputs, outputs, experiment={"name": "e1", "configuration": configuration}, timeout_seconds=60)


def record(run, inputs, outputs, **changes):
    """Write inputs (the first one is the configuration), outputs and matching metadata of one run directory ARTIFACT/NAME."""
    for relative, content in (inputs | outputs).items():
        (run / relative).parent.mkdir(parents=True, exist_ok=True)
        (run / relative).write_bytes(content if isinstance(content, bytes) else content.encode())
    hashes = {relative: evidence.sha256(run / relative) for relative in outputs}
    (run / "outputs.sha256").write_text("".join(f"{digest}  {relative}\n" for relative, digest in sorted(hashes.items())))
    configuration, *workloads = [{"file": relative, "sha256": evidence.sha256(run / relative)} for relative in inputs]
    image, artifact = "sha256:" + "b" * 64, run.parent.name
    metadata = {"schema_version": 2, "run_id": run.name, "artifact": artifact, "source_repository": f"https://example.invalid/{artifact}", "source_revision": evidence.PINS[artifact], "execution_status": "SUCCESS", "exit_status": 0,
                "started_at": "2026-01-01T00:00:00+00:00", "completed_at": "2026-01-01T00:00:02+00:00", "wall_seconds": 2.0, "command": ["synthetic", image], "simulator_executable": "synthetic", "simulator_sha256": "a" * 64,
                "environment": {"kind": "test", "image": "synthetic", "image_id": image}, "host": {"system": "synthetic", "architecture": "synthetic"}, "configuration": configuration, "workloads": workloads,
                "native_output_files": sorted(hashes), "output_hashes": hashes, "output_manifest_sha256": evidence.sha256(run / "outputs.sha256")} | changes
    (run / "metadata.json").write_text(json.dumps(metadata))
    return run


def binary_trace():
    """A RAM2BIN 1.2 file with two commands on one bank."""
    levels, commands, timings = (b"channel", b"rank"), (b"ACT", b"RD"), (b"tCK_ps",)
    spec = b"".join(name + b"\0" for name in levels) + bytes(4 * len(levels)) + b"".join(name + b"\0" for name in commands) + bytes(2 * len(commands)) + b"".join(name + b"\0" for name in timings) + struct.pack("<i", 625)
    spec += bytes(-len(spec) % 8)
    count = 2
    chunk = struct.pack("<II", count, 0) + struct.pack("<2q", 10, 20) + bytes(16 * count) + bytes((0, 1)) + bytes(3 * count) + struct.pack("<4i", 0, 0, 1, 1)
    header = b"RAM2BIN\0\x01\x02" + struct.pack("<4H", 1, len(levels), len(commands), len(timings))
    header = header.ljust(24, b"\0") + struct.pack("<I", 0)
    header = header.ljust(32, b"\0") + struct.pack("<QQ", count, 64 + len(spec))
    return header.ljust(64, b"\0") + spec + chunk + bytes(-len(chunk) % 8)


PROGRAM = ("bin/dramdpnd", "scripts/*.py", "scripts/workbench-template.html", "rules/*.toml", "content/*.toml", "docs/contracts/*.md", "experiments/*.*", "experiments/e1/*.*",
           "workbench/bundle/*", "workbench/src/**/*.*", "workbench/*.json", "workbench/build.mjs", "workbench/.nvmrc")
# Loaded by every interpreter the workspace starts: the clock stands still and random names are fixed, so an output depends only on the inputs.
FROZEN = """import datetime
import uuid


class Frozen(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        moment = cls(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)
        return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)


datetime.datetime = Frozen
uuid.uuid4 = lambda: uuid.UUID(int=0x1234567890abcdef1234567890abcdef)
"""
# Stand-ins for every program the command line can start. `docker` reports no image, so an artifact form is refused, and a `docker run` leaves a mark that fails the test.
STAND_INS = {
    "git": """case "$*" in
  *--version*) echo "git version 0.0.0" ;;
  *external/ramulator2*rev-parse*) echo 7bead6cb7c4b03e095c6d4769ae3181a8e0bf6da ;;
  *external/wmb*rev-parse*) echo c4809a89299f47d7f02b7f922453cd8f7647e479 ;;
  *external/ramulator2*diff*) [ ! -e "$(dirname "$0")/../upstream-modified" ] ;;
  *rev-parse*) echo 0000000000000000000000000000000000000000 ;;
esac""",
    "docker": '[ "$1" = run ] && echo "$*" >> "$(dirname "$0")/../docker-was-run"\nexit 1',
    "browser": 'echo "$1" >> "$(dirname "$0")/../browser-opened"',
    "cmake": "echo cmake version 0.0.0", "c++": "echo c++ 0.0.0", "node": "echo v0.0.0", "npm": "echo 0.0.0"}


def workspace(folder):
    """A copy of the program under `folder` with stand-ins for the programs it starts and without any run; returns its resolved root."""
    root = Path(folder).resolve() / "workspace"
    for pattern in PROGRAM:
        for source in ROOT.glob(pattern):
            if source.is_file():
                target = root / source.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    (root / "stand-ins/bin").mkdir(parents=True)
    for name, body in STAND_INS.items():
        path = root / "stand-ins/bin" / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
    (root / "stand-ins/python").mkdir()
    (root / "stand-ins/python/sitecustomize.py").write_text(FROZEN)
    return root


def environment(root, changes=()):
    """The complete environment of a command in the workspace; nothing of the caller's environment enters it."""
    return {"PATH": f"{root}/stand-ins/bin:/usr/bin:/bin", "PYTHONPATH": f"{root}/stand-ins/python", "PYTHONDONTWRITEBYTECODE": "1", "HOME": f"{root}/stand-ins", "BROWSER": f"{root}/stand-ins/bin/browser %s",
            "COLUMNS": "80", "LC_ALL": "C.UTF-8", "TZ": "UTC", "TERM": "xterm-256color"} | dict(changes)


def cli(root, *arguments, **changes):
    """Run one command in the workspace with the interpreter that runs the test."""
    return subprocess.run([sys.executable, str(root / "bin/dramdpnd"), *arguments], cwd=root, env=environment(root, changes), stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)


def add_runs(root):
    """Two runs that differ in one setting, with fixed times, so their order in a listing is fixed."""
    for number, (run, configuration, refs) in enumerate(((RUN_E, "E_abo_debug", 1), (RUN_E4, "E4_abo_debug", 4))):
        path = prac_run(root / "runs", run, configuration, refs)
        os.utime(path, (1767225600 + number, 1767225600 + number))


def seal(root, name="synthetic", gap=9000):
    """A capsule NAME of the two runs, built by the command line; returns its directory."""
    result = cli(root, "capsule", "build", name, "--runs", RUN_E, RUN_E4, "--pairs", f"{RUN_E}:{RUN_E4}", "--intervention", INTERVENTION, "--storm-gap", str(gap))
    if result.returncode:
        raise AssertionError(result.stderr)
    return root / result.stdout.split(";")[0].removeprefix("capsule ")


class SyntheticRuns(unittest.TestCase):
    def test_the_invented_runs_carry_every_case_the_reports_need(self):
        with tempfile.TemporaryDirectory() as folder:
            root = workspace(folder)
            add_runs(root)
            sealed = seal(root)
            self.assertEqual([evidence.verify(root / "runs/wmb" / run)["status"] for run in (RUN_E, RUN_E4)], ["VALID", "VALID"])
            checked = cli(root, "capsule", "check", f"synthetic/{sealed.name}")
            self.assertEqual((checked.returncode, checked.stdout.split(":")[0]), (0, "VALID"), checked.stderr)
            opened = cli(root, "open", "capsule", "synthetic", "--print")
            self.assertEqual(opened.returncode, 0, opened.stderr)
            page = (root / "runs/workbench/capsules" / sealed.name / "index.html").read_text()
            runs = json.loads(page.split('id="view-model">')[1].split("</script>")[0])["episodes"]["runs"]
            # One run has fewer episodes that are not clean than a page shows, the other has enough.
            self.assertEqual([[item["group"] for item in run["episodes"]].count("not_clean") for run in runs], [2, 3])
            self.assertEqual({part["kind"] for run in runs for item in run["episodes"] for part in item["overlaps"]}, {"refab_busy", "other_rfmab_busy"})
            self.assertFalse((root / "stand-ins/docker-was-run").exists())


if __name__ == "__main__":
    unittest.main()
