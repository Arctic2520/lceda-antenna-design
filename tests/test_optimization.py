"""Solver-independent tests for adaptive decisions and ideal matching networks."""

import contextlib
import io
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read, verified_case  # noqa: E402
from optimize import domain, search, choose  # noqa: E402
from matching import assess, select, transform, networks, db  # noqa: E402


class Optimize(unittest.TestCase):
    def test_corrupt_archive_input(self):
        from archive_run import checked

        for data in [b"", b"{}\x00", b"  "]:
            self.root.write_bytes(data)
            with self.assertRaises(ValueError):
                checked(self.root)

    def setUp(self):
        self.p = read(ROOT / "assets/sle_23mm_opt.json")
        self.opt = self.p["optimization"]
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "session"
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_tip_and_locks(self):
        p, valid, start, _, _, _ = domain(self.p)
        self.assertEqual(len(valid), 90)
        self.assertTrue(all(p[k] == v for k, v in valid[start].items()))
        for change in valid.values():
            self.assertEqual(
                2 * change["pitch_mm"] * change["folds"] + change["tail_mm"], 14
            )
            self.assertFalse(
                {"board_mm", "feed_mm", "clearance_mm", "port_ohm"} & change.keys()
            )

    def test_rejected(self):
        self.opt["axes"]["folds"].append(3)
        valid = domain(self.p)
        self.assertTrue(valid[3])
        self.assertTrue(all(v["tail_mm"] > 0 for v in valid[1].values()))

    def test_invalid(self):
        for key, values in [
            ("board_mm", [1]),
            ("clearance_mm", [8]),
            ("tail_mm", [8]),
            ("pitch_mm", [3, 2]),
            ("folds", [1, 2.0]),
        ]:
            self.opt["axes"] = {key: values}
            with self.assertRaises(ValueError):
                domain(self.p)

    def test_feedback_changes_neighbour(self):
        prior = [dict(index=(1,), score=-8), dict(index=(3,), score=-11)]
        self.assertEqual(choose([(0,), (4,)], prior)[0], (4,))
        prior[0]["score"] = -12
        self.assertEqual(choose([(0,), (4,)], prior)[0], (0,))

    def test_failed_refinement_resumes(self):
        self.opt.update(min_trials=1, max_trials=5)

        def solver(path, p, status):
            score = -7 if p["folds"] == 1 else -17
            if p["pitch_mm"] == 3 and p["mesh"] > 22:
                score = -9
            return {"score": score}

        out = search(self.p, self.root, solver)
        self.assertEqual(out["trials"], 3)
        self.assertTrue(out["passed"])
        self.assertEqual(
            read(self.root / "selection.json")["parameters"]["pitch_mm"], 2.5
        )

    def test_boundary_blocks_pass_and_limits_trials(self):
        self.opt.update(min_trials=1, max_trials=2)
        out = search(
            self.p,
            self.root,
            lambda path, p, status: {"score": -8 if "air_wavelengths" in p else -16},
        )
        self.assertFalse(out["passed"])
        self.assertEqual(out["trials"], 2)
        with self.assertRaises(FileExistsError):
            search(self.p, self.root)

    def test_solver_exception(self):
        def solver(*args):
            raise RuntimeError("interrupted")

        with self.assertRaises(RuntimeError):
            search(self.p, self.root, solver)
        self.assertFalse((self.root / "selection.json").exists())
        with self.assertRaises(ValueError):
            verified_case(self.root)


class Match(unittest.TestCase):
    def test_series_compensation(self):
        mhz = 2441
        value = 1e12 / (math.tau * mhz * 1e6 * 20)
        self.assertAlmostEqual(
            transform(mhz, 50 + 20j, [("series", "C", value)], [1]), 50
        )
        self.assertAlmostEqual(db(100, 50), -9.542425, places=5)

    def test_l_section_in_both_directions(self):
        # At 1 GHz, 100 ohm in parallel with -j100 gives 50-j50.
        omega = math.tau * 1e9
        net = [("series", "L", 50e9 / omega), ("shunt", "C", 1e12 / (100 * omega))]
        self.assertAlmostEqual(transform(1000, 100, net, [1, 1]), 50)
        self.assertAlmostEqual(transform(1000, 50, net[::-1], [1, 1]), 100)

    def test_bypass_and_tolerance(self):
        self.assertEqual(select([(1000, 50 + 0j)], 50), ())
        with self.assertRaises(ValueError):
            select([(1000, 100)], 50, 1)
        row = assess([(2441, 100)], 50, [("series", "C", 1), ("shunt", "L", 7)], 0.05)[
            0
        ]
        self.assertGreater(row[3], row[2])

    def test_search_matches_exhaustive(self):
        rows = [(2402, 112 + 16j), (2441, 109 + 14j), (2480, 101 + 10j)]
        parts = [("C", 1.2), ("C", 1.5), ("L", 7.5), ("L", 9.1)]

        def objective(net):
            return max(q[3] for q in assess(rows, 50, net, 0.05))

        self.assertAlmostEqual(
            objective(select(rows, 50, parts=parts)),
            min(map(objective, networks(parts))),
        )
