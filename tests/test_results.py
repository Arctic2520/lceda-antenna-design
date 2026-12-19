"""Ensure modified parameters are not paired with earlier sweep data."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import fingerprint, save, verified_case  # noqa: E402
from planar import geometry  # noqa: E402
from compare import graph  # noqa: E402


class Validation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.case = Path(tmp.name)
        self.p = json.loads((ROOT / "assets/ifa.json").read_text())
        save(self.case / "input.json", self.p)
        save(self.case / "geometry.json", geometry(self.p))
        save(self.case / "result.json", {"score": -9.0})
        (self.case / "sweep.csv").write_text(
            "MHz,S11_dB,R_ohm,X_ohm\n2402,-9,20,0\n2441,-10,21,0\n2480,-12,28,0\n"
        )

    def test_check_digest(self):
        save(self.case / "checksums.json", fingerprint(self.case))
        verified_case(self.case)
        save(self.case / "input.json", self.p | {"er": 3.8})
        with self.assertRaises(ValueError):
            verified_case(self.case)

    def test_stale_geometry(self):
        save(self.case / "input.json", self.p | {"tail_mm": 12})
        with self.assertRaises(ValueError):
            verified_case(self.case)

    def test_stale_band(self):
        save(self.case / "input.json", self.p | {"band_mhz": [2440, 2442]})
        with self.assertRaises(ValueError):
            verified_case(self.case)

    def test_narrow_band(self):
        svg = graph([[v, -12] for v in range(2300, 2600)], [2440, 2442])
        self.assertNotIn(">2442.0</text>", svg)
