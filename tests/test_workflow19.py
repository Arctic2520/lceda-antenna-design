"""Independent time windows and the reproducible, read-only review path."""

import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import save, read  # noqa: E402
from pi_extract import digest  # noqa: E402
from pi_time import FREQ, window, EXTRA as WINDOW_EXTRA  # noqa: E402
from pi_workflow import plan, solve, review, inventory, EXTRA, run_table  # noqa: E402


class Workflow(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = self.base / "previous"
        self.src.mkdir()
        self.out = self.base / "next"

    def test_unique_cases_and_auxiliary_controls(self):
        task = plan()
        cases = [
            k + "/" + job
            for k, group in task["groups"].items()
            for job in group["cases"]
        ]
        self.assertEqual(len(set(cases)), task["solver_runs"])
        self.assertEqual(len(cases), 64)
        self.assertEqual(sum(k.endswith("/holdout") for k in cases), 3)
        self.assertEqual(sum(k.endswith("thirds36/series") for k in cases), 1)
        self.assertEqual(list(WINDOW_EXTRA), EXTRA)
        self.assertFalse(task["measured"])

    def add(self, job, ver="0.37.0"):
        p = self.src / job
        p.mkdir(parents=True)
        log = p / "run.log"
        log.write_text(f"openEMS 64bit -- version v{ver}\n", encoding="utf8")
        save(p / "manifest.json", {"run.log": digest(log)})
        return digest(p / "manifest.json")

    def test_partial_manifests_do_not_authorize_review(self):
        sha = self.add("a24/J1")
        self.assertEqual(inventory(self.src, True), {"a24/J1": sha})
        with patch("pi_extract.run_job") as run:
            with self.assertRaisesRegex(ValueError, "Missing batch"):
                review(self.src, self.out)
            run.assert_not_called()
        self.assertFalse(self.out.exists())
        (self.src / "a24/J1/run.log").write_text("changed", encoding="utf8")
        with patch("pi_extract.run_job") as run:
            with self.assertRaisesRegex(ValueError, "Changed raw evidence"):
                solve(self.out, source=self.src)
            run.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_rejects_mixed_or_unknown_inputs_and_protects_outputs(self):
        self.add("a24/J1")
        self.add("a30/J1", "0.36.0")
        with self.assertRaises(ValueError):
            inventory(self.src, True)
        for out in (self.src, self.src / "inside", self.base):
            with self.assertRaises(ValueError):
                solve(out, source=self.src)
        self.assertFalse((self.src / "inside").exists())

    def test_field_timing_requires_consistent_log(self):
        d = self.src / "h24/holdout"
        sha = self.add("h24/holdout")
        save(d / "probe.json", {"grid": [5, 6, 7]})
        header = (
            "RunFDTD: end-criteria of -80.00dB reached after 500 timesteps (-82.00dB)\n"
        )
        (d / "run.log").write_text(header, encoding="utf8")
        rows = {"h24/holdout": sha}
        self.assertIsNone(
            run_table(self.src, rows, self.base / "no-time.csv")["sum_run_seconds"]
        )
        for cells in (210, 211):
            (d / "run.log").write_text(
                header + f"Time for 500 iterations with {cells}.00 cells : 2.45 sec",
                encoding="utf8",
            )
            if cells == 210:
                result = run_table(self.src, rows, self.base / "log.csv")
                self.assertEqual(result["sum_run_seconds"], 2.45)
                self.assertEqual(result["maximum_cells"], 210)
            else:
                with self.assertRaisesRegex(ValueError, "disagrees"):
                    run_table(self.src, rows, self.base / "wrong.csv")

    def test_inventory_binds_group_to_case(self):
        sha = self.add("h24/holdout")
        save(self.src / "h24/batch.json", {"runs": {"holdout": sha}})
        self.assertEqual(inventory(self.src, True), {"h24/holdout": sha})
        save(self.src / "inventory.json", {"manifests": {}})
        with self.assertRaisesRegex(ValueError, "manifest list"):
            inventory(self.src, True)
        save(self.src / "h24/batch.json", {"runs": {"other": sha}})
        with self.assertRaisesRegex(ValueError, "batch contents"):
            inventory(self.src, True)

    def test_full_schedule_without_a_field_solver(self):
        # Test the planner and directory layout only. No fabricated field outputs.
        def network(out, **kwargs):
            out.mkdir(parents=True)

        def control(root, name, *_):
            (root / name).mkdir(parents=True)

        generated = {
            k + "/" + case: "a" * 64
            for k, g in plan()["groups"].items()
            for case in g["cases"]
        }
        with (
            patch("pi_workflow.pi_extract.run", side_effect=network) as run,
            patch("pi_workflow.controls", side_effect=control) as extra,
            patch("pi_workflow.inventory", return_value=generated),
            patch("builtins.print"),
        ):
            self.assertEqual(solve(self.out, 2), {"reused": 0, "solved": 64})
        self.assertEqual((run.call_count, extra.call_count), (9, 9))
        self.assertEqual(read(self.out / "plan.json"), plan())
        self.assertFalse(read(self.out / "inventory.json")["reused"])
        self.assertTrue(all(call.kwargs["jobs"] == 2 for call in run.call_args_list))


class TimeWindow(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(tempfile.TemporaryDirectory()))
        traces = self.parent / "solver"
        traces.mkdir()
        self.raw = traces
        self.source = self.parent / "comparison.csv"
        self.n = 41
        self.t = np.arange(self.n) * 3e-11
        dt = 1e-13
        self.u = np.zeros(self.n)
        self.u[0] = 1
        for key, ts, scale in [("u", self.t, 1), ("i", self.t + dt, 0.01)]:
            np.savetxt(traces / key, np.column_stack((ts, self.u * scale)))
        self.plan = {"J1": {k: [dict(weight=1, file=k)] for k in ("u", "i")}}
        save(self.parent / "quadrature.json", self.plan)
        z = 0.5 * np.exp(-2j * np.pi * FREQ * dt)
        g = (1 - z) / (1 + z)
        with self.source.open("w", encoding="ascii", newline="") as fh:
            dst = csv.writer(fh)
            dst.writerow(["case", "MHz", "fullwave_re", "fullwave_im"])
            dst.writerows(zip(["direct"] * len(FREQ), FREQ / 1e6, g.real, g.imag))

    def test_staggered_clocks_and_complete_waveform(self):
        result = window(self.parent, self.source, "direct")
        self.assertLess(result["full_gamma_error"], 1e-12)
        self.assertEqual(result["removed_5pct"], 3)
        self.assertEqual(result["max_delta_abs_5pct_db"], 0)
        self.u[-1] = 0.01
        np.savetxt(self.raw / "u", np.column_stack((self.t, self.u)))
        with self.assertRaisesRegex(ValueError, "reproduce"):
            window(self.parent, self.source, "direct")

    def test_displaced_clock_or_probe_weight(self):
        np.savetxt(self.raw / "i", np.column_stack((self.t, self.u * 0.01)))
        with self.assertRaisesRegex(ValueError, "clocks"):
            window(self.parent, self.source, "direct")
        self.plan["J1"]["i"][0]["weight"] = 0.5
        save(self.parent / "quadrature.json", self.plan)
        with self.assertRaisesRegex(ValueError, "weights"):
            window(self.parent, self.source, "direct")
