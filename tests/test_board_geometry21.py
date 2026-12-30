"""Geometric controls for individual RF fault modes. No EDA or field solver."""

from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_example import fixture  # noqa: E402
from board_inputs import parse, pcb_parts  # noqa: E402
from board_ports import identify, trace  # noqa: E402

try:
    import shapely

    if int(shapely.__version__.split(".")[0]) < 2:
        raise ImportError
    from shapely import box, Polygon
    from board_schematic import compare
    import board_geometry as geo
    from board_return import check, joined
except ImportError:
    shapely = None


def records(case, chip="ws63"):
    board = next(parse(Path("radio.epro2"), fixture(chip, case)))
    parts = pcb_parts(board)
    rows = compare(board, parts)
    return board, parts, trace(parts, rows, identify(parts, rows))


def evaluate(case="clear", chip="ws63", mutate=None, **options):
    board, parts, paths = records(case, chip)
    if mutate:
        mutate(board, parts)
    scene = geo.build(board, parts)
    return scene, check(scene, paths, **options)


@unittest.skipUnless(shapely, "Requires Shapely 2")
class BoardGeometry(unittest.TestCase):
    def test_real_contour_and_layer_resolution(self):
        scene, _ = evaluate()
        self.assertEqual(scene.order, (1, 15, 16, 2))
        self.assertEqual(len(scene.outline.interiors), 1)
        expected = (1200 * 1500 - 160 * 200 - 34 * 160) * 0.0254**2
        self.assertAlmostEqual(scene.outline.area, expected)
        self.assertFalse(scene.issues)
        result = geo.edges(scene, 14, 8, 0.15)
        (fits,) = [e for e in result if e["windows"]]
        self.assertTrue(fits["outline_conflicts"])
        region = Polygon(fits["windows"][0])
        self.assertGreater(region.area, 111.99)
        self.assertTrue(scene.outline.buffer(1e-6).covers(region))
        self.assertFalse(any(region.intersects(f.shape) for f in scene.features))
        blocked, _ = evaluate("keepout")
        result = geo.edges(blocked, 14, 8, 0.15)
        self.assertFalse([e for e in result if e["windows"]])
        edge = next(e for e in result if e["edge"] == fits["edge"])
        self.assertEqual(
            [blocked.features[k].key for k in edge["layers"][16]], ["inner-blocker"]
        )
        self.assertFalse(edge["layers"][1])

    def test_oblique_projection_and_inside_corner(self):
        poly = Polygon([(0, 10), (10, 0), (20, 10), (10, 20)])
        scene = geo.Scene(poly, (1, 2), True)
        for e in geo.edges(scene, 8, 3, 0):
            self.assertTrue(e["windows"])
            self.assertTrue(poly.buffer(1e-6).covers(Polygon(e["windows"][0])))
        self.assertFalse([w for e in geo.edges(scene, 13, 15, 0) for w in e["windows"]])

    def test_unsupported_outline_and_stack(self):
        def row(path):
            return ("POLY", "k", dict(layerId=11, path=path))

        with self.assertRaises(ValueError):
            geo.board_shape([row(["R", 0, 0, 10, 10]), row(["R", 30, 0, 10, 10])])
        with self.assertRaises(ValueError):
            geo.contour([0, 0, "L", 20, 20, 0, 20, 20, 0])
        with self.assertRaises(ValueError):
            geo.contour(["R", 0, 0, 40, 40, 45, 0])

        def incomplete(b, _):
            b.rows[:] = [r for r in b.rows if r[0] != "LAYER_PHYS"]

        s, results = evaluate(mutate=incomplete)
        self.assertFalse(s.verified)
        self.assertFalse(results[0]["passed"])
        self.assertIn("stack_unverified", [x["code"] for x in s.issues])
        self.assertNotIn(
            "fits_geometry", [r["state"] for r in geo.edges(s, 14, 8, 0.15)]
        )

    def test_arc_orientation_round_corners_holes_and_scale(self):
        path = [0, 0, "ARC", 180, 20, 0, "L", 0, 0]
        shape = geo.contour(path, 1)
        self.assertAlmostEqual(shape.area, 50 * math.pi, delta=0.06)
        self.assertGreater(shape.centroid.y, 0)
        arc = geo.contour([0, 0, "ARC", -180, 20, 0, "L", 0, 0], 1)
        self.assertLess(arc.centroid.y, 0)
        rect = geo.contour(["R", 0, 0, 100, 100, 0, 10], 1)
        self.assertAlmostEqual(rect.area, 10000 - 400 + math.pi * 100, delta=0.11)
        pour = geo.poured(
            dict(
                fill=True,
                path=[[0, 0, "L", 10, 0, 10, -10, 0, -10], ["R", 2, -2, 1, 1, 0, 0]],
            )
        )
        self.assertAlmostEqual(pour.area, 99 * 0.254**2)
        self.assertEqual(len(pour.interiors), 1)
        self.assertFalse(joined(box(0, 0, 1, 1), box(1, 1, 2, 2)))

    def test_gerber_center_offset_and_bottom_transform(self):
        pad = dict(
            centerX=29.66,
            centerY=0,
            num="2",
            padAngle=0,
            padOffsetX=-0.005,
            layerId=1,
            defaultPad=dict(padType="RECT", width=31.751, height=34.016),
        )
        placement = dict(
            ref="R1", position=dict(x=295.2756, y=-468.5039, angle=90, layerId=2)
        )
        f = geo.pad_feature(
            geo.Scene(box(0, 0, 23, 45), (1, 2), True), pad, "e7", "ANT", placement
        )
        self.assertEqual(f.layers, (2,))
        self.assertAlmostEqual(f.shape.centroid.x, 7.5, delta=1e-5)
        self.assertAlmostEqual(f.shape.centroid.y, 11.14664, delta=1e-5)
        pad["padOffsetX"] = 1
        with self.assertRaises(ValueError):
            geo.pad_feature(None, pad, "e7", "ANT", placement)


