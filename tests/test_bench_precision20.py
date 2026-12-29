"""Fixed-decimal, scientific and phase-varying S1P tests around both limits."""

import cmath
import math
from pathlib import Path
import random
import shutil
import tempfile
import unittest

from test_bench_browser20 import case, web
from test_bench_report20 import ABR, prepare, write
import bench_check
from bench_input import capture, EVIDENCE
from bench_precision import PeakInterval, half_step, minimum_excess, polar_radius
from bench_session import digest, distinguish
from tune import parse_touchstone


def exports(folder, fmt, levels, load=None, angles=None):
    raw = prepare(folder, ABR[: len(levels)])
    entries = dict(zip(("A1", "A2", "B1", "B2", "R1", "R2"), levels))
    if load:
        entries.update(L1=load, L2=load)
    for i, (slot, level) in enumerate(entries.items()):
        path = folder / (slot + ".s1p")
        form = "DB" if slot.startswith("L") else fmt
        lines = [f"# MHz S {form} R 50"]
        for k in range(201):
            second = (
                f"{0.001 + i * 0.001:.5f}"
                if form == "RI"
                else f"{i * 0.73 + k * 0.27:.4f}"
            )
            if angles and slot in angles:
                angle = angles[slot]
                second = angle(k) if callable(angle) else angle
            lines.append(f"{2390 + k / 2} {level} {second}")
        path.write_text("\n".join(lines) + "\n", encoding="ascii")
        raw["digests"][slot] = digest(path)
    write(folder / EVIDENCE, raw)
    return capture(folder)


