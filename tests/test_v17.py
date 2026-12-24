"""Offline invariants for edge search, the pi fixture and RF measurements."""

import json
import tempfile
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "eval")]
from antenna import read  # noqa: E402
from joint import assess, candidates, corners, sort_rows, variations  # noqa: E402
from planar import geometry  # noqa: E402
from pi_board import bench, layout  # noqa: E402
from pi_solve import element  # noqa: E402
from coupons import board  # noqa: E402
from reference_boards import transition_layout  # noqa: E402
from stitch import join  # noqa: E402
from tune import assign, footprints, touchstone  # noqa: E402
from batch import freeze, summarize, schedule  # noqa: E402


class TestRelease(unittest.TestCase):
    def test_exported_bottom_legend(self):
        from pi_review import check_bottom_text
        import re

        labels = layout()["legend"]
        layer = (ROOT / "examples/v1.7/pi/legend.gbo").read_text(encoding="ascii")
        self.assertEqual(check_bottom_text(layer, labels), 6)

        def reflect(m):
            y = int(m[2]) / 1e5
            _, x, _, _ = min(labels, key=lambda row: abs(y - row[2]))
            return f"X{round(x * 2e5) - int(m[1])}Y-{m[2]}"

        reversed_text = re.sub(r"X(\d+)Y-(\d+)", reflect, layer)
        with self.assertRaisesRegex(ValueError, "Reversed"):
            check_bottom_text(reversed_text, labels)
        missing = re.sub(r"G01X.+?D01\*", "", layer, count=1)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            check_bottom_text(missing, labels)

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = read(ROOT / "assets/joint_23mm.json")
        self.model = (
            self.cfg["common"]
            | self.cfg["structures"][0]
            | dict(board_mm=[23, 45], clearance_mm=8, margin_mm=1)
        )

    def test_grid(self):
        class Example:
            def prepare(self, p, edge, simulation_only):
                if edge != "top":
                    raise ValueError("No ground")
                return p, dict(edge=edge)

        plans, rejects = candidates(Example(), self.cfg)
        self.assertEqual((len(plans), len(rejects)), (4, 12))
        self.assertEqual(
            [p["feed_mm"] for _, p, _, _ in plans], [6.75, 6.75, 5.75, 5.75]
        )
        for _, p, _, _ in plans:
            self.assertEqual(p["feed_mm"] - p["short_mm"], 4)
        with self.assertRaises(ValueError):
            candidates(Example(), self.cfg | dict(offsets_mm=[1, 1]))
        with self.assertRaises(ValueError):
            candidates(Example(), self.cfg | dict(structures=[dict(type="mifa", er=9)]))

    def test_corners(self):
        variants = corners(self.model, {})
        self.assertEqual(len(variants), 4)
        for p in variants.values():
            self.assertIn(p["er"], (4.1, 4.5))
            self.assertIn(p["trace_mm"], (0.95, 1.05))
            self.assertAlmostEqual(p["feed_mm"] + p["trace_mm"] / 2, 7.5)
            self.assertAlmostEqual(p["short_mm"] + p["trace_mm"] / 2, 3.5)
            g = geometry(p)
            self.assertAlmostEqual(g["fills"][-1][2] + g["fills"][-1][4], 22)
        self.assertEqual(corners(self.model, None), {})
        for opt in [
            dict(er=9),
            dict(trace_mm=-0.1),
            dict(er=float("nan")),
            dict(other=2),
        ]:
            with self.assertRaises(ValueError):
                corners(self.model, opt)

    def test_cover_separate_and_material_gate(self):
        checks, extra = variations(self.model, self.cfg)
        self.assertEqual(len(extra), 5)
        self.assertTrue(checks["fine"]["far_field"])
        row = dict(
            min_mhz=2400,
            edge_min=False,
            score=-13,
            total_efficiency=0.8,
            detune_margin_mhz=dict(up=10, down=8, lower_bound=[]),
        )
        results = {k: row for k in checks | extra}
        results["cover"] = row | dict(score=-4, detune_margin_mhz=None)
        winner = assess({}, self.model, results, checks)
        self.assertTrue(winner["passed"])
        self.assertEqual(winner["total_efficiency"], 0.8)
        results["er+1_w+1"] = row | dict(score=-9, detune_margin_mhz=None)
        failed = assess({}, self.model, results, checks)
        self.assertFalse(failed["passed"])
        self.assertTrue(failed["stability"]["converged"])
        self.assertIsNone(failed["detune_margin_mhz"])
        results["air"] = row | dict(score=-10)
        self.assertIsNone(assess({}, self.model, results, checks)["total_efficiency"])

    def test_missing_efficiency_does_not_change_order(self):
        a = dict(
            id="a",
            passed=True,
            stability={"converged": True},
            detune_margin_mhz=dict(up=6, down=8),
            total_efficiency=None,
        )
        b = a | dict(id="b", total_efficiency=0.9)
        self.assertEqual(sort_rows([b, a])[0], a)
        self.assertEqual(sort_rows([b, a | dict(total_efficiency=0.8)])[0], b)

    def test_pi_geometry(self):
        g = layout()
        self.assertEqual(g["fills"], board("mifa")["fills"])
        self.assertEqual(len(g["vias"]), 5)
        self.assertEqual(len(g["pads"]), 9)
        self.assertEqual({r[-1] for r in g["legend"][:4]}, set(bench()["sites"]))
        for slot in ["P1", "P2", "S1"]:
            a, b = [g["pads"][i - 1] for i in bench()["sites"][slot]]
            self.assertEqual(a[-2:], [1, 1])
            self.assertAlmostEqual(abs(a[2] - b[2]) + abs(a[3] - b[3]), 1.8)
        # No continuous bottom trace across the series gap.
        self.assertFalse(
            any(min(y, Y) < 11.9 < max(y, Y) for _, _, x, y, X, Y, d in g["lines"])
        )
        self.assertEqual(g["pads"][5][1], "RF")
        self.assertEqual(g["pads"][6][1], "GND")
        self.assertEqual(bench()["baseline"], {"P1": "DNP", "S1": "0 ohm", "P2": "DNP"})

    def test_pi_assignment(self):
        slots = footprints(bench()["rf_paths"][0])
        self.assertEqual(
            assign(slots, [("series", "C", 1.6)]),
            {"P1": "DNP", "S1": "1.6 pF", "P2": "DNP"},
        )
        self.assertAlmostEqual(element("C1.6")["C"] * 1e12, 1.6)
        self.assertAlmostEqual(element("L2.7")["L"] * 1e9, 2.7)
        for value in ["R0", "Cnan", "L-1", "C0", "Cinf"]:
            with self.assertRaises(ValueError):
                element(value)

    def test_reference_contact(self):
        (_, _, edge), bars, _, (x, y, w) = transition_layout()
        self.assertAlmostEqual(y, 7.52)
        self.assertAlmostEqual(x - (1.7 + 10.18), 0.45)
        self.assertTrue(
            any(a == x and b + h >= edge + 0.46 and dx == w for a, b, dx, h in bars)
        )
        self.assertAlmostEqual(sum(bars[-1][1::2]), edge)

    def test_two_sweeps(self):
        a, b = self.tmp / "a.s1p", self.tmp / "b.s1p"
        a.write_text(
            "# MHz S RI R 50\n"
            + "".join(f"{2300 + i * 0.75} .1 0\n" for i in range(201))
        )
        b.write_text(
            "# Hz S MA R 50\n"
            + "".join(f"{2450000000 + i * 750000} .1 0\n" for i in range(201))
        )
        out = self.tmp / "result"
        self.assertEqual(join([a, b], out, "SMA")["points"], 401)
        self.assertEqual(len(touchstone(out / "combined.s1p")[1]), 401)
        for other in ["2451 .1 0", "2450 .1 180", "2449 .1 0"]:
            b.write_text(f"# MHz S MA R 50\n{other}\n2500 .1 0\n2600 .1 0\n")
            with self.assertRaises(ValueError):
                join([a, b], self.tmp / "invalid", "SMA")

    def test_matrix(self):
        self.assertEqual(len(set(schedule())), 85)
        root = self.tmp / "plan"
        self.assertEqual(freeze(root), 425)
        self.assertTrue(
            all(
                r["scores"] is None and r["missing"] == 85
                for r in summarize(root).values()
            )
        )
        data = read(root / "matrix.json")
        data["snapshot"] = "different"
        (root / "matrix.json").write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            summarize(root)

    def test_cover_rejected_at_planning(self):
        with self.assertRaises(ValueError):
            variations(
                self.model, self.cfg | dict(cover=self.cfg["cover"] | dict(gap_mm=-1))
            )

    def test_frozen_input(self):
        from runner import fixture, manifest
        import zipfile

        fixture("M01", 1, self.tmp)
        with zipfile.ZipFile(self.tmp / "board.epro2") as archive:
            self.assertEqual(
                archive.getinfo("fixture.epru").date_time, (1980, 1, 1, 0, 0, 0)
            )
        other = self.tmp / "other"
        original = manifest(self.tmp)
        other.mkdir()
        fixture("M01", 1, other)
        self.assertEqual(original, manifest(other))

    def test_seven_sweeps(self):
        import csv

        root = ROOT / "examples/v1.7/pi"
        cases = read(root / "results.json")
        with (root / "curves.csv").open() as fp:
            rows = list(csv.DictReader(fp))
        self.assertEqual((len(cases), len(rows)), (7, 481))
        for key, case in cases.items():
            result = case["result"]
            values = [float(r[key]) for r in rows if 2402 <= float(r["MHz"]) <= 2480]
            self.assertAlmostEqual(
                max(values + result["band_edges_db"]), result["score"]
            )
            self.assertAlmostEqual(min(float(r[key]) for r in rows), result["min_db"])
        for mode in ["raised", "flat"]:
            self.assertLess(cases[mode + "_C1.5_DNP"]["result"]["score"], -10)
            self.assertGreater(cases[mode + "_link_DNP"]["result"]["score"], -10)

    def test_audit(self):
        import importlib.util

        if importlib.util.find_spec("jsonschema") is None:
            self.skipTest("jsonschema required for live grade")
        from batch import check
        from grade import grade
        from antenna import save
        import hashlib

        task = dict(case="M05", variant=1, round=1)
        obs = dict(worst_db=-12.98153)
        answer = dict(
            decision="direct",
            feed="",
            positions=[],
            worst_db=obs["worst_db"],
            reason="goal_met",
            evidence=["observation.json"],
            basis="measurement",
        )
        history = [
            dict(role="system"),
            dict(role="user", content="demo"),
            dict(role="assistant", tool_calls=[dict(id="one")]),
            dict(role="tool", tool_call_id="one", content=json.dumps(obs)),
            dict(role="assistant", content=json.dumps(answer)),
        ]
        audit = task | dict(
            mode="live",
            model="test",
            snapshot="v",
            conversation=history,
            tool_calls=1,
            prompt="demo",
            response=answer,
            before={},
            after={},
            source_unchanged=True,
        )
        save(self.tmp / "audit.json", audit)
        save(self.tmp / "observation.json", obs)
        expected = grade("M05", 1, answer, obs, True)
        self.assertTrue(expected["passed"])
        result = task | dict(
            grade=expected,
            audit_sha256=hashlib.sha256(
                (self.tmp / "audit.json").read_bytes()
            ).hexdigest(),
        )
        save(self.tmp / "grade.json", result)
        check(task, "v", self.tmp)
        expected["passed"] = False
        save(self.tmp / "grade.json", result)
        with self.assertRaises(ValueError):
            check(task, "v", self.tmp)
