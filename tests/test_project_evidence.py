"""Replay recorded S11, geometry changes and EDA readbacks on both OSes."""

import csv
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples/v1.3"
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read  # noqa: E402
from draw import verify, overlap  # noqa: E402
from matching import db  # noqa: E402
from planar import geometry  # noqa: E402
from screening import converged  # noqa: E402


class ProjectEvidence(unittest.TestCase):
    def test_sweeps(self):
        for name in ["routed", "replace"]:
            data = read(EX / name / "record.json")
            curves = {}
            with (EX / name / "port.csv").open() as f:
                for r in csv.DictReader(f):
                    z = complex(float(r["R_ohm"]), float(r["X_ohm"]))
                    s = db(z, data["derived"]["port_ohm"])
                    self.assertAlmostEqual(s, float(r["S11_dB"]))
                    curves.setdefault(r["case"], {})[float(r["MHz"])] = s
            opt = data["verification"]
            self.assertEqual(len(curves), opt["solves"])
            for row in data["runs"]:
                band = curves[row["case"]]
                self.assertTrue(converged(row["termination"]))
                self.assertEqual([min(band), max(band)], data["derived"]["band_mhz"])
                self.assertGreaterEqual(len(band), 81)
                self.assertAlmostEqual(max(band.values()), row["score"])
                self.assertEqual(
                    row["input"].get("existing_copper"),
                    data["derived"].get("existing_copper"),
                )
            worst = max(
                max(curves[opt[k]].values()) for k in ("search", "fine", "boundary")
            )
            self.assertAlmostEqual(worst, opt["worst_db"])
            self.assertLessEqual(worst, opt["limit_db"])

    def test_copy_and_native_readback(self):
        for name in ["routed", "replace"]:
            data = read(EX / name / "record.json")
            before, after, diff = data["before"], data["after"], data["diff"]
            self.assertEqual(diff["source_before"], diff["source_after"])
            self.assertNotEqual(diff["pcb_before"], diff["pcb_after"])
            self.assertEqual(set(after) - set(before), set(diff["added"]))
            self.assertEqual(set(before) - set(after), set(diff["removed"]))
            for k in before.keys() & after.keys():
                self.assertEqual(before[k], after[k])
            selected = data["verification"]["fine"]
            p = next(r["input"] for r in data["runs"] if r["case"] == selected)
            g = geometry(p)
            g["fills"] = overlap(g["fills"])
            if name == "routed":
                self.assertFalse(diff["removed"])
                g["lines"] = [["TEST", 2, 4.5, 30, 18.5, 30, 1]]
                g["pads"].extend(
                    [
                        [2, "TEST", 4.5, 30, 1],
                        [2, "TEST", 18.5, 30, 1],
                        [1, "GND", 10.5, 35.5, 1],
                    ]
                )
            else:
                self.assertEqual(len(diff["removed"]), 8)
                self.assertTrue(set(data["plan"]["reuse_pads"]) <= after.keys())
            verify(g, data["readback"])
            self.assertIs(data["readback"]["pass"], True)
            ElementTree.parse(EX / name / "changes.svg")

    def test_crossing(self):
        data = read(EX / "blocked.json")
        self.assertEqual(data["inspection"]["edges"]["top"]["strip_mm"], 3.5)
        self.assertIn("占用", data["blocked"]["reason"])
