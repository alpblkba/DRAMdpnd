"""Imported by every test module before any test runs, so the suite reads and writes its event cache in a temporary directory, never in runs/event-cache/.
Its own test runs last in `unittest discover` (modules load in name order) and fails if the shared cache changed during the suite."""
import atexit
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import evidence  # noqa: E402

SHARED = ROOT / "runs" / "event-cache"


def snapshot():
    return sorted((path.name, path.stat().st_size, path.stat().st_mtime_ns) for path in SHARED.iterdir()) if SHARED.is_dir() else []


BEFORE = snapshot()
evidence.EVENT_CACHE = Path(tempfile.mkdtemp(prefix="dramdpnd-test-cache-"))
atexit.register(shutil.rmtree, evidence.EVENT_CACHE, True)


class SuiteIsolation(unittest.TestCase):
    def test_shared_event_cache_is_unchanged_by_the_suite(self):
        self.assertNotEqual(evidence.EVENT_CACHE.resolve(), SHARED.resolve())
        self.assertEqual(snapshot(), BEFORE)


if __name__ == "__main__":
    unittest.main()
