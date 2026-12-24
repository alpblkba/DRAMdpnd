#!/usr/bin/env python3
"""Check project-owned publication candidates without changing historical evidence."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import run_tests
from evidence import PINS, ROOT, discover
from workbench import verified_figures
import cli_reference
from workbench_page import bundle_problems


def markdown_targets(path):
    for target in re.findall(r"!?\[[^\]]*\]\(([^)]+)\)", path.read_text()):
        target = target.split("#", 1)[0]
        if target and not target.startswith(("https://", "http://", "mailto:")):
            yield path.parent / target


def asset_valid(path):
    limit = 8 if path.name in ("workbench.gif", "ramviz.gif") else 5
    if not path.is_file() or not 0 < path.stat().st_size <= limit * 1024 * 1024:
        return False
    header = path.read_bytes()[:8]
    return header[:6] in (b"GIF87a", b"GIF89a") if path.suffix == ".gif" else header == b"\x89PNG\r\n\x1a\n"


def run(*args, env=None):
    result = subprocess.run(args, cwd=ROOT, check=False, env=env)
    if result.returncode:
        raise RuntimeError(f"{' '.join(map(str, args))} exited {result.returncode}")


def tests_by_tier(problems, *options, env=None):
    """Run the tests in a process of their own, so their temporary event cache stays theirs, and return the counts of every tier."""
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "tiers.json"
        code = subprocess.run([sys.executable, str(ROOT / "scripts/run_tests.py"), "--report", str(report), *options], cwd=ROOT, check=False, env=env).returncode
        if not report.is_file():
            raise RuntimeError(f"the tests stopped without a report (exit {code})")
        counted = json.loads(report.read_text())
    problems += [f"tests: {problem}" for problem in counted["problems"]] + [f"tests: {row['failed']} failed in the {name} tier" for name, row in counted["tiers"].items() if row["failed"]]
    if code and not problems:
        problems.append(f"the tests exited {code}")
    return counted["tiers"]


def main():
    parser = argparse.ArgumentParser(description="Check public files and local evidence without rebuilding simulators")
    parser.add_argument("--integration", action="store_true", help="run four bounded Docker integration tests")
    parser.add_argument("--demos", action="store_true", help="regenerate terminal and browser demonstration GIFs")
    parser.add_argument("--frontend", action="store_true", help="reinstall, type-check, rebuild and test the renderer; needs Node and the project-local Playwright")
    parser.add_argument("--maintainer", action="store_true", help="everything --frontend runs, and no skip in the evidence and browser tiers; needs the recorded runs and capsules")
    args = parser.parse_args()
    args.frontend |= args.maintainer
    problems = []
    # The whole suite, as `python3 -m unittest discover -s tests` runs it; the Docker harness tests skip unless --integration sets DRAMDPND_INTEGRATION.
    tiers = tests_by_tier(problems)
    for command in (("help",), ("doctor",), ("status",), ("rules", "check")):
        run(sys.executable, ROOT / "bin/dramdpnd", *command)
    invalid = subprocess.run([sys.executable, ROOT / "bin/dramdpnd", "not-a-command"], cwd=ROOT, capture_output=True, text=True, check=False)
    if invalid.returncode == 0 or "Usage:" not in invalid.stdout:
        problems.append("invalid CLI command lacked a nonzero usage diagnostic")
    if shutil.which("node"):
        script = (ROOT / "scripts/workbench-template.html").read_text().split("<script>", 1)[1].split("</script>", 1)[0]
        syntax = subprocess.run(["node", "--check"], input=script, capture_output=True, text=True, check=False)
        if syntax.returncode:
            problems.append("workbench JavaScript syntax failed: " + syntax.stderr.strip())
        browser_syntax = subprocess.run(["node", "--check", str(ROOT / "scripts/record_browser_demos.cjs")], capture_output=True, text=True, check=False)
        if browser_syntax.returncode:
            problems.append("browser recorder JavaScript syntax failed: " + browser_syntax.stderr.strip())
    else:
        print("Workbench JavaScript syntax: NOT_TESTED (Node unavailable)")
    problems += [f"{name} differs from the command model; run scripts/cli_reference.py" for name in cli_reference.stale()]
    lint = ["mandoc", "-T", "lint", "-W", "warning"] if shutil.which("mandoc") else ["groff", "-man", "-ww", "-z"] if shutil.which("groff") else None
    if lint:
        page = subprocess.run([*lint, str(ROOT / "docs/dramdpnd.1")], capture_output=True, text=True, check=False)
        if page.returncode or page.stdout or page.stderr:
            problems.append("manual page: " + (page.stdout + page.stderr).strip())
    print(f"Manual page syntax: {'checked with ' + lint[0] if lint else 'NOT_TESTED (needs mandoc or groff)'}")
    integrity, stale = bundle_problems()
    problems += [f"renderer bundle integrity: {item}" for item in integrity] + [f"renderer bundle is stale: {item}" for item in stale]
    print(f"Renderer bundle against its provenance manifest: {'FAIL' if integrity or stale else 'consistent'} (a consistency check, not build evidence)")
    docs = [ROOT / "README.md", ROOT / "THIRD_PARTY.md", *(ROOT / "docs").glob("*.md"), *(ROOT / "docs/contracts").glob("*.md")]
    docs = [path for path in docs if not path.name.startswith("development-report")]
    readme = (ROOT / "README.md").read_text()
    if not readme.startswith("# DRAMdpnd = DRAM dependability platform\n"):
        problems.append("README does not open with the approved project identity")
    for title in ("When Mitigations Backfire: Timing Channel Attacks and Defense for PRAC-Based RowHammer Mitigations", "QPRAC: Secure and Practical PRAC-based RowHammer Mitigation using Priority Queues", "Chronus: Understanding and Securing the Cutting-Edge Industry Solutions to DRAM Read Disturbance"):
        if f"*{title}*" not in readme or f"*{title}*" not in (ROOT / "THIRD_PARTY.md").read_text():
            problems.append(f"missing full italicized research title: {title}")
    for path in docs:
        for target in markdown_targets(path):
            if not target.is_file():
                problems.append(f"missing Markdown target: {target.relative_to(ROOT)}")
    for name in ("execution.gif", "analysis.gif", "workbench.gif", "ramviz.gif", "workbench.png"):
        path = ROOT / "docs/assets" / name
        if not asset_valid(path):
            problems.append(f"missing, malformed, or oversized asset: {path.relative_to(ROOT)}")
    for pin in PINS.values():
        if pin not in (ROOT / "THIRD_PARTY.md").read_text():
            problems.append(f"missing third-party pin: {pin}")
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    for pattern in ("/external/", "/runs/", "/.venv/", "/STYLE.md", "/project-charter-v1.md", "/project-charter-v2.md", "/dramdpnd-design-v0.2.md", "/claude-coarchitect-report-2026-11-24.md", "!/rules/", "!/rules/*.toml"):
        if pattern not in ignored:
            problems.append(f"missing ignore or allowlist rule: {pattern}")
    license_file = ROOT / "LICENSE"
    if not license_file.is_file() or not license_file.read_text().startswith("MIT License\n\nCopyright (c) 2026 Alp Bolukbasi\n"):
        problems.append("root MIT license or verified copyright holder is missing")
    public = [ROOT / "README.md", ROOT / "THIRD_PARTY.md", ROOT / "CITATION.cff", license_file, ROOT / ".gitignore", *docs, *(ROOT / "bin").glob("*"), *(ROOT / "scripts").glob("*.py"), *(ROOT / "scripts").glob("*.sh"), *(ROOT / "scripts").glob("*.html"), *(ROOT / "scripts").glob("*.cjs"), *(ROOT / "tests").glob("*.py"), *(ROOT / "demos").glob("*.tape"), *(ROOT / "content").glob("*.toml"), *(ROOT / "tests/fixtures").rglob("*.json"), ROOT / "docs/dramdpnd.1", *(ROOT / "workbench").glob("*.*"), *(ROOT / "workbench/src").rglob("*.*"), *(ROOT / "workbench/test").glob("*"), *(ROOT / "workbench/bundle").glob("*")]
    for path in (item for item in public if item.is_file()):
        if ("/" + "Users/") in path.read_text() or ("/home/" + "alp") in path.read_text():
            problems.append(f"machine-specific path in public candidate: {path.relative_to(ROOT)}")
    checked, legacy = 0, 0
    for source in discover():
        derived = ROOT / "runs/derived" / source.name
        if not derived.is_dir():
            continue
        for folder in derived.iterdir():
            manifest = folder / "figure_metadata.json"
            if not manifest.is_file():
                continue
            try:
                record = json.loads(manifest.read_text())
                hashes = record.get("file_hashes")
                if not hashes:
                    legacy += 1
                    continue
                _, issue = verified_figures(source, folder)
                if issue:
                    problems.append(f"{folder.relative_to(ROOT)}: {issue}")
                checked += 1
            except (OSError, ValueError, TypeError) as error:
                problems.append(f"figure manifest malformed: {folder.relative_to(ROOT)} ({error})")
    print(f"Figure manifests: {checked} checked, {legacy} older records without hashes")
    if args.integration:
        failed = []
        tiers["docker"] = tests_by_tier(failed, "--tier", "docker", env=os.environ | {"DRAMDPND_INTEGRATION": "1"})["docker"]
        if failed or tiers["docker"]["skipped"] or not tiers["docker"]["executed"]:
            problems.append("Docker integration failed or skipped; see test output")
    else:
        print("Docker integration: NOT_TESTED (use --integration)")
    if args.frontend:
        from check_frontend import check
        problems += check(tiers=tiers)
    else:
        print("Frontend tests: NOT_TESTED (use --frontend)")
    if args.demos:
        run(ROOT / "scripts/render_demos.sh")
        for name in ("execution.gif", "analysis.gif", "workbench.gif", "ramviz.gif"):
            if not asset_valid(ROOT / "docs/assets" / name):
                problems.append(f"regenerated demo failed validation: {name}")
    else:
        print("Demonstration regeneration: NOT_TESTED (use --demos)")
    if args.maintainer:
        problems += [f"--maintainer needs the whole {name} tier: executed {tiers[name]['executed']}, skipped {tiers[name]['skipped']}" for name in ("evidence", "browser") if tiers[name]["skipped"] or not tiers[name]["executed"]]
    for name, row in tiers.items():
        print(run_tests.line(name, row))
    for problem in problems:
        print("FAIL:", problem, file=sys.stderr)
    print(f"Requested checks: {'FAIL' if problems else 'PASS'}; main Git repository: {'present' if (ROOT / '.git').exists() else 'not initialized'}")
    return 1 if problems else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        print(f"check_release: {error}", file=sys.stderr)
        sys.exit(1)
