"""Example replay and diagnostic rejection paths without an EM installation."""

import copy
import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read, save  # noqa:E402
from pi_extract import digest, terminals  # noqa:E402
from pi_model import bare_conductors, coords, one_box, verify_probes  # noqa:E402
from pi_replay import replay, solver_metadata  # noqa:E402
from pi_screen import score, state, write_table  # noqa:E402
from pi_dashboard import build  # noqa:E402
from pi_replay import s4p  # noqa:E402
from pi_stability import CONFIRM, GROUPS, available, summarize  # noqa:E402
from setup_windows import install_skill  # noqa:E402

EXAMPLE = ROOT / "examples/v1.9/center-24"


class NumericalEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_center_replay_falls_back(self):
        result = replay(EXAMPLE)
        self.assertEqual(result["method"], "per_assembly_fullwave")
        self.assertFalse(result["gates"]["reciprocal"])
        self.assertFalse(result["gates"]["worst_error"])
        self.assertAlmostEqual(
            result["cases"]["series"]["error_db"], 1.183643, places=5
        )

    def test_residual_decay_and_independence_checks(self):
        file = EXAMPLE.parent / "sheet-base" / "review.json"
        solver_metadata(read(file))
        for path, value in (
            (("checks", "J1", "steps"), True),
            (("checks", "P1", "end_db"), -79.99),
            (("checks", "P2", "max_termination_error_S"), 1e-6),
            (("checks", "input", "relative_fourier_error"), 1e-5),
            (("circuit_check", "series", "max_delta_gamma"), 1e-7),
            (("circuit_check", "output", "max_condition"), float("inf")),
            (("holdout", "batch_sha256"), read(file)["batch_sha256"]),
            (("holdout", "checks", "end_db"), float("nan")),
            (("width_mm",), True),
        ):
            report = read(file)
            target = report
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.assertRaises(ValueError):
                solver_metadata(report)

    def test_replay_detects_stale_inputs_and_forged_verdict(self):
        temp = self.tmp / "traces"
        shutil.copytree(EXAMPLE, temp)
        report = read(temp / "review.json")
        report["method"] = "circuit"
        save(temp / "review.json", report)
        with self.assertRaises(ValueError):
            replay(temp)
        report = read(EXAMPLE / "review.json")
        save(temp / "review.json", report)
        csv = temp / "comparison.csv"
        csv.write_text(csv.read_text().replace("2402.0", "2403.0", 1))
        with self.assertRaisesRegex(ValueError, "Changed numerical"):
            replay(temp)
        report["comparison_sha256"] = digest(csv)
        save(temp / "review.json", report)
        with self.assertRaisesRegex(ValueError, "frequency mismatch"):
            replay(temp)

    def test_study_pairing_and_sensitivity(self):
        # Explicit synthetic reports exercise summary logic, never the vendor reader.
        group = {}
        for k in GROUPS:
            d = read(EXAMPLE / "review.json")
            fine = "fine" in k
            sheet = "sheet" in k
            d.update(
                mesh=30 if fine else 24,
                mesh_sha256=str(fine),
                grid=[112, 116, 71] if fine else [97, 98, 57],
                local_refine=fine,
                method="circuit" if sheet else "per_assembly_fullwave",
                width_mm=0.8 if sheet else 0,
                sampling="face",
                holdout={"error_db": 0.1},
                gates={"reciprocity": True},
            )
            group[k] = d
        self.assertEqual(summarize(group)["use"], "circuit_screening")
        third = copy.deepcopy(group["sheet-fine"])
        third.update(
            mesh=36, grid=[125, 132, 84], mesh_control="thirds", mesh_sha256="third"
        )
        group[CONFIRM] = third
        self.assertEqual(summarize(group)["use"], "circuit_screening")
        third["cases"]["input"]["fullwave_db"] += 1.1
        self.assertEqual(summarize(group)["use"], "per_assembly_fullwave")
        # Two consecutive changes under 1 dB still fail if the span exceeds it.
        group["sheet-fine"]["cases"]["input"]["fullwave_db"] += 0.55
        check = summarize(group)
        self.assertLess(
            check["comparison"]["sheet_confirmation"]["fullwave"]["max_abs_delta_db"],
            1.0,
        )
        self.assertFalse(check["sheet_mesh_within_budget"])
        self.assertEqual(check["mesh_sensitive"], ["input"])
        group["sheet-fine"]["cases"]["input"]["fullwave_db"] += 0.55
        self.assertEqual(summarize(group)["use"], "per_assembly_fullwave")
        third["mesh_sha256"] = group["sheet-fine"]["mesh_sha256"]
        with self.assertRaisesRegex(ValueError, "third mesh"):
            summarize(group)
        group.pop(CONFIRM)
        group["sheet-fine"]["cases"]["input"]["fullwave_pass"] = False
        report = summarize(group)
        self.assertEqual(report["use"], "per_assembly_fullwave")
        self.assertIn("input", report["sensitive_verdicts"])
        group["sheet-fine"]["mesh_sha256"] = "other"
        with self.assertRaises(ValueError):
            summarize(group)

    def test_missing_confirmation_never_downgrades_the_required_grids(self):
        save(self.tmp / "study.json", dict(runs={CONFIRM: {}}))
        with self.assertRaisesRegex(ValueError, "Missing confirmation"):
            available(self.tmp)

    def test_install_has_licenses_and_examples(self):
        dest = self.tmp / "skill"
        install_skill(dest)
        for path in [
            "LICENSE",
            "REUSE.toml",
            "scripts/native_fixture.js",
            "assets/fixture.html",
            "examples/v1.7/pi/fabrication.json",
        ]:
            self.assertTrue((dest / path).is_file(), path)
        self.assertTrue(replay(dest / "examples/v1.9/center-24")["numeric_replay"])

    def test_one_capacitor_and_six_sample_scores(self):
        self.assertEqual(state("P1", 8), {"P1": 0.8, "S1": "link"})
        self.assertEqual(state("P2", 8), {"P2": 0.8, "S1": "link"})
        self.assertEqual(state("S1", 15), {"S1": 1.5})
        for site, value in [("J1", 8), ("S1", 8.5), ("S1", 0), ("P2", 35)]:
            with self.assertRaises(ValueError):
                state(site, value)
        s = s4p(EXAMPLE / "fixture.s4p")
        scores = score([(s, None), (s * 0.98, None)], "S1")
        self.assertEqual(len(scores), 28)
        for a, b in zip(scores, scores[1:]):
            self.assertEqual(a["nominal_db"], b["low_db"])
            self.assertEqual(a["high_db"], b["nominal_db"])
            self.assertEqual(
                a["worst_db"], max(a[k] for k in ("low_db", "nominal_db", "high_db"))
            )
        self.assertEqual(
            [v["nominal_pf"] for v in scores if v["nominal_control"]], [1.5]
        )

    def test_dielectric_and_open_control_replay(self):
        folder = self.tmp / "network"
        shutil.copytree(EXAMPLE.parent / "sheet-base", folder)
        for path in [
            ("cell", "P1", "cell_fF"),
            ("cell", "J1", "cell_uS"),
            ("ideal_open_control", "cases", "direct", "fullwave_db"),
        ]:
            record = read(EXAMPLE.parent / "sheet-base" / "review.json")
            pointer = record
            for field in path[:-1]:
                pointer = pointer[field]
            pointer[path[-1]] = -1
            save(folder / "review.json", record)
            with self.assertRaises(ValueError):
                replay(folder)

    def test_dashboard_keeps_input_evidence_separate(self):
        root = self.tmp / "partial"
        shutil.copytree(EXAMPLE.parent / "sheet-base", root / "sheet-base")
        build(root, self.tmp / "view")
        info = read(self.tmp / "view/verification.json")
        self.assertEqual(info["ideal_cases"], 5)
        self.assertEqual(info["circuit_checks"], {})
        self.assertFalse(info["component_recomputed"])
        with self.assertRaises(ValueError):
            build(root, root / "view")
        self.assertFalse((root / "view").exists())
        with self.assertRaisesRegex(ValueError, "paired study"):
            build(root, self.tmp / "model", model=self.tmp / "unverified.s2p")
        save(root / "study.json", {})
        with self.assertRaisesRegex(ValueError, "paired study"):
            build(root, self.tmp / "partial-aggregate")

    @unittest.skipUnless(importlib.util.find_spec("skrf"), "optional scikit-rf")
    def test_circuit_recheck_and_conditional_screen_positive_control(self):
        # Deliberately duplicate the same network and mock a passed summary.
        # This tests the search path only and produces no engineering evidence.
        root = self.tmp / "test-input"
        for k in GROUPS[:2]:
            shutil.copytree(EXAMPLE.parent / "sheet-base", root / k)
        build(root, self.tmp / "circuit", circuit_check=True)
        info = read(self.tmp / "circuit/verification.json")
        self.assertEqual(info["ideal_cases"], 10)
        self.assertEqual(len(info["circuit_checks"]), 2)
        self.assertTrue(
            all(v["max_delta_gamma"] < 1e-8 for v in info["circuit_checks"].values())
        )
        synthetic = dict(
            sheet_controls_pass=True,
            sheet_mesh_within_budget=True,
            sheet_width_mm=0.8,
            sensitive_verdicts=[],
            mesh_sensitive=[],
            runs={k: dict(batch_sha256="test") for k in GROUPS[:2]},
            use="circuit_screening",
        )
        out = self.tmp / "test-output"
        with patch("pi_screen.replay_study", return_value=synthetic):
            result = write_table(root, out, True)
        self.assertEqual(result["candidates"], 84)
        self.assertEqual(result["circuit_checks"], 18)
        self.assertEqual(result["assignment"], {})
        self.assertLess(result["max_delta_gamma"], 1e-8)
        self.assertEqual(len((out / "ideal.csv").read_text().splitlines()), 85)
        self.assertEqual(
            {row["site"] for row in result["best_per_site"]}, {"P1", "S1", "P2"}
        )

        shutil.copytree(root / "sheet-base", root / CONFIRM)
        synthetic["runs"][CONFIRM] = dict(batch_sha256="test")
        with patch("pi_screen.replay_study", return_value=synthetic):
            checked = write_table(root, self.tmp / "three-mocks", True)
        self.assertEqual(checked["combinations_per_candidate"], 9)
        self.assertEqual(checked["circuit_checks"], 27)
        self.assertEqual(checked["candidates"], 84)
        self.assertEqual(checked["assignment"], {})
        self.assertEqual(checked["best_per_site"], result["best_per_site"])

    def test_serialized_probe_and_primitive(self):
        self.assertEqual(len(bare_conductors()), 39)
        self.assertEqual(terminals(0.6, True)["S1"], terminals(0.8, True)["S1"])
        self.assertNotEqual(terminals(0.6, True)["P1"], terminals(0.8, True)["P1"])
        root = ET.fromstring(
            '<Properties><ProbeBox Type="0" Name="face_P1_u_0" Weight="-1" NormDir="-1"><Primitives><Box><P1 X="8" Y="14" Z="-1"/><P2 X="8.8" Y="14" Z="-1"/></Box></Primitives></ProbeBox></Properties>'
        )
        xml = self.tmp / "model.xml"
        ET.ElementTree(root).write(xml)
        bounds = coords(one_box(root[0]))
        p = {
            "P1": {
                "u": [dict(file="face_P1_u_0", a=list(bounds[:3]), b=list(bounds[3:]))]
            }
        }
        verify_probes(xml, p, terminals(0.8))
        root[0].set("Weight", "1")
        ET.ElementTree(root).write(xml)
        with self.assertRaises(ValueError):
            verify_probes(xml, p, terminals(0.8))
        ET.SubElement(root[0][0], "Box")
        with self.assertRaises(ValueError):
            one_box(root[0])
