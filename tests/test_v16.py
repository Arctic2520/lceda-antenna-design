import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from metrics import loss, margin, combine, convergence  # noqa:E402
from matching import corners  # noqa:E402
from coupons import board  # noqa:E402
from select_antenna import rank  # noqa:E402
from toolkit import execute  # noqa:E402
from outcome import outcome  # noqa:E402
from tune import run  # noqa:E402
from reference_boards import layout  # noqa:E402


class Validation(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_loss(self):
        for s, expected in [
            (-16.56, 0.097),
            (-10, 0.458),
            (-4.5, 1.903),
            (-13, 0.223),
            (-15, 0.140),
        ]:
            self.assertAlmostEqual(loss(s), expected, places=2)
        self.assertIsNone(loss(0))

    def test_margin(self):
        path = self.root / "s.csv"
        path.write_text("MHz,S11_dB\n1,-6\n2,-11\n3,-12\n4,-13\n5,-16\n6,-14\n")
        m = margin(path, [3, 4], -10)
        self.assertEqual(m, dict(up=1, down=2, lower_bound=["down"]))
        self.assertIsNone(margin(path, [1, 4], -10))
        self.assertIsNone(combine([m, None]))
        self.assertEqual(combine([m, m]), m)

    def test_convergence(self):
        a = dict(min_mhz=2400, score=-10, edge_min=False)
        self.assertTrue(convergence([a, a])["converged"])
        for b in [dict(score=-11), dict(min_mhz=2413), dict(edge_min=True)]:
            self.assertFalse(convergence([a, a | b])["converged"])

    def test_absolute(self):
        net = [("series", "C", 1), ("shunt", "C", 2), ("series", "L", 2)]
        self.assertEqual(
            list(corners(net, 0.1, [0.05, 0.1, 0.1]))[1], (0.95, 0.95, 0.95)
        )

    def test_rank(self):
        a = dict(
            type="ifa",
            passed=True,
            worst_db=-20,
            total_efficiency=None,
            detune_margin_mhz=dict(up=5, down=7),
        )
        b = a | dict(type="mifa", worst_db=-12, detune_margin_mhz=dict(up=6, down=6))
        self.assertEqual(rank([a, b], "legacy")[0], a)
        self.assertEqual(rank([a, b], "robust")[0], b)

    def test_coupons(self):
        for name in ("ifa", "mifa", "meander", "load"):
            g = board(name)
            self.assertEqual(len(g["vias"]), 3)
            self.assertEqual(len(g["pads"]), 5 if name == "load" else 3)
            self.assertEqual(
                [p[4:] for p in g["pads"][-3:]], [[1, 1.05], [1.05, 2.2], [1.05, 2.2]]
            )
            if name != "load":
                self.assertEqual(g["vias"][0][0], "ANT" if name == "meander" else "GND")

    def test_reference(self):
        for name in ("AN043", "DN007"):
            data = json.loads(
                (ROOT / "examples/v1.6/golden" / name / "input.json").read_text()
            )
            self.assertEqual(data["bars"], [list(x) for x in layout(name)[1]])

    def test_results(self):
        base = ROOT / "examples/v1.6/solver-check"
        table = json.loads((base / "results.json").read_text())
        for name, cases in table.items():
            for case in ("mur", "pml", "sheet"):
                r = cases[case]
                self.assertEqual(
                    margin(base / name / (case + "-sweep.csv"), [2402, 2480], -10),
                    r["detune_margin_mhz"],
                )
                if case == "sheet":
                    self.assertTrue(
                        0 < r["total_efficiency"] <= r["radiation_efficiency"] <= 1
                    )
                else:
                    self.assertIsNone(r["total_efficiency"])

    def test_tool_scope(self):
        with self.assertRaises(ValueError):
            execute(self.root, "sweep", str(ROOT / "README.md"))
        p = self.root / "sample.s1p"
        p.write_bytes(next((ROOT / "examples/v1.5").glob("79AF*.s1p")).read_bytes())
        with self.assertRaises(ValueError):
            execute(self.root, "tune", p.name)
        self.assertEqual(execute(self.root, "sweep", p.name)["samples"], 401)
        answer = run(
            p, self.root / "test", 2402, 2480, "input", absolute=(0.05, 0.1, 0.1)
        )
        self.assertTrue(answer["optional_candidate"])
        self.assertLess(answer["mismatch_saving_db"], 0.2)

    def test_reviewed_profile(self):
        from rf_path import trace, validate

        expected = json.loads((ROOT / "assets/interface-example.json").read_text())
        parts = [
            dict(
                ref=ref,
                model="DEMO",
                package="DEMO-QFN",
                pins={str(i): net for i, net in enumerate(nets, 1)},
            )
            for ref, nets in {
                "U1": ["RF_OUT"],
                "C1": ["RF_OUT", "GND"],
                "L2": ["RF_OUT", "OUT"],
                "C3": ["OUT", "GND"],
                "ANT1": ["OUT"],
            }.items()
        ]
        paths = trace(parts, expected["source"])
        self.assertTrue(validate(paths, expected)["ok"])
        for key, bad in [
            ("package", "BGA"),
            ("source", "U1.2"),
            ("protected", ["L2"]),
            ("terminal", "J2.1"),
            ("schematic_revision", ""),
            ("positions", []),
        ]:
            self.assertFalse(validate(paths, expected | {key: bad})["ok"])
        self.assertFalse(validate(paths * 2, expected)["ok"])
        self.assertFalse(validate([], expected)["ok"])

    def test_status(self):
        out = self.root / "case"
        with self.assertRaises(SystemExit):
            with outcome(out):
                out.mkdir()
                raise SystemExit(4)
        with outcome(out):
            pass
        self.assertEqual(
            json.loads((out / "status.json").read_text())["status"], "conflict"
        )
