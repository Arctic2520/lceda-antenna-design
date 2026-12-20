"""Board-path fixtures, one-port conversions and tuning replay."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from tune import run, window, touchstone, metrics, assign, footprints  # noqa: E402
from product import analyze, render  # noqa: E402
from rf_path import trace  # noqa: E402


def part(ref, *nets):
    return dict(ref=ref, model="", pins={str(i + 1): n for i, n in enumerate(nets)})


def fixture():
    return [
        part("U1", "RF_OUT"),
        part("C1", "RF_OUT", "GND"),
        part("L2", "RF_OUT", "OUT"),
        part("C3", "GND", "OUT"),
        part("ANT1", "OUT"),
    ]


def board():
    rows = [("POLY", "outline", dict(layerId=11, path=["R", 0, 0, 900, 1800, 0, 0]))]
    for i, p in enumerate(fixture()):
        key = str(i)
        rows.extend(
            [
                ("COMPONENT", key, dict(layerId=1, x=i * 100, y=-300)),
                (
                    "ATTR",
                    "d" + key,
                    dict(parentId=key, key="Designator", value=p["ref"]),
                ),
            ]
        )
        for pin, n in p["pins"].items():
            rows.append(("PAD_NET", json.dumps(["PAD_NET", key, pin]), dict(padNet=n)))
    return analyze(rows, {}, 8)


class Paths(unittest.TestCase):
    def test_product(self):
        data = board()
        p = data["rf_paths"][0]
        self.assertEqual((p["topology"], p["terminal"]["ref"]), ("pi", "ANT1"))
        self.assertIn("C1 to ground", render(data))
        self.assertEqual(
            assign(footprints(p), [("series", "L", 2)]),
            {"C1": "DNP", "L2": "2 nH", "C3": "DNP"},
        )

    def test_T(self):
        items = fixture()[2:] + [part("U1", "ANT"), part("L1", "ANT", "RF_OUT")]
        items[1] = part("C3", "RF_OUT", "GND")
        self.assertEqual(trace(items)[0]["topology"], "T")

    def test_L(self):
        self.assertEqual(trace(fixture()[:-2] + fixture()[-1:])[0]["topology"], "L")

    def test_ambiguous(self):
        self.assertEqual(
            trace(fixture() + [part("R9", "OUT", "X")])[0]["status"], "ambiguous"
        )

    def test_open_and_cycle(self):
        self.assertEqual(trace(fixture()[:-1])[0]["status"], "open")
        self.assertIsNone(
            trace(fixture()[:-1] + [part("R5", "OUT", "RF_OUT")])[0]["topology"]
        )

    def test_explicit(self):
        parts = [part("A1", "N12"), part("J1", "N12")]
        self.assertFalse(trace(parts))
        self.assertEqual(trace(parts, "A1.1")[0]["evidence"], "specified pin")
        self.assertFalse(trace([part("U1", "RF_P", "RF_N")]))

    def test_models(self):
        for name in [
            "ESP32-C3",
            "nRF52840",
            "SX1262",
            "CC2652",
            "STM32WB",
            "BL602",
            "WS63",
        ]:
            self.assertTrue(trace([dict(part("A3", "LNA_IN"), model=name)]))


class Sweeps(unittest.TestCase):
    def setUp(self):
        self.d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.d / "load.s1p"
        self.samples()

    def samples(self, fmt="RI", v="0.2 0", ref=50):
        self.file.write_text(
            f"! demo\n# GHz S {fmt} R {ref}\n"
            + "".join(f"{f} {v} ! point\n" for f in [2.39, 2.41, 2.44, 2.47, 2.49]),
            encoding="utf8",
        )

    def test_units_formats(self):
        for fmt, v in [
            ("RI", "0.2 0"),
            ("MA", "0.2 0"),
            ("DB", "-13.979400086720375 0"),
        ]:
            self.samples(fmt, v, 75)
            ref, points = window(self.file, 2402, 2480)
            self.assertEqual(ref, 75)
            self.assertAlmostEqual(points[0][1].real, 112.5)
            self.assertEqual([points[0][0], points[-1][0]], [2402, 2480])

    def test_reject(self):
        for txt in [
            "# Hz S RI R 50\n1 0 0\n1 0 0\n3 0 0",
            "# Hz S RI R 50\n1 nan 0\n2 0 0\n3 0 0",
            "# Hz S RI R 50\n1 1 0\n2 0 0\n3 0 0",
            "# Hz S RI R 50\n1 1 0 0 0",
        ]:
            self.file.write_text(txt)
            with self.assertRaises(ValueError):
                touchstone(self.file)

    def test_incomplete(self):
        with self.assertRaises(ValueError):
            window(self.file, 2300, 2480)

    def test_span(self):
        self.assertEqual(metrics([1, 2, 3, 4], [-13, -11, -7, -12], -10)["span_mhz"], 1)

    def test_overlay(self):
        t = run(
            self.file,
            self.d / "review",
            2402,
            2480,
            "<port>",
            simulation=self.file,
            retest=self.file,
        )
        self.assertEqual(t["minimum_shift_mhz"], 0)
        self.assertIn("retest", t["metrics"])
        self.assertNotIn("<port>", (self.d / "review/report.html").read_text("utf8"))

    def test_link(self):
        path = self.d / "board.json"
        path.write_text(json.dumps(board()))
        with self.assertRaises(ValueError):
            run(self.file, self.d / "stop", 2402, 2480, "test", board=path)
        self.assertFalse((self.d / "stop").exists())
        t = run(
            self.file,
            self.d / "ok",
            2402,
            2480,
            "test",
            "synthetic",
            board=path,
            confirm_load="U1.1",
        )
        self.assertEqual(set(t["assignment"]), {"C1", "L2", "C3"})

    def test_public_measurements(self):
        for label, expected in [("79AF", -12.98153), ("Dart", -4.49837)]:
            f = ROOT / "examples/v1.5" / (label + "-01-2.4ghz.s1p")
            self.assertEqual(len(touchstone(f)[1]), 401)
            t = run(f, self.d / label, 2402, 2480, "Published input")
            self.assertAlmostEqual(t["metrics"]["measurement"]["worst_db"], expected, 4)
            self.assertAlmostEqual(
                t["improvement_db"], 1.798 if label == "79AF" else 0, 3
            )
            if label == "Dart":
                self.assertEqual(t["network"], ())
