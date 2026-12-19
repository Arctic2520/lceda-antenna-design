"""Recheck the published sweeps and saved EDA readbacks without invoking either app."""

import csv
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read  # noqa: E402
from draw import overlap, verify  # noqa: E402
from planar import geometry  # noqa: E402
from screening import converged, plan  # noqa: E402


def table(path):
    with path.open(encoding="utf8") as f:
        return list(csv.DictReader(f))


class RecordedResults(unittest.TestCase):
    def test_sle(self):
        for width, config in [(40, "nearlink_sle"), (23, "sle_23mm")]:
            base = ROOT / "examples/v1.1" / f"{width}mm"
            p = read(ROOT / "assets" / (config + ".json"))
            rows = plan(p, p.pop("scan"))
            expected = {
                r["case"]: r["parameters"] for r in rows if r["status"] == "eligible"
            }
            data = table(base / "sweeps.csv")
            summary = table(base / "compare.csv")
            logs = (base / "termination.txt").read_text().splitlines()
            self.assertEqual(len(logs), len(expected))
            self.assertTrue(all(map(converged, logs)))
            self.assertEqual([r["case"] for r in summary], list(expected))
            lo, hi = p["band_mhz"]
            scores = {}
            for row in summary:
                case = row["case"]
                self.assertEqual(float(row["tail_mm"]), expected[case]["tail_mm"])
                band = {
                    float(v["MHz"]): float(v["S11_dB"])
                    for v in data
                    if v["case"] == case and lo <= float(v["MHz"]) <= hi
                }
                self.assertIn(lo, band)
                self.assertIn(hi, band)
                self.assertAlmostEqual(band[p["target_mhz"]], float(row["target_dB"]))
                scores[case] = max(band.values())
                self.assertAlmostEqual(scores[case], float(row["worst_band_dB"]))
            winner = min(scores, key=scores.get)
            self.assertEqual(expected[winner]["tail_mm"], 8)
            self.assertEqual(scores[winner] <= p["s11_limit_db"], width == 40)
            board = read(base / "readback.json")
            self.assertIs(board["pass"], True)
            copper = geometry(p | expected[winner])
            # The writer overlaps shared edges inside same-net neighbours before mil conversion.
            copper["fills"] = overlap(copper["fills"])
            verify(copper, board)
