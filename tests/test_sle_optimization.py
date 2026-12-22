"""Replay search decisions and circuit checks from the recorded in-band samples."""

import csv
import sys
import tempfile
import unittest
import contextlib
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/v1.2"
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read  # noqa: E402
from draw import overlap, verify  # noqa: E402
from matching import db, select, assess  # noqa: E402
from optimize import search  # noqa: E402
from planar import geometry  # noqa: E402
from screening import converged  # noqa: E402


class SleOptimization(unittest.TestCase):
    def setUp(self):
        self.config = read(ROOT / "assets/sle_23mm_opt.json")
        self.assertEqual(self.config, read(DATA / "config.json"))
        self.rows = {}
        with (DATA / "impedance.csv").open() as data:
            for r in csv.DictReader(data):
                z = complex(float(r["R_ohm"]), float(r["X_ohm"]))
                self.assertAlmostEqual(
                    db(z, self.config["port_ohm"]), float(r["S11_dB"])
                )
                self.rows.setdefault(r["case"], []).append((float(r["MHz"]), z))
        for data in self.rows.values():
            self.assertEqual([data[0][0], data[-1][0]], self.config["band_mhz"])
            self.assertGreaterEqual(len(data), 81)
        self.out = read(DATA / "optimization.json")

    def test_decisions_and_board(self):
        historic = read(DATA / "history.json")
        self.assertEqual(len(historic), len(self.rows))
        logs = (DATA / "termination.txt").read_text().splitlines()
        self.assertEqual(len(logs), len(historic))
        self.assertTrue(all(map(converged, logs)))
        locked = read(ROOT / "assets/sle_23mm.json")
        for name in (
            "board_mm",
            "clearance_mm",
            "feed_mm",
            "trace_mm",
            "gap_mm",
            "margin_mm",
            "height_mm",
            "er",
            "tan_delta",
            "port_ohm",
            "target_mhz",
            "band_mhz",
            "s11_limit_db",
        ):
            self.assertEqual(self.config[name], locked[name])

        def replay(path, p, status):
            case = path.name
            row = historic[int(case[4:])]
            self.assertEqual(case, row["case"])
            for key, v in (row["parameters"] | row["settings"]).items():
                self.assertEqual(p[key], v)
            score = max(db(z, p["port_ohm"]) for f, z in self.rows[case])
            self.assertAlmostEqual(score, row["score"])
            if case == self.out["fine"]:
                copper = geometry(p)
                copper["fills"] = overlap(copper["fills"])
                board = read(DATA / "readback.json")
                self.assertTrue(board["pass"])
                verify(copper, board)
            return {"score": score}

        with (
            tempfile.TemporaryDirectory() as d,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            out = search(self.config, Path(d) / "run", replay)
        self.assertTrue(out["passed"])
        # Archived replay supplies only in-band scores, without a full sweep minimum.
        from metrics import loss
        self.assertEqual(set(out), set(self.out) | {"stability", "mismatch_loss_db"})
        self.assertFalse(out["stability"]["converged"])
        self.assertAlmostEqual(out["mismatch_loss_db"], loss(self.out["worst_db"]))
        for k in self.out:
            if k == "worst_db":
                self.assertAlmostEqual(out[k], self.out[k])
            else:
                self.assertEqual(out[k], self.out[k])

    def test_network_selection_and_corners(self):
        record = read(DATA / "matching.json")
        z0 = self.config["port_ohm"]
        for label, key in [("original", "baseline"), ("optimized", "search")]:
            group = record[label]
            network = select(self.rows[self.out[key]], z0, record["tolerance"])
            self.assertEqual(list(map(list, network)), group["source_to_load"])
            for phase, expected in group["checks"].items():
                samples = assess(
                    self.rows[self.out[phase]], z0, network, record["tolerance"]
                )
                for i, k in enumerate(["bare_db", "nominal_db", "corner_db"], 1):
                    self.assertAlmostEqual(max(s[i] for s in samples), expected[k])
                with (DATA / (phase + ".csv")).open() as f:
                    saved = [list(map(float, r)) for r in list(csv.reader(f))[1:]]
                    self.assertEqual(len(samples), len(saved))
                    for actual, expected in zip(samples, saved, strict=True):
                        for a, b in zip(actual, expected, strict=True):
                            self.assertAlmostEqual(a, b, places=8)
