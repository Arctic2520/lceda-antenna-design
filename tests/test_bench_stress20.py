"""Use the independent loaded archive as a numerical input, never as a measurement."""

from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import bench_stress  # noqa:E402


class Challenges(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js for viewer replay")
    def test_viewer_reparses_original_inputs_and_checks_digests(self):
        import bench_browser

        with tempfile.TemporaryDirectory() as tmp:
            result = bench_stress.run(Path(tmp) / "web", browser=True)
            self.assertIn("assets/sweep.html", result["inputs"])
            self.assertEqual(result["browser_compared"], 117)
        _, pf, direct, trial = next(bench_stress.references())
        axis, rows = bench_stress.sample(direct, trial, 81)
        clean = {k: bench_stress.encode(k, axis, row, "RI") for k, row in rows.items()}
        facts = bench_stress.conditions(pf)
        _, control = bench_stress.check_result(clean, facts)
        batch = bench_browser.BrowserBatch(clean, facts)
        batch.add("changed", control)
        batch.base["A1"] = "! Unexpected extra header\n" + batch.base["A1"]
        with self.assertRaisesRegex(ValueError, "sha256"):
            batch.compare()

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
