"""The checks that need Node: a clean install, types, a byte-identical rebuild, the Node tests and the browser tests (docs/frontend.md)."""
import argparse
import copy
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import capsule
import view_model
import workbench_page
from workbench_page import BUNDLE, WORKBENCH

ROOT = Path(__file__).resolve().parents[1]
PLAYWRIGHT = ROOT / ".venv/playwright/node_modules/playwright"
FIXTURES = ROOT / "tests/fixtures/view-model"
CAPSULE = "e1-refs-sweep/20261222T022145Z-fb36446bdfbd"


def step(problems, name, *command):
    result = subprocess.run(command, cwd=WORKBENCH, capture_output=True, text=True, check=False)
    print(f"Frontend {name}: {'PASS' if result.returncode == 0 else 'FAIL'}")
    if result.returncode:
        print((result.stdout + result.stderr)[-6000:])
        problems.append(f"frontend {name} failed")
    return result


def edited(document, edits):
    document = copy.deepcopy(document)
    for edit in edits:
        *parents, last = edit["path"]
        target = document
        for part in parents:
            target = target[part]
        target[last] = edit["set"]
    return document


def make_pages(folder):
    """The pages of the browser test: the stored capsule when it is on this machine, the synthetic document, each adversarial document with its twin, a stale renderer and another version."""
    renderer, _ = workbench_page.renderer_source()
    synthetic = json.loads((FIXTURES / "synthetic.json").read_text())
    synthetic["sources"]["renderer"] = renderer
    documents = {"synthetic": synthetic, "stale": edited(synthetic, [{"path": ["sources", "renderer", "state"], "set": "stale"}]), "other-version": edited(synthetic, [{"path": ["view_model_version"], "set": "9.9"}])}
    for index, case in enumerate(json.loads((FIXTURES / "adversarial.json").read_text())["cases"]):
        documents |= {f"adversarial-{index}-{side}": edited(synthetic, case[side]) for side in ("hostile", "benign")}
    for name, document in documents.items():
        (Path(folder) / f"{name}.html").write_text(workbench_page.assemble(document))
    stored = capsule.CAPSULES / CAPSULE
    if stored.is_dir():
        workbench_page.write(stored, capsule.check(stored), output=Path(folder) / "real.html")


def check(screenshots=None, tiers=None):
    """Problems found by the frontend checks; a missing tool is a problem and never a skip. `tiers` receives the counts of the Node tests and the browser tests."""
    tiers = {} if tiers is None else tiers
    missing = [f"frontend: {name} is missing" for name in ("node", "npm") if not shutil.which(name)] + ([] if PLAYWRIGHT.is_dir() else ["frontend: the project-local Playwright installation in .venv/playwright is missing"])
    if missing:
        return missing
    problems = []
    major = re.match(r"v(\d+)", subprocess.run(["node", "--version"], capture_output=True, text=True, check=False).stdout)
    if not major or major[1] != (WORKBENCH / ".nvmrc").read_text().strip():
        return [f"frontend: Node {major[1] if major else 'version unknown'} is not the pinned major version"]
    if step(problems, "clean install", "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund").returncode:
        return problems
    step(problems, "types", "npm", "run", "check")
    with tempfile.TemporaryDirectory() as folder:
        if step(problems, "rebuild", "node", "build.mjs", folder).returncode == 0:
            different = [name for name in BUNDLE if (Path(folder) / name).read_bytes() != (WORKBENCH / "bundle" / name).read_bytes()]
            fresh, kept = (json.loads((path / "provenance.json").read_text()) for path in (Path(folder), WORKBENCH / "bundle"))
            different += [f"provenance {key}" for key in ("command", "inputs", "outputs") if fresh[key] != kept[key]]
            print(f"Frontend rebuild compared with the bundle: {'different: ' + ', '.join(different) if different else 'identical bytes'}")
            problems += [f"rebuilt {name} differs from the bundle" for name in different]
    tests = step(problems, "Node tests", "npm", "test")
    print("  " + ", ".join(re.findall(r"\b((?:tests|pass|fail|skipped) \d+)$", tests.stdout, re.M)))
    found = {name: int(number) for name, number in re.findall(r"\b(pass|fail|skipped) (\d+)$", tests.stdout, re.M)}
    if found:
        tiers["frontend"] = {"executed": found["pass"] + found["fail"], "passed": found["pass"], "failed": found["fail"], "skipped": found["skipped"], "reasons": {"frontend: see the Node test output": found["skipped"]} if found["skipped"] else {}}
    with tempfile.TemporaryDirectory() as folder:
        make_pages(folder)
        browser = step(problems, "browser tests", "node", "test/browser.mjs", folder, *([str(Path(screenshots).resolve())] if screenshots else []))
    print("".join(f"  {line}\n" for line in browser.stdout.splitlines()), end="")
    passed, failed = (len(re.findall(rf"^{word} ", browser.stdout, re.M)) for word in ("PASS", "FAIL"))
    tiers["browser"] = {"executed": passed + failed, "passed": passed, "failed": failed, "skipped": 0, "reasons": {}}
    return problems


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reinstall, type-check, rebuild and test the renderer")
    parser.add_argument("--screenshots", metavar="DIRECTORY", help="also write a screenshot of every view in both themes")
    found = check(parser.parse_args().screenshots)
    print("\n".join(f"FAIL: {item}" for item in found) or "Frontend checks: PASS")
    raise SystemExit(1 if found else 0)