class Precision(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_last_decimal_place_includes_exponent_and_visible_zeroes(self):
        for raw, want in [
            ("-.014", 0.0005),
            ("3.16228E-01", 5e-7),
            ("31.620E-2", 5e-6),
            ("0", 0),
            ("-0", 0),
            ("-.0", 0.05),
            ("-12", 0.5),
            ("1.0E+01", 0.5),
            ("1.000E-990", 0),
        ]:
            self.assertAlmostEqual(half_step(raw), want, delta=1e-14)
        # Different samples can set the upper and lower limits of the peak.
        interval = PeakInterval()
        parse_touchstone(
            "# MHz S DB R 50\n2395 -1 0\n2402 -10.0 0\n2441 -9.992 0\n2480 -20 0\n",
            observe=interval.observe,
        )
        for bound, expected in zip(interval.peak_db(), [-9.9925, -9.95], strict=True):
            self.assertAlmostEqual(bound, expected, delta=1e-12)
        self.assertEqual(half_step("0", angle=True), 0.5)

    def test_enclosure_covers_rounded_sectors_including_phase_wrap_and_nulls(self):
        rng = random.Random(204823)
        for fmt in ("MA", "DB"):
            for _ in range(100):
                value = rng.random() if fmt == "MA" else rng.uniform(-240, -0.01)
                hx = rng.choice([0.5, 0.05, 1e-6, 1e-12])
                hy = rng.choice([0.5, 0.05, 1e-10, 5, 180, 500])
                radius = polar_radius(fmt, value, hx, hy)

                def mag(x):
                    return 10 ** (min(x, 0) / 20) if fmt == "DB" else max(0, min(1, x))

                for _ in range(20):
                    z = cmath.rect(
                        mag(value + rng.uniform(-hx, hx)),
                        math.radians(rng.uniform(-hy, hy)),
                    )
                    self.assertLessEqual(abs(z - mag(value)), radius + 1e-14)

    def test_phase_roundoff_can_hide_motion_and_recovery_changes(self):
        for i, (angles, levels, code) in enumerate(
            [
                (
                    {"A1": "0.00", "A2": lambda k: "23" if k == 103 else "23.01000"},
                    ["0.25000"] * 2,
                    "rounding_phase",
                ),
                (
                    {"A1": "0.00", "A2": "0.01", "R1": "23", "R2": "23.01"},
                    ["0.25000"] * 2 + ["0.195000"] * 2 + ["0.25000"] * 2,
                    "rounding_recovery",
                ),
            ]
        ):
            data = exports(self.home / str(i), "MA", levels, angles=angles)
            summary = data.board.summary
            row = summary["recovery_gamma"] or summary["repeat"][0]
            self.assertLess(row["max_delta_gamma"], 0.10)
            self.assertGreater(row["printed_delta_upper"], 0.10)
            if i == 0:
                self.assertEqual(row["peak_mhz"], 2402)
                self.assertEqual(row["upper_mhz"], 2441.5)
                self.assertGreaterEqual(
                    row["printed_delta_upper"], 0.5 * math.sin(math.radians(23.2 / 2))
                )
            self.assertIn(code, {e["code"] for e in data.decision["issues"]})
            self.assertEqual(data.decision["action"], "retest")
            paths = [
                self.home / str(i) / (key + ".s1p")
                for key in ("A1", "A2", "B1", "B2", "R1", "R2")[: len(levels)]
            ]
            self.assertEqual(bench_check.inspect(paths, "SMA")["next_step"], "review")
            self.assertIsNone(data.decision["candidate"])
        clear = exports(
            self.home / "clear",
            "MA",
            ["0.25000"] * 2,
            angles={"A1": "0.000", "A2": "23.000"},
        )
        self.assertEqual(clear.decision["action"], "keep_link")
        self.assertLess(clear.board.summary["repeat"][0]["printed_delta_upper"], 0.10)

    def test_rounded_exact_boundary_is_not_an_actionable_pass_or_fail(self):
        for i, (fmt, level) in enumerate(
            [
                ("MA", ".316"),
                ("MA", "0.3162"),
                ("MA", ".31623"),
                ("MA", "3.16228E-1"),
                ("MA", ".31622777"),
                ("RI", ".316"),
                ("RI", ".3162"),
            ]
        ):
            with self.subTest(fmt=fmt, level=level):
                result = exports(self.home / str(i), fmt, [level] * 2)
                dec = result.decision
                lo, hi = result.board.summary["sweeps"][0]["printed_bounds_db"]
                self.assertLessEqual(lo, -10)
                self.assertGreaterEqual(hi, -10)
                self.assertIn("rounding", {v["code"] for v in dec["issues"]})
                self.assertEqual(dec["action"], "retest")
                self.assertIsNone(dec["candidate"])

    def test_rounding_can_change_repeat_margin_or_measured_improvement(self):
        tests = [
            ("MA", [".317"] * 2, None, "rounding_margin"),
            ("DB", ["-10.1"] * 2, None, "rounding_margin"),
            ("DB", ["-8.5"] * 2, "-20.01", "rounding_margin"),
            ("DB", ["-8", "-8", "-9", "-9", "-8", "-8"], None, "rounding_change"),
            ("DB", ["-9", "-9", "-8", "-8", "-9", "-9"], None, "rounding_change"),
        ]
        for i, (fmt, levels, load, issue) in enumerate(tests):
            with self.subTest(fmt=fmt, levels=levels, load=load):
                d = exports(self.home / str(i), fmt, levels, load).decision
                self.assertIn(issue, {v["code"] for v in d["issues"]})
                self.assertEqual(d["action"], "retest")
                self.assertIsNone(d["candidate"])
                if len(levels) == 6:
                    self.assertEqual(d["comparison"], "withheld")
                    self.assertLessEqual(d["printed_excess_db"], 0)
        for index, (number, expected) in enumerate(
            [("0.310", "keep_link"), ("0.350", "try_series")]
        ):
            d = exports(self.home / ("ok" + str(index)), "MA", [number] * 2).decision
            self.assertEqual(d["action"], expected)

    def test_corner_minimum_also_bounds_interior_perturbations(self):
        rng = random.Random(38119)
        for direction in (-1, 1):
            for _ in range(25):
                limits = []
                for i in range(6):
                    value = rng.uniform(-14, -6)
                    limits.append([value, value + rng.uniform(0, 1)])
                floor = minimum_excess(
                    [{"printed_bounds_db": row} for row in limits], direction, 2
                )
                for _ in range(64):
                    values = [rng.uniform(lo, hi) for lo, hi in limits]
                    obs = distinguish(values[:2], values[2:4], values[4:])
                    margin = direction * obs["improvement_db"] - obs["threshold_db"]
                    self.assertGreaterEqual(margin + 1e-11, floor)

    @unittest.skipUnless(shutil.which("node"), "Node.js for viewer replay")
    def test_browser_agrees_on_rounding_decisions_and_limits(self):
        cases = [
            ("MA", ["0.316"] * 2),
            ("MA", ["0.31623"] * 2),
            ("MA", ["3.16228e-1"] * 2),
            ("RI", ["0.3162"] * 2),
            ("DB", ["-10.1"] * 2),
            ("DB", ["-8", "-8", "-9", "-9", "-8", "-8"]),
            ("DB", ["-8.000", "-8.000", "-9.000", "-9.000", "-8.000", "-8.000"]),
        ]
        jobs, results = [], []
        for i, (fmt, levels) in enumerate(cases):
            folder = self.home / str(i)
            results.append(exports(folder, fmt, levels))
            jobs.append(case(folder, full=True))
        for label, angles, levels in [
            ("phase", {"A1": "0.00", "A2": "23"}, ["0.25000"] * 2),
            (
                "recovery",
                {"A1": "0.00", "A2": "0.01", "R1": "23", "R2": "23.01"},
                ["0.25000"] * 2 + ["0.195000"] * 2 + ["0.25000"] * 2,
            ),
        ]:
            folder = self.home / label
            results.append(exports(folder, "MA", levels, angles=angles))
            jobs.append(case(folder, full=True))
        for raw, viewer in zip(results, web(self.home, jobs), strict=True):
            self.assertNotIn("error", viewer)
            d = viewer["payload"]["decision"]
            self.assertEqual(d["issues"], raw.decision["issues"])
            self.assertEqual(d["action"], raw.decision["action"])
            for a, b in zip(d["groups"], raw.decision["groups"], strict=True):
                self.assertAlmostEqual(
                    a["printed_delta_upper"], b["printed_delta_upper"], delta=1e-11
                )
                self.assertEqual(a["upper_mhz"], b["upper_mhz"])
            for a, b in zip(
                viewer["payload"]["board"]["series"],
                raw.board.summary["sweeps"],
                strict=True,
            ):
                for x, y in zip(
                    a["printed_bounds_db"], b["printed_bounds_db"], strict=True
                ):
                    self.assertAlmostEqual(x, y, delta=1e-10)
