"""Rebuild the public 23 mm study from exported traces, without external services."""

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read, save  # noqa:E402
from bench_ledger import capture, demo_source  # noqa:E402
from pi_bench import run as compare_session  # noqa:E402
from pi_dashboard import build, load_data, overview  # noqa:E402
from pi_extract import STATES  # noqa:E402
from pi_part import predictions  # noqa:E402
from pi_replay import load_traces  # noqa:E402
from pi_screen import write_table  # noqa:E402
from pi_stability import CONFIRM, GROUPS, replay_study, sheet_groups  # noqa:E402
from toolkit import execute  # noqa:E402

STUDY = ROOT / "examples/v1.9"


class ArchivedStudy(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_mesh_control_and_reference(self):
        summary = replay_study(STUDY)
        self.assertEqual(set(summary["runs"]), {*GROUPS, CONFIRM})
        self.assertFalse(summary["measured"])
        self.assertFalse(summary["sheet_mesh_within_budget"])
        self.assertEqual(summary["use"], "per_assembly_fullwave")
        self.assertIn("series", summary["mesh_sensitive"])
        self.assertEqual(
            summary["comparison"]["sheet_confirmation"]["fullwave"]["changed_verdicts"],
            ["input"],
        )
        self.assertIn("input", summary["sensitive_verdicts"])
        initial = summary["comparison"]["sheet_refinement"]["fullwave"]
        self.assertAlmostEqual(initial["cases"]["series"]["delta_db"], 4.4512, places=4)
        for grid in ("base", "fine"):
            # Both direct controls use exactly the same copper bridge and mesh.
            wide = load_traces(STUDY / ("sheet-" + grid), [*STATES, "holdout"])
            narrow = load_traces(STUDY / ("narrow-" + grid), STATES)
            np.testing.assert_allclose(
                wide["direct"][1], narrow["direct"][1], rtol=0, atol=1e-9
            )
        out = self.tmp / "screen"
        result = write_table(STUDY, out, True)
        self.assertEqual(result["candidates"], 0)
        self.assertEqual(result["assignment"], {})
        self.assertIn("sheet_mesh_within_budget", result["failed_checks"])
        self.assertFalse((out / "ideal.csv").exists())

    def test_numerical_report_and_component_boundary(self):
        data = load_data(STUDY)
        self.assertEqual(len(data["groups"]), 6)
        self.assertEqual(len(data["refinement"]["cases"]), 10)
        self.assertTrue(data["width_pair"]["width_sensitive"])
        self.assertFalse(data["width_pair"]["mesh_sensitive"])
        self.assertNotIn("sweep", data)
        self.assertFalse(data["verification"]["component_recomputed"])
        self.assertEqual(data["verification"]["ideal_cases"], 27)
        ref = read(STUDY / "study.json")
        scores = predictions(
            ref["component"],
            controls_pass=ref["sheet_controls_pass"],
            groups=sheet_groups(ref["runs"]),
        )
        self.assertEqual(scores, data.get("part"))
        if scores:
            self.assertAlmostEqual(scores["sheet-base"], -16.09942, places=5)
        self.assertEqual(
            overview(data), (STUDY / "overview.svg").read_text(encoding="utf8")
        )
        out = self.tmp / "offline"
        build(STUDY, out)
        html = (out / "index.html").read_text(encoding="utf8")
        self.assertNotIn("@DATA@", html)
        self.assertNotIn("<script src=", html)
        self.assertEqual(read(out / "verification.json")["screen_candidates"], 0)
        r = data["groups"]["sheet-base"]["cases"]["series"]
        for vector, db in [("fullGamma", "fullwave"), ("fastGamma", "circuit")]:
            v = np.asarray(r[vector])
            np.testing.assert_allclose(
                20 * np.log10(np.hypot(v[:, 0], v[:, 1])), r[db], atol=1e-6, rtol=0
            )

    @unittest.skipUnless(importlib.util.find_spec("skrf"), "optional scikit-rf")
    def test_circuit_matches_each_export(self):
        evidence = load_data(STUDY, circuit_check=True)["verification"]
        checks = evidence["circuit_checks"]
        self.assertEqual(sum(d["cases"] for d in checks.values()), 27)
        self.assertLessEqual(max(d["max_delta_gamma"] for d in checks.values()), 1e-8)
        bad = self.tmp / "wrong-part.s2p"
        bad.write_text("# Hz S RI R 50\n", encoding="ascii")
        with self.assertRaises(ValueError):
            build(STUDY, self.tmp / "view", model=bad)
        self.assertFalse((self.tmp / "view").exists())

    def test_unsupported_claim_stops_report(self):
        copy = self.tmp / "bundle"
        shutil.copytree(STUDY, copy)
        status = read(copy / "study.json")
        status.update(sheet_mesh_within_budget=True, use="circuit_screening")
        save(copy / "study.json", status)
        with self.assertRaises(ValueError):
            replay_study(copy)
        with self.assertRaises(ValueError):
            write_table(copy, self.tmp / "attempt")
        self.assertFalse((self.tmp / "attempt").exists())

    def test_agent_never_merges_the_two_model_rankings(self):
        source = ROOT / "examples/v1.7/pi/direct.s1p"
        shutil.copy2(source, self.tmp / "j1.s1p")
        line = execute(self.tmp, "pi_sites", "j1.s1p")
        result = execute(self.tmp, "pi_compare", "j1.s1p")
        self.assertEqual(result["line_reference"], line)
        self.assertEqual(len(line["candidates"]), 3)
        self.assertEqual(result["assignment"], {})
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["use"], "per_assembly_fullwave")
        self.assertIn(CONFIRM, result["four_port"]["grids"])
        self.assertFalse(result["four_port"]["measured"])
        (self.tmp / "j1.s1p").write_text("! sample\n", encoding="ascii")
        with self.assertRaises(ValueError):
            execute(self.tmp, "pi_compare", "j1.s1p")

    def test_synthetic_fixture_rendering_with_explicit_test_doubles(self):
        # Isolate formatting and subtraction. The ledger and result retain synthetic provenance.
        project = ROOT / "assets/session-example.json"
        ledger = self.tmp / "demo"
        meta = capture(demo_source(self.tmp / "source"), project, ledger, demo=True)
        frozen = meta["evidence"][0]["manifest"]["project_sha256"]
        with (
            patch("pi_bench.reason", return_value=None),
            patch("pi_bench.manual_project", return_value="test"),
            patch("pi_bench.snapshot", return_value=frozen),
        ):
            out = self.tmp / "render"
            result = compare_session(ledger, project, out)
        self.assertEqual(result["kind"], "synthetic")
        self.assertFalse(result["automatic_validation"])
        self.assertEqual(result["assignment"], {})
        if result["status"] == "model_blocked":
            self.assertEqual(result["differences"], {})
            return
        self.assertEqual(result["status"], "grid_sensitivity")
        self.assertIn("coarser_source_intervals", result["warnings"])
        self.assertEqual(len(result["differences"]), 3)
        self.assertIn("复核网格", (out / "index.html").read_text(encoding="utf8"))
