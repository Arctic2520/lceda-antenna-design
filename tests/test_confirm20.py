"""Independent loaded confirmation requires a stable parent study and all nine spectra."""

import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pi_confirm import assess, make_plan, protocol, solve, CORNERS, GRIDS, FALLBACK  # noqa:E402
from pi_extract import CONFIRMATION, JOBS, STATES  # noqa:E402
from pi_screen import state  # noqa:E402


class CheckLoaded(unittest.TestCase):
    def setUp(self):
        self.data = {
            "openems": "example",
            "grids": {g: {"mesh_sha256": g} for g in GRIDS},
            "runs": {g: {"cases": {"direct": {"fullwave_db": -6}}} for g in GRIDS},
        }
        self.pick = {"site": "S1", "nominal_pf": 1.7, "eligible": True}
        self.plan = make_plan("1" * 64, self.data, self.pick)
        self.values = {
            g: {c: dict(fullwave_db=-11.0, circuit_db=-11.3) for c in CORNERS}
            for g in GRIDS
        }

    def test_input_closure_and_three_corners(self):
        self.assertEqual(len(CONFIRMATION), 90)
        self.assertTrue(set(CONFIRMATION).isdisjoint(JOBS))
        self.assertEqual(len(STATES), 4)
        for site in ("P1", "S1", "P2"):
            for n in range(3, 31):
                plan = make_plan(
                    "2" * 64,
                    self.data,
                    self.pick | {"site": site, "nominal_pf": n / 10},
                )
                self.assertEqual(plan["count"], 9)
                for i, key in enumerate(CORNERS, -1):
                    self.assertEqual(plan["assemblies"][key], state(site, n + i))
        self.assertEqual(self.plan["assemblies"]["nominal"], {"S1": 1.7})

    def test_all_nine_or_no_pass(self):
        for g in GRIDS:
            for key in CORNERS:
                values = copy.deepcopy(self.values)
                values[g][key]["fullwave_db"] = -9.99
                bad = assess(self.plan, values)
                self.assertEqual(bad["status"], FALLBACK)
                self.assertIn(f"{g}.{key}.limit", bad["failed_checks"])
                del values[g][key]
                with self.assertRaises(ValueError):
                    assess(self.plan, values)
        self.values["thirds"]["high"]["fullwave_db"] = float("nan")
        with self.assertRaises(ValueError):
            assess(self.plan, self.values)

    def test_exact_boundary_spread_and_baseline(self):
        self.values["thirds"]["low"].update(fullwave_db=-10.0, circuit_db=-11.0)
        good = assess(self.plan, self.values)
        self.assertEqual(good["status"], "ideal_load_confirmed")
        self.assertEqual(good["assignment"], {})
        self.assertFalse(good["component_verified"] or good["measured"])
        self.values["fifths"]["low"]["fullwave_db"] = -11.001
        self.plan["direct_db"]["thirds"] = -10.0
        result = assess(self.plan, self.values)
        self.assertIn("low.spread", result["failed_checks"])
        self.assertIn("thirds.low.baseline", result["failed_checks"])

    def test_no_grid_waiver_via_handwritten_summary(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        out = tmp / "raw"
        source = tmp / "source"
        source.mkdir()
        (source / "screen.json").write_text('{"status":"screened"}', encoding="ascii")
        with patch("pi_confirm.run_job") as fdtd:
            with self.assertRaises((OSError, ValueError)):
                solve(source, out)
            with (
                patch("pi_confirm.study", return_value={"failed_checks": ["spread"]}),
                patch("pi_confirm.screen", return_value=({}, [])),
            ):
                with self.assertRaisesRegex(ValueError, "Grid gate"):
                    protocol(source, independent=True)
            fdtd.assert_not_called()
        self.assertFalse(out.exists())
