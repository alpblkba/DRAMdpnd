#!/usr/bin/env python3
"""Run the Python tests and count them by tier (docs/development.md). `python3 scripts/run_tests.py --tier portable` runs one tier."""
import argparse
import json
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# What a tier needs, and what stays unverified when its tests do not run.
TIERS = {
    "portable": ("nothing beyond the repository and Python", "the contracts, analyses and command line on invented evidence"),
    "evidence": ("recorded runs and capsules under runs/", "the binding of documents to sealed capsules and native traces, and the analyses on recorded runs"),
    "docker": ("the ARM64 workbench image and --integration", "that the pinned simulators run and record valid evidence"),
    "frontend": ("Node, the locked packages and --frontend", "the renderer's types, its rebuild and its Node tests"),
    "browser": ("the project-local Playwright browser and --frontend", "how the pages behave in a browser"),
}


def tier_of(test):
    """The tier declared on the test's method, else on its class, else portable."""
    return getattr(getattr(test, getattr(test, "_testMethodName", ""), None), "tier", getattr(test, "tier", "portable"))


def tests_in(suite):
    for item in suite:
        yield from tests_in(item) if isinstance(item, unittest.TestSuite) else [item]


class Result(unittest.TextTestResult):
    """Remembers which tests started and failed and why others were skipped. A class that is skipped or fails as a whole is reported by unittest under the name of its setUpClass."""

    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        self.started, self.failed, self.reasons = set(), set(), {}

    def startTest(self, test):
        super().startTest(test)
        self.started.add(test.id())

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.reasons[getattr(test, "test_case", test).id()] = reason

    def addFailure(self, test, error):
        super().addFailure(test, error)
        self.failed.add(test.id())

    def addError(self, test, error):
        super().addError(test, error)
        self.failed.add(test.id())

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.failed.add(test.id())

    def addSubTest(self, test, subtest, error):
        super().addSubTest(test, subtest, error)
        if error is not None:
            self.failed.add(test.id())


def count(tests, result):
    """({tier: counts and skip reasons}, problems). Every test is counted once: executed, or skipped with a reason that starts with its tier."""
    tiers = {name: {"executed": 0, "passed": 0, "failed": 0, "skipped": 0, "reasons": Counter()} for name in TIERS}
    problems, seen = [], set()
    for test in tests:
        name, tier, group = test.id(), tier_of(test), f"setUpClass ({type(test).__module__}.{type(test).__qualname__})"
        if tier not in tiers:
            problems.append(f"{name}: {tier!r} is not a tier")
            continue
        row, reason = tiers[tier], result.reasons.get(name, result.reasons.get(group))
        seen |= {name, group}
        if reason is not None:
            row["skipped"] += 1
            row["reasons"][reason] += 1
            if not reason.startswith(f"{tier}: "):
                problems.append(f"{name}: skipped with a reason that does not start with its tier {tier}: {reason}")
        elif name in result.failed or name not in result.started:
            row["executed"] += name in result.started
            row["failed"] += 1
        else:
            row["executed"] += 1
            row["passed"] += 1
    problems += [f"{name} failed outside a test" for name in sorted(result.failed - seen)]
    return tiers, problems


def line(tier, row):
    """One report line. A tier whose tests did not execute is never shown as passed."""
    status = "FAIL" if row["failed"] else "PASS" if row["executed"] else "NOT_TESTED"
    text = f"Tier {tier}: {status} (executed {row['executed']}, passed {row['passed']}, failed {row['failed']}, skipped {row['skipped']})"
    if status == "NOT_TESTED":
        return f"{text}; needs {TIERS[tier][0]}; not verified: {TIERS[tier][1]}"
    return text + "".join(f"; skipped {number}: {reason}" for reason, number in sorted(row["reasons"].items()))


def main():
    parser = argparse.ArgumentParser(description="Run the Python tests and count them by tier")
    parser.add_argument("--tier", action="append", choices=tuple(TIERS), help="run only this tier; repeat for several")
    parser.add_argument("--report", metavar="FILE", help="also write the counts as JSON")
    options = parser.parse_args()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    tests = [test for test in tests_in(suite) if not options.tier or tier_of(test) in options.tier]
    if options.tier:
        suite = unittest.TestSuite(tests)
    result = unittest.TextTestRunner(verbosity=0, resultclass=Result).run(suite)
    tiers, problems = count(tests, result)
    if options.report:
        Path(options.report).write_text(json.dumps({"tiers": tiers, "problems": problems}))
    else:
        print("\n".join([line(name, row) for name, row in tiers.items() if not options.tier or name in options.tier] + [f"FAIL: {problem}" for problem in problems]))
    return 0 if result.wasSuccessful() and not problems else 1


if __name__ == "__main__":
    sys.exit(main())
