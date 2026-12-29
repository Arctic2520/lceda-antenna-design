"""Use the independent loaded archive as a numerical input, never as a measurement."""

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import bench_stress  # noqa:E402


class Challenges(unittest.TestCase):
    def test_reviewed_archives_survive_edge_and_centre_faults(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "checked"
            result = bench_stress.run(target)
            self.assertEqual(len(result["baseline"]), 9)
            self.assertEqual(
                result["defects"], dict(split=27, phase=27, recovery=27, load=27)
            )
            self.assertEqual(result["injected"], 108)
            self.assertTrue(result["synthetic"])
            self.assertFalse(
                result["measured"] or result["assignment"] or result["solver_runs"]
            )
            self.assertFalse(result["failed"])
            with self.assertRaises(FileExistsError):
                bench_stress.run(target)
            with self.assertRaises(ValueError):
                bench_stress.run(target.parent / "wrong", "measurement")


if __name__ == "__main__":
    unittest.main()
