"""Explicit solver-restart boundaries, probe geometry and mesh attribution controls."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read, save  # noqa:E402
from pi_extract import JOBS, anchors, digest, gaps, run  # noqa:E402
from pi_network import FREQ  # noqa:E402
from pi_refine import CASES, analyze, grid_check, intervals, check_vertical_grids  # noqa:E402
from pi_terminal import replay_widths  # noqa:E402


class Grid:
    def __init__(self):
        self.axes = []

    def AddLine(self, i, a):
        if len(self.axes) != i:
            raise ValueError("Wrong axis")
        self.axes.append(a)


class Controls(unittest.TestCase):
    def test_isolate_vertical_and_global_changes(self):
        outputs = {}
        for name, (_, fine, variant) in CASES.items():
            axes = [{0.0, 23.0}, {0.0, 45.0}, {-1.0, -0.75, -0.5, -0.25, 0.0}]
            grid = Grid()
            launch = ("z", [7.25, 17.25, -1.8], [7.75, 17.5, -1.0])
            anchors(
                axes,
                grid,
                [23, 45],
                50,
                dict(J1=launch, **gaps(0.8)),
                True,
                fine,
                variant,
            )
            grid_check(grid.axes, name)
            outputs[name] = grid.axes
        check_vertical_grids(outputs)
        for row, i in [("board24", 0), ("launch24", -1)]:
            z = outputs[row][2]
            z[i] += 0.01
            with self.assertRaisesRegex(ValueError, "fixed side"):
                check_vertical_grids(outputs)
            z[i] -= 0.01
        self.assertEqual(outputs["base"][:2], outputs["vertical24"][:2])
        self.assertEqual(outputs["local24"][2], outputs["vertical24"][2])
        with self.assertRaisesRegex(ValueError, "refinement"):
            grid_check(outputs["global36"], "thirds36")
        with self.assertRaisesRegex(ValueError, "refinement"):
            grid_check(outputs["thirds36"], "quarters36")
        self.assertEqual(
            grid_check(outputs["quarters36"], "quarters36")["board_cells"], 16
        )
        for axis in [[1, 3], [1, 2, 3, 3], [1, np.nan, 3]]:
            with self.assertRaises(ValueError):
                intervals(axis, 1, 2)

    def test_fullwave_only_differences(self):
        traces = {k: np.full(len(FREQ), 0.4 + 0j) for k in CASES}
        traces["fine"] *= 0.5
        res = analyze(traces)
        self.assertAlmostEqual(
            res["changes"]["initial_change"]["delta_db"], 20 * np.log10(0.5)
        )
        self.assertAlmostEqual(res["changes"]["next_change"]["max_delta_gamma"], 0.2)
        self.assertTrue(res["cases"]["fine"]["band_pass"])
        traces["base"][1] = 1.1
        with self.assertRaises(ValueError):
            analyze(traces)
        del traces["base"]
        with self.assertRaises(ValueError):
            analyze(traces)

    def test_width_sampling_integrity(self):
        import shutil

        root = ROOT / "examples/v1.9/widths"
        info = replay_widths(root)
        self.assertFalse(info["all_same_verdict"])
        self.assertAlmostEqual(info["sheet_delta_db"], -0.111724, places=5)
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())) / "changed"
        shutil.copytree(root, tmp)
        data = read(tmp / "widths.json")
        data["cases"]["line"]["band_pass"] = True
        save(tmp / "widths.json", data)
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            replay_widths(tmp)


class Resume(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = self.tmp / "source"
        self.dest = self.tmp / "dest"
        self.src.mkdir()

    def fake_job(self, root, case, *_):
        d = root / case
        d.mkdir()
        save(d / "mesh.json", [1, 2, 3])
        (d / "run.log").write_bytes(b"log")
        save(
            d / "manifest.json", {f.name: digest(f) for f in d.iterdir() if f.is_file()}
        )
        return digest(d / "manifest.json")

    def test_reuse_after_unfinished_next_case(self):
        for key in JOBS[:3]:
            self.fake_job(self.src, key)
        partial = self.src / JOBS[3]
        partial.mkdir()
        (partial / "run.log").write_bytes(b"interrupted")
        with (
            patch("pi_review_em.verify_job") as verify,
            patch("pi_review_em.read_version", return_value="v"),
            patch("pi_review_em.copper_signature", return_value=("same",)),
            patch("pi_extract.run_job", side_effect=self.fake_job) as fresh,
        ):
            run(self.dest, resume=self.src)
            self.assertEqual(verify.call_count, 3)
            self.assertEqual(fresh.call_count, 5)
        audit = read(self.dest / "resume.json")
        self.assertEqual(list(audit["reused"]), list(JOBS[:3]))
        self.assertEqual(audit["recomputed"], list(JOBS[3:]))
        self.assertEqual((partial / "run.log").read_bytes(), b"interrupted")
        self.assertEqual((self.dest / JOBS[3] / "run.log").read_bytes(), b"log")

    def test_thirds_keeps_matched_settings(self):
        with patch("pi_extract.run_job", side_effect=self.fake_job) as start:
            for opts in (
                dict(mesh=30, fine=True),
                dict(mesh=36),
                dict(mesh=36, width=0.0, fine=True),
            ):
                with self.assertRaisesRegex(ValueError, "Thirds"):
                    run(self.dest, control="thirds", **opts)
            start.assert_not_called()
            run(self.dest, 36, 0.8, 1, "face", True, True, control="thirds")
            start.assert_called_once_with(
                self.dest, "holdout", 36, 0.8, "face", True, False, "thirds"
            )
            self.assertEqual(read(self.dest / "batch.json")["mesh_control"], "thirds")
            with self.assertRaisesRegex(ValueError, "parameters"):
                run(self.tmp / "new", 36, 0.8, 1, "face", True, True, resume=self.dest)

    def test_never_accept_unverified_partial_evidence(self):
        with patch("pi_extract.run_job") as launch:
            with self.assertRaisesRegex(ValueError, "separate"):
                run(self.src / "sub", resume=self.src)
            with self.assertRaisesRegex(ValueError, "No completed"):
                run(self.dest, resume=self.src)
            self.fake_job(self.src, "J1")
            (self.src / "J1/run.log").write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "Changed"):
                run(self.dest, resume=self.src)
            save(self.src / "batch.json", dict(mesh=30, runs={}))
            with self.assertRaisesRegex(ValueError, "parameters"):
                run(self.dest, resume=self.src)
            launch.assert_not_called()
        self.assertFalse(self.dest.exists())
