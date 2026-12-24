"""Readback and negative controls for the isolated native π fixture."""

import importlib.util
import json
import math
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from fixture_copper import check_designators, drilling, inspect_copper, plot  # noqa:E402
from native_fixture import (  # noqa:E402
    NOTES,
    PADS,
    check_created,
    check_project,
    designators,
    fault,
    resync,
    schematic_notes,
)
from pi_board import layout  # noqa:E402
from fixture_view import generate, manual_copper  # noqa:E402
from fixture_compare import compare, local_span, profile, native_plots  # noqa:E402
from product import analyze, library, pad_position  # noqa:E402
from toolkit import inspect_data  # noqa:E402

HAVE_GEOM = importlib.util.find_spec("shapely") is not None


class BoardReads(unittest.TestCase):
    def test_native_notes_match_dnp_baseline(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        sheet = temp / "P1.esch2"
        lines = [
            '{"type":"DOCHEAD"}||{"docType":"SYMBOL"}',
            '{"type":"TEXT"}||{"value":"Fixed symbol"}',
            '{"type":"DOCHEAD"}||{"docType":"SCH_PAGE"}',
        ]
        for y, v, size, bold in NOTES:
            lines.append(
                '{"type":"TEXT"}||'
                + json.dumps(
                    dict(
                        x=430, y=y, value=v, fontSize=size, fontWeight=bold, rotation=0
                    ),
                    ensure_ascii=False,
                )
            )
        sheet.write_text("|\n".join(lines), encoding="utf8")
        schematic_notes(sheet, assign=True)
        schematic_notes(sheet)
        normalized = sheet.read_text("utf8")
        self.assertEqual(normalized.count('"strikeout":false'), 5)
        self.assertFalse(normalized.endswith("|"))
        self.assertTrue(normalized.startswith("|\n".join(lines[:3])))
        for bad in (
            normalized.replace("DNP", "FIT", 1),
            normalized.replace("false", "true", 1),
            normalized.rsplit("|\n", 1)[0],
        ):
            sheet.write_text(bad, encoding="utf8")
            with self.assertRaises(ValueError):
                schematic_notes(sheet)

    def test_designators_preserve_ids_and_verify_reimport(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = tmp / "trial.epcb2"
        ids = {"C1": "a", "C2": "b", "R1": "r"}
        rows = []
        for ref, pid in ids.items():
            attrs = dict(
                parentId=pid,
                key="Designator",
                layerId=4,
                value=ref,
                x=1,
                y=0,
                angle=90,
                origin="LEFT_BOTTOM",
                valueVisible=True,
                keyVisible=False,
                mirror=False,
            )
            rows.append(
                '{"type":"ATTR","id":"' + pid + '1"}||' + json.dumps(attrs) + "|"
            )
        path.write_text("\n".join(rows), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "moved"):
            designators(path, ids)
        designators(path, ids, assign=True)
        designators(path, ids)
        original = path.read_text("utf8")
        for wrong in (
            original.replace('"mirror":false', '"mirror":true', 1),
            original.replace('"C1"', '"C2"'),
            original.split("\n", 1)[1],
        ):
            path.write_text(wrong, encoding="utf8")
            with self.assertRaises(ValueError):
                designators(path, ids, assign=True)
            self.assertEqual(path.read_text("utf8"), wrong)

    def test_sync_recovers_from_snapshot_only_when_closed(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        project = tmp / "project" / "Antenna.eprj3"
        pcb = project.parent / "pcb" / "PCB1.epcb2"
        pcb.parent.mkdir(parents=True)
        project.write_text("{}", encoding="utf8")
        failure = RuntimeError({"code": "REQUEST_TIMEOUT"})
        calls = []

        def run(p, pid, mode):
            calls.append(p)
            self.assertEqual(mode, "resync")
            if p == project:
                pcb.write_text("partial", encoding="utf8")
                raise failure
            return {"pass": True}

        with (
            patch("native_fixture.invoke", side_effect=run),
            patch("native_fixture.cli") as cli,
        ):
            cli.return_value = [dict(status="alive", path=str(project))]
            with self.assertRaisesRegex(RuntimeError, "timed-out"):
                resync(project, "pid", pcb)
            self.assertEqual(calls, [project])
            cli.return_value = []
            pcb.write_text("clean", encoding="utf8")
            result, p, b = resync(project, "pid", pcb)
            self.assertTrue(result["pass"])
            self.assertNotEqual(p, project)
            self.assertEqual(b.read_text(encoding="utf8"), "clean")
            self.assertEqual(pcb.read_text(encoding="utf8"), "partial")
            self.assertEqual(calls, [project, project, p])

    def test_plated_drill_program(self):
        text = (
            ";TYPE=PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C0.30000\n%\nG05\nG90\nT01\n"
        )
        text += "".join(f"X{x}Y{-y}\n" for _, x, y, _, _ in layout()["vias"]) + "M30"
        drilling(text)
        for old, new in [
            ("0.30000", "0.20000"),
            ("PLATED", "NPTH"),
            ("G90", "G91"),
            ("X7.5", "X7.6"),
            ("M30", "X5Y6\nM30"),
        ]:
            with self.assertRaises(ValueError):
                drilling(text.replace(old, new))

    def test_rotation_after_local_mirror(self):
        for side, poses in [
            (1, [(3, 5), (-5, 3), (-3, -5), (5, -3)]),
            (2, [(3, -5), (5, 3), (-3, 5), (-5, -3)]),
        ]:
            for k, (a, b) in enumerate(poses):
                x, y = pad_position(100, -200, side, k * math.pi / 2, 3, 5)
                self.assertAlmostEqual(x, 100 + a)
                self.assertAlmostEqual(y, 200 - b)

    def test_embedded_footprint_scope(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        src = tmp / "test.eprj3"
        src.write_text("{}", encoding="utf8")
        folder = tmp / "pcb"
        folder.mkdir()
        for name, x in [("a", 30), ("b", 60)]:
            rows = [
                ("DOCHEAD", "", dict(docType="FOOTPRINT", uuid="fp")),
                ("META", "m", dict(title="Asymmetric")),
                (
                    "PAD",
                    "p",
                    dict(
                        layerId=1,
                        num="1",
                        centerX=x,
                        centerY=20,
                        defaultPad=dict(padType="RECT", width=12, height=10),
                    ),
                ),
                ("DOCHEAD", "", dict(docType="PCB", uuid=name)),
                ("POLY", "a", dict(layerId=11, path=["R", 100, 50, 1000, 1200, 0, 0])),
                ("COMPONENT", "c", dict(layerId=2, x=250, y=-500, angle=90)),
                ("ATTR", "f", dict(parentId="c", key="Footprint", value="fp")),
                ("ATTR", "d", dict(parentId="c", key="Designator", value="C1")),
                ("PAD_NET", '["PAD_NET","c","1","p"]', dict(padNet="ANT_FEED")),
            ]
            (folder / (name + ".epcb2")).write_text(
                "\n".join(
                    json.dumps(dict(type=t, id=i)) + "||" + json.dumps(v) + "|"
                    for t, i, v in rows
                ),
                encoding="utf8",
            )
        boards = inspect_data(src)
        self.assertEqual(len(boards), 2)
        for data, dx in zip(boards, [30, 60]):
            self.assertEqual(data["unresolved"], 0)
            (p,) = data["pad_centers"]
            self.assertAlmostEqual(p["x_mm"], 170 * 0.0254)
            self.assertAlmostEqual(p["y_mm"], (550 - dx) * 0.0254)
            self.assertEqual(p["net"], "ANT_FEED")
            self.assertEqual(p["layer"], 2)
        obj = dict(uuid="fp", docType="FOOTPRINT")
        with self.assertRaises(ValueError):
            library([(obj, []), (obj, [("PAD", "a", {})])])

    def test_unknown_or_rf_bridge_fails_closed(self):
        for nets, valid in [
            (["RF", "GND"], True),
            (["ANT_FEED", "GND"], True),
            (["GND", "GND"], False),
            (None, False),
            (["A", None], False),
        ]:
            rows = [
                ("POLY", "a", dict(layerId=11, path=["R", 0, 0, 1000, 1200, 0, 0])),
                (
                    "FILL",
                    "t",
                    dict(
                        layerId=1,
                        path=[["R", 40, -90, 50, 30, 0, 0]],
                        isBridgingCopper=True,
                        networkList=nets,
                        fillStyle="SOLID",
                    ),
                ),
            ]
            data = analyze(rows, {}, 8)
            self.assertEqual(data["bridges"][0]["valid"], valid)
            self.assertEqual(
                data["interface_check"],
                dict(ok=False, editable=[], reason="review_copper_bridge t"),
            )

    def test_component_recreated_by_sync(self):
        initial = {"R1": dict(pid="device", unique="u", pkg={"uuid": "pkg"})}
        expected = {"R1": ("u", "pkg")}
        check_created({"created": initial}, expected, {"R1": "device"})
        for data in [{}, {"created": initial}]:
            with self.assertRaises(ValueError):
                check_created(data, expected, {"R1": "replaced"})

    def test_offline_pads_checked_separately(self):
        data = dict(
            size_mm=[23, 45],
            unresolved=0,
            bridges=[dict(id="t", layer=1, networks=["ANT_FEED", "GND"], valid=True)],
            interface_check=dict(
                ok=False, editable=[], reason="review_copper_bridge t"
            ),
            pad_centers=[
                dict(ref=k[:2], pin=k[-1], layer=2, net=n, x_mm=x, y_mm=y)
                for k, (_, n, x, y) in PADS.items()
            ],
        )
        self.assertEqual(check_project(data, "t")["pins"], 6)
        data["pad_centers"][1]["x_mm"] += 0.1
        with self.assertRaises(ValueError):
            check_project(data, "t")

    def test_control_requires_real_contact_with_injected_track(self):
        hit = dict(
            errorType="Safe Spacing",
            layerIds=[2],
            minDistance=0,
            obj1="c2e14",
            obj1Type="SMD Pad",
            obj2="b",
            obj2Type="Track",
        )
        data = {
            "pass": False,
            "pins": {"C2": {"pid": "c2"}},
            "faultId": "b",
            "drc": {"violations": [hit]},
        }
        self.assertTrue(fault(data)["detected"])
        for wrong in [
            dict(obj2="another"),
            dict(obj1="c1e14"),
            dict(layerIds=[1]),
            dict(minDistance=0.1),
        ]:
            data["drc"]["violations"] = [{**hit, **wrong}]
            with self.assertRaises(ValueError):
                fault(data)


@unittest.skipUnless(HAVE_GEOM, "Shapely 2 needed for copper checks")
class Copper(unittest.TestCase):
    def setUp(self):
        from shapely import LineString, Point, box, union_all

        g = layout()
        top = [box(x, -y - h, x + w, -y) for _, _, x, y, w, h in g["fills"]]
        pads = [
            box(x - w / 2, -y - h / 2, x + w / 2, -y + h / 2)
            for _, _, x, y, w, h in g["pads"]
        ]
        vias = [Point(x, -y).buffer(d / 2, quad_segs=48) for _, x, y, _, d in g["vias"]]
        traces = [
            LineString([(x, -y), (a, -b)]).buffer(d / 2, quad_segs=48)
            for _, _, x, y, a, b, d in g["lines"]
        ]
        self.data = dict(
            GTL=union_all(top + vias),
            GBL=union_all(pads + vias + traces),
            GBS=union_all(pads).buffer(0.0508),
            GBP=union_all(pads),
        )

    def test_refuses_unverified_archive_and_existing_guide(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = tmp / "other.zip"
        page = tmp / "preview.html"
        path.write_bytes(b"test")
        with self.assertRaisesRegex(ValueError, "reviewed archive"):
            generate(path, page)
        self.assertFalse(page.exists())
        page.write_text("keep", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "new HTML"):
            generate(path, page)
        self.assertEqual(page.read_text("utf8"), "keep")

    def test_gaps_are_measured_from_separate_layers(self):
        from shapely import box

        expected = profile(self.data, False)
        for v in expected.values():
            self.assertEqual(v["GBL"]["clearance_mm"], 0.8)
            self.assertEqual(v["GBS"]["clearance_mm"], 0.6984)
            self.assertEqual(v["GBP"]["clearance_mm"], 0.8)
        # Off-axis protrusion changes the nearest distance, not the centreline.
        for k in ("GBL", "GBS", "GBP"):
            damaged = {**self.data, k: self.data[k] | box(7.8, -14.65, 8.16, -14.5)}
            with self.assertRaisesRegex(ValueError, k):
                profile(damaged, False)

    def test_notched_stencil_and_short_control(self):
        from shapely import box

        notch = (box(-0.5, -0.5, 0.45, 0.5) - box(0.20, -0.23, 0.5, 0.23)) | box(
            1.15, -0.5, 2, 0.5
        )
        self.assertEqual(local_span(notch, (0, 0), (1.55, 0))["clearance_mm"], 0.70)
        for wrong in (
            notch | box(0.1, -0.14, 1.4, 0.14),
            notch | box(0.8, 0, 0.85, 0.15),
            notch - box(-0.1, -0.1, 0.1, 0.1),
        ):
            with self.assertRaises(ValueError):
                local_span(wrong, (0, 0), (1.55, 0))

    def test_profile_keeps_the_trial_and_prior_outputs_read_only(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        trial = tmp / "trial"
        trial.mkdir()
        page = tmp / "preview.html"
        page.write_bytes(b"keep")
        for path in (page, trial / "preview.html"):
            with self.assertRaisesRegex(ValueError, "new HTML"):
                compare(tmp / "manual.zip", trial, path)
        self.assertEqual(page.read_bytes(), b"keep")
        self.assertFalse((trial / "preview.html").exists())
        item = tmp / "trial/project"
        item.mkdir()
        (item / "Antenna.eprj3").write_bytes(b"test")
        (item / "board.epcb2").write_bytes(b"newer")
        (trial / "verified.json").write_text(
            json.dumps(
                dict(
                    kind="native_bridge",
                    orderable=False,
                    reimported=True,
                    reopened=True,
                    pcb_drc=True,
                    schematic_drc=True,
                    project="project/Antenna.eprj3",
                    sha256={"board.epcb2": "a" * 64},
                )
            ),
            encoding="utf8",
        )
        with self.assertRaisesRegex(ValueError, "Changed native design"):
            native_plots(trial)

    def test_compare_entire_radiator_even_for_small_changes(self):
        from shapely import box

        manual_copper(self.data, layout())
        for k in ("GTL", "GBL"):
            changed = {**self.data, k: self.data[k] | box(0.1, -0.3, 0.2, -0.2)}
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                manual_copper(changed, layout())

    def test_three_separate_legend_rows_with_mask_clearance(self):
        from shapely import box, union_all

        items = [
            box(x, -y - 0.35, x + 0.45, -y + 0.35)
            for y in (9.5, 11.9, 14.3)
            for x in (12.7, 13.5)
        ]
        silk = union_all(items)
        mask = self.data["GBS"]
        self.assertEqual(check_designators(silk, mask), ["C2", "R1", "C1"])
        for wrong, openings in (
            (silk - items[0], mask),
            (silk | box(13, -12, 14, -11.9), mask),
            (silk, mask | items[0]),
            (silk | box(12, -20, 13, -19), mask),
        ):
            with self.assertRaises(ValueError):
                check_designators(wrong, openings)

    def test_uplift_return_vs_local_short(self):
        d = inspect_copper(self.data, False)
        self.assertEqual((d["bare_nets"], d["nets_after_virtual_arm_cut"]), (2, 3))
        self.assertTrue(d["bare_antenna_dc_ground"])
        self.assertTrue(d["j1_isolated_s1_open"])
        self.assertEqual(d["local_gap_mm"], dict(P1=0.8, S1=0.8, P2=0.8))

    def test_bypass_solder_bridge_and_paste_damage(self):
        from shapely import box

        for key, geometry in [
            ("GBL", self.data["GBL"] | box(7.5, -9.6, 9.3, -9.4)),
            ("GBL", self.data["GBL"] | box(7.4, -12.8, 7.6, -11)),
            ("GTL", self.data["GTL"] | box(7.4, -8.1, 7.6, -6.5)),
            ("GBP", self.data["GBP"] - box(6, -16.5, 8, -15)),
            ("GBS", self.data["GBS"] | box(7.5, -14.4, 9.3, -14.2)),
        ]:
            with self.assertRaises(ValueError):
                inspect_copper({**self.data, key: geometry}, False)

    def test_gerber_units_polarity_and_macro(self):
        layer = (
            "%FSLAX45Y45*%\n%MOMM*%\nG75*\n%ADD10R,1X1*%\nG54D10*\nG01X0Y0D03*\nM02*"
        )
        self.assertAlmostEqual(plot(layer).area, 1.0)
        for old, new in [
            ("MOMM", "MOIN"),
            ("G75*", "G75*\n%LPC*%"),
            ("M02*", ""),
            ("10R,1X1", "10Custom,3"),
        ]:
            with self.assertRaises(ValueError):
                plot(layer.replace(old, new))
