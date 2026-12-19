"""Pure Python regression checks. No EDA session or solver required."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import planar  # noqa: E402
from draw import overlap  # noqa: E402
from nfc import spiral  # noqa: E402


def example(k):
    return json.loads((ROOT / "assets" / (k + ".json")).read_text(encoding="utf8"))


def connected(a, b):
    _, _, x, y, w, h = a
    _, _, u, v, p, q = b
    dx = min(x + w, u + p) - max(x, u)
    dy = min(y + h, v + q) - max(y, v)
    return min(dx, dy) > -1e-7 and max(dx, dy) > 1e-7


def component_count(shapes):
    pool = list(shapes)
    count = 0
    while pool:
        count += 1
        queue = [pool.pop()]
        while queue:
            item = queue.pop()
            for other in pool[:]:
                if connected(item, other):
                    pool.remove(other)
                    queue.append(other)
    return count


class Geometry(unittest.TestCase):
    def test_dc_connectivity(self):
        for k in planar.NAMES:
            with self.subTest(k=k):
                g = planar.geometry(example(k))
                expected = 1 if k in ("ifa", "mifa") else 2
                self.assertEqual(component_count(g["fills"]), expected)
                self.assertEqual(component_count(overlap(g["fills"])), expected)
                self.assertEqual(len({a[1] for a in g["pads"]}), expected)

    def test_no_copper_in_feed_gap(self):
        for k in planar.NAMES:
            g = planar.geometry(example(k))
            _, a, b = g["port"]
            for _, _, x, y, w, h in overlap(g["fills"]):
                self.assertFalse(
                    min(x + w, b[0]) - max(x, a[0]) > 1e-7
                    and min(y + h, b[1]) - max(y, a[1]) > 1e-7
                )

    def test_solver_and_eda_same_copper(self):
        for k in planar.NAMES:
            orig = planar.geometry(example(k))["fills"]
            out = overlap(orig)

            def sample(q, axis):
                limits = sorted(
                    {
                        round(v, 6)
                        for row in q
                        for v in (row[axis], row[axis] + row[axis + 2])
                    }
                )
                return [(a + b) / 2 for a, b in zip(limits, limits[1:])]

            for a in sample(orig + out, 2):
                for b in sample(orig + out, 3):

                    def nets(rows):
                        return {
                            n
                            for _, n, x, y, w, h in rows
                            if x < a < x + w and y < b < y + h
                        }

                    self.assertEqual(nets(orig), nets(out))

    def test_invalid(self):
        p = example("mifa")
        for bad in [
            dict(trace_mm=0),
            dict(depth_mm=9),
            dict(folds=2.1),
            dict(clearance_mm=2),
            dict(pitch_mm=1),
            dict(short_mm=7),
            dict(tail_mm=100),
            dict(tail_mm=float("nan")),
        ]:
            with self.assertRaises(ValueError):
                planar.geometry(p | bad)
        with self.assertRaises(ValueError):
            planar.geometry(example("dipole") | dict(arm_mm=100))

    def test_sle(self):
        p = example("nearlink_sle")
        self.assertEqual(p["band_mhz"], [2402, 2480])
        self.assertEqual(
            len(
                {
                    str(planar.geometry(p | dict(tail_mm=t)))
                    for t in p["scan"]["tail_mm"]
                }
            ),
            3,
        )

    def test_nfc(self):
        p = example("nfc")
        pts, widths = spiral(p)
        self.assertEqual(len(pts), len(widths) + 1)
        self.assertEqual(len(widths), 4 * p["turns"])
        with self.assertRaises(ValueError):
            spiral(p | dict(board_mm=[5, 5]))


if __name__ == "__main__":
    unittest.main()