@unittest.skipUnless(shapely, "Requires Shapely 2")
class ReturnPath(unittest.TestCase):
    def test_complete_and_dual_paths(self):
        for variant in ["ws63", "ws63e", "esp32-c3"]:
            scene, rows = evaluate(chip=variant)
            self.assertEqual(len(rows), 2 if variant == "ws63e" else 1)
            self.assertFalse(scene.issues)
            for record in rows:
                self.assertTrue(record["passed"], record["issues"])
                self.assertEqual(record["ground_islands"], 1)
                self.assertTrue(
                    all(
                        s["covered"] and s["reference"] == 15
                        for s in record["reference_spans"]
                    )
                )
        self.assertFalse(evaluate(chip="bmh63")[1])

    def test_split_is_distinct_from_signal_gap(self):
        for case, code in [
            ("gap", "feed_open"),
            ("split", "reference_gap"),
            ("slot", "signal_outside_substrate"),
            ("overlap", "foreign_contact"),
            ("no-return", "ground_not_continuous"),
            ("unfilled", "reference_not_proven"),
        ]:
            s, result = evaluate(case)
            r = result[0]
            self.assertFalse(r["passed"])
            self.assertIn(code, [x["code"] for x in r["issues"]])
            if case == "split":
                self.assertTrue(all(leg["connected"] for leg in r["legs"]))
                spans = [sp for sp in r["reference_spans"] if not sp["covered"]]
                self.assertEqual(len(spans), 1)
                self.assertTrue(spans[0]["gaps"])
                self.assertEqual(s.features[spans[0]["feature"]].key, "RF-3")
            if case == "unfilled":
                self.assertIn("pour_not_built", [i["code"] for i in s.issues])

    def test_ground_plate_visibility_uses_correct_layer(self):
        def swap(board, parts):
            for kind, key, r in board.rows:
                if kind == "FILL":
                    r["layerId"] = 31 - r["layerId"]

        self.assertTrue(evaluate("split", mutate=swap)[1][0]["passed"])

        def other_net(board, parts):
            for k, key, r in board.rows:
                if k == "FILL" and r["layerId"] == 15:
                    r["netName"] = "PGND"

        self.assertFalse(evaluate(mutate=other_net)[1][0]["passed"])

    def test_layer_transition(self):
        ok = evaluate("via")[1][0]
        self.assertTrue(ok["passed"])
        self.assertEqual(len(ok["transitions"]), 2)
        for step in ok["transitions"]:
            self.assertEqual(step["references"], [15, 16])
            self.assertTrue(step["stitches"])
        self.assertIn(
            "return_via_missing",
            [i["code"] for i in evaluate("no-stitch")[1][0]["issues"]],
        )
        scene, signals = evaluate("no-stitch", "esp32-c3")
        v = next(
            s
            for s in signals[0]["transitions"]
            if scene.features[s["feature"]].key == "v2"
        )
        self.assertEqual(v["stitches"], [])
        self.assertEqual(scene.features[v["nearest"]["feature"]].key, "g860")
        self.assertEqual(v["nearest"]["reason"], "outside_radius")
        self.assertAlmostEqual(
            v["nearest"]["distance_mm"], math.hypot(80, 40) * 0.0254, places=5
        )
        self.assertFalse(evaluate("via", stitch_mm=0.2)[1][0]["passed"])
        with self.assertRaises(ValueError):
            evaluate("via", margin=float("nan"))

    def test_equal_xy_different_layers_do_not_short(self):
        def move(board, parts):
            for kind, key, r in board.rows:
                if key == "short":
                    r["layerId"] = 2

        self.assertTrue(evaluate("overlap", mutate=move)[1][0]["passed"])

    def test_component_body_and_footprint_cut_are_not_empty_space(self):
        def append(board, parts):
            lib = board.footprints[parts["ANT1"]["footprint"]]
            lib.extend(
                [
                    (
                        "POLY",
                        "body",
                        dict(layerId=48, path=["R", -950, 400, 1120, 400, 0, 0]),
                    ),
                    (
                        "FILL",
                        "mech",
                        dict(
                            layerId=12, path=["CIRCLE", 20, 270, 7], fillStyle="SOLID"
                        ),
                    ),
                ]
            )

        scene, _ = evaluate(mutate=append)
        part = next(
            f for f in scene.features if f.kind == "COMPONENT" and f.ref == "ANT1"
        )
        self.assertGreater(part.shape.bounds[2] - part.shape.bounds[0], 28)
        hole = next(f for f in scene.features if f.key == "ANT1:mech")
        self.assertEqual(hole.layers, scene.order)
        self.assertEqual(hole.kind, "EXCLUSION")
        self.assertFalse(any(t["windows"] for t in geo.edges(scene, 14, 8, 0.15)))

    def test_unresolved_features_hold_window(self):
        def append(board, parts):
            board.rows.append(("STRING", "copper-label", dict(layerId=2)))
            lib = board.footprints[parts["ANT1"]["footprint"]]
            lib.append(("OTHER", "unrecognised", dict(layerId=1)))

        scene, _ = evaluate(mutate=append)
        self.assertIn("copper_text_unresolved", [i["code"] for i in scene.issues])
        self.assertIn(
            "footprint_geometry_unresolved", [i["code"] for i in scene.issues]
        )
        self.assertNotIn(
            "fits_geometry", [t["state"] for t in geo.edges(scene, 14, 8, 0.15)]
        )

    def test_order_requires_a_single_unbranched_contact_trace(self):
        order = evaluate()[1][0]["matching_order"]
        self.assertEqual(
            [c["ref"] for c in order["contacts"]], ["L1", "C2", "C3", "L2"]
        )

        def branch(board, parts):
            t = next(r for k, i, r in board.rows if i == "RF-3")
            board.rows.append(("LINE", "stub", dict(t, endX=560, endY=-550)))

        _, signals = evaluate(mutate=branch)
        self.assertFalse(signals[0]["passed"])
        self.assertIsNone(signals[0]["matching_order"])
        self.assertIn(
            "matching_order_unverified", [i["code"] for i in signals[0]["issues"]]
        )

    def test_signal_return_and_matching_have_independent_verdicts(self):
        for case, signal, ret, order in [
            ("clear", True, True, "verified"),
            ("reversed", True, True, "conflict"),
            ("split", True, False, "verified"),
            ("gap", False, None, "unverified"),
            ("no-stitch", True, False, "verified"),
        ]:
            d = evaluate(case)[1][0]
            self.assertIs(d["signal_passed"], signal)
            self.assertIs(d["return_passed"], ret)
            self.assertEqual(d["order_status"], order)
            self.assertEqual(d["passed"], case == "clear")
            if case == "reversed":
                checks = d["matching_order"]
                self.assertEqual(checks["expected"], ["L1", "C2", "C3", "L2"])
                self.assertEqual(
                    [c["ref"] for c in checks["contacts"]], ["L1", "C3", "C2", "L2"]
                )
                self.assertFalse(checks["consistent"])

    def test_shunt_ground_cannot_mask_a_missing_chip_ground(self):
        for chip in ("esp32-c3", "ws63e", "ws63"):
            _, records = evaluate("floating-chip", chip=chip)
            for item in records:
                self.assertFalse(item["passed"])
                self.assertIn(
                    "ground_not_continuous", [i["code"] for i in item["issues"]]
                )
