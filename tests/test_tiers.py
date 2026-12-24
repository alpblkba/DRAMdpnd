"""The tier of every test (docs/development.md): how a test declares what it needs, and the counts that the release check reports."""

import ast
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_suite_isolation  # noqa: E402,F401  the suite uses a temporary event cache
import run_tests  # noqa: E402


def needs(tier, present=True, missing=""):
    """Declare the tier of a test class or method; without what it needs it is skipped, and the reason starts with the tier."""
    def mark(item):
        item.tier = tier
        return item if present else unittest.skip(f"{tier}: {missing}")(item)
    return mark


class Sample(unittest.TestCase):
    """Run by the test below and never on its own."""

    def passes(self):
        pass

    def fails(self):
        self.fail("invented")

    def fails_in_a_subtest(self):
        for number in range(3):
            with self.subTest(number=number):
                self.assertNotEqual(number, 1)

    @needs("evidence", False, "an invented run is absent")
    def is_skipped(self):
        pass

    @needs("evidence")
    def skips_itself_under_another_tier(self):
        self.skipTest("docker: invented")


@needs("browser")
class SampleClass(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise unittest.SkipTest("browser: invented")

    def first(self):
        pass

    def second(self):
        pass


def run(*tests):
    result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=run_tests.Result).run(unittest.TestSuite(tests))
    return run_tests.count(tests, result)


class Tiers(unittest.TestCase):
    def test_counts_and_status_of_each_tier(self):
        tiers, problems = run(Sample("passes"), Sample("fails"), Sample("fails_in_a_subtest"), Sample("is_skipped"), SampleClass("first"), SampleClass("second"))
        self.assertEqual(problems, [])
        self.assertEqual([[tiers[name][key] for key in ("executed", "passed", "failed", "skipped")] for name in ("portable", "evidence", "browser", "docker")], [[3, 1, 2, 0], [0, 0, 0, 1], [0, 0, 0, 2], [0, 0, 0, 0]])
        lines = {name: run_tests.line(name, row) for name, row in tiers.items()}
        self.assertTrue(lines["portable"].startswith("Tier portable: FAIL (executed 3, passed 1, failed 2, skipped 0)"))
        for name in ("evidence", "browser", "docker"):
            self.assertTrue(lines[name].startswith(f"Tier {name}: NOT_TESTED (executed 0, "), lines[name])
            self.assertIn("not verified: ", lines[name])

    def test_a_skip_that_does_not_name_its_tier_is_a_problem(self):
        _, problems = run(Sample("skips_itself_under_another_tier"))
        self.assertEqual(len(problems), 1)
        self.assertIn("does not start with its tier evidence", problems[0])

    def test_a_partly_skipped_tier_states_what_was_skipped(self):
        row = {"executed": 2, "passed": 2, "failed": 0, "skipped": 1, "reasons": {"evidence: invented": 1}}
        self.assertEqual(run_tests.line("evidence", row), "Tier evidence: PASS (executed 2, passed 2, failed 0, skipped 1); skipped 1: evidence: invented")

    def test_every_skip_in_the_tests_names_the_declared_tier(self):
        """`needs` writes the reason itself; every other skip is found in the source, so it is checked on a machine where it never happens too."""
        for path in sorted((ROOT / "tests").glob("test_*.py")):
            if path == Path(__file__).resolve():
                continue
            for owner in [node for node in ast.parse(path.read_text()).body if isinstance(node, ast.ClassDef)]:
                for item in [owner, *(node for node in owner.body if isinstance(node, ast.FunctionDef))]:
                    tier = declared(item) or declared(owner) or "portable"
                    self.assertIn(tier, run_tests.TIERS, f"{path.name}: {owner.name}")
                    for call in (node for part in (owner.decorator_list if item is owner else [item]) for node in ast.walk(part) if isinstance(node, ast.Call)):
                        name = getattr(call.func, "attr", getattr(call.func, "id", None))
                        self.assertNotIn(name, ("skip", "skipIf", "skipUnless"), f"{path.name}: {owner.name}.{item.name} is skipped without a tier; use needs")
                        if name in ("skipTest", "SkipTest"):
                            self.assertTrue(call.args[0].value.startswith(f"{tier}: "), f"{path.name}: {owner.name}.{item.name}: {call.args[0].value}")


def declared(node):
    return next((call.args[0].value for call in node.decorator_list if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "needs"), None)


if __name__ == "__main__":
    unittest.main()
