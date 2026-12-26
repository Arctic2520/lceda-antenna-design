"""Flat schematic connectivity, WS63E chip identity and module non-regressions."""

import copy
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read  # noqa:E402
from kicad_flat import children, parse, schematic, value  # noqa:E402
from rf_example import example  # noqa:E402
from rf_guard import check_slots, ws63_ports  # noqa:E402
from toolkit import execute, inspect_data  # noqa:E402
from ws63_layout import arc_path, physical, footprints  # noqa:E402
from ws63_board import (  # noqa:E402
    REFERENCE,
    cross_trace,
    extract,
    load_pair,
    review,
)


class PinIdentity(unittest.TestCase):
    def test_ports_are_per_chip_and_never_elected_by_net_name(self):
        gnss = dict(ref="U10", model="GNSS", package=None, pins={"11": "RF_IN"})
        chip = dict(
            ref="U1", model="WS63EV100", package="QFN40", pins={"1": "TX", "40": "RFI"}
        )
        module = dict(chip, ref="U2", model="BMH63", pins={"1": "ANT"})
        self.assertEqual(ws63_ports([gnss]), [])
        radio, other = ws63_ports([gnss, chip, module])
        self.assertEqual((radio["source"], radio["excluded_pin"]), ("U1.1", "U1.40"))
        self.assertIsNone(other["source"])
        self.assertEqual(other["reason"], "module_rf_unverified")
        for bad in (
            dict(chip, package=None),
            dict(chip, model="WS63"),
            dict(chip, pins={"1": "TX", "40": "TX"}),
            dict(chip, pins={"1": "GND"}),
            dict(chip, pins={"1": "/RFI"}),
            dict(chip, pins={"1": "unconnected-(U1-RFIO)"}),
        ):
            self.assertIsNone(ws63_ports([bad])[0]["source"])
        with self.assertRaisesRegex(ValueError, "chip profile"):
            check_slots({"ws63_ports": [other]}, gnss, [], None)

    def test_guarded_review_keeps_path_binding(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "chip"
        board = example("ws63", folder)
        self.assertEqual(board["ws63_ports"][0]["source"], "U1.1")
        self.assertTrue(board["interface_check"]["ok"])
        slots = [("shunt", "C3"), ("series", "L2"), ("shunt", "C4")]
        check_slots(board, board["rf_paths"][0], slots, None)
        [plain] = inspect_data(folder / "synthetic.epro2")
        self.assertFalse(plain["interface_check"]["ok"])
        self.assertTrue(plain["rf_paths"][0]["ws63_candidate"])
        self.assertEqual(plain["rf_paths"][0]["status"], "blocked")

    def test_module_with_another_rf_source_stays_blocked(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "module"
        example("ws63", folder)
        with ZipFile(folder / "synthetic.epro2") as z:
            text = z.read("rf.epcb2").decode()
        profile = read(folder / "profile.json")
        with ZipFile(folder / "module.epro2", "x") as z:
            z.writestr("rf.epcb2", text.replace(profile["model"], "BMH63"))
        [board] = execute(folder, "inspect", "module.epro2")
        self.assertIsNone(board["ws63_ports"][0]["source"])
        self.assertEqual(board["interface_check"]["editable"], [])
        paths = execute(folder, "trace", "module.epro2")[0]
        self.assertTrue(paths)
        self.assertFalse(
            any(p["ws63_candidate"] or p["status"] != "blocked" for p in paths)
        )

    def test_rejected_component_and_via_identified_in_both_interfaces(self):
        area = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for radio, fault, target in (
            ("ws63", "branch", "R9"),
            ("esp32-c3", "keepout", "gnd-via"),
        ):
            folder = area / radio
            board = example(radio, folder, fault)
            check = board["interface_check"]
            via_tool = execute(
                folder, "rf_review", "synthetic.epro2", profile="profile.json"
            )
            self.assertEqual(via_tool["conflicts"], check["conflicts"])
            self.assertEqual(check["blocked_ids"], [target])
            self.assertFalse(check["ok"])
            self.assertEqual(check["editable"], [])
            [item] = check["conflicts"]
            self.assertEqual(target, item["id"])
            if radio == "ws63":
                self.assertEqual(item["net"], "")
                self.assertIn("RF_FILTERED", item["nets"])
                self.assertEqual(item["model"], "R")
            else:
                self.assertEqual(item["net"], "GND")
            page = (folder / "review/board1.html").read_text(encoding="utf8")
            self.assertIn("<b>" + target + "</b>", page)


class FlatDocument(unittest.TestCase):
    def test_crossings_and_junctions(self):
        text = """(kicad_sch
          (lib_symbols (symbol "T:R" (symbol "R_1_1"
             (pin passive line (at 1 0 0) (name "P") (number "1")))))
          (symbol (lib_id "T:R") (at -1 0 0) (property "Reference" "U1"))
          (symbol (lib_id "T:R") (at 1 2 90) (property "Reference" "U2"))
          (wire (pts (xy 0 0) (xy 2 0))) (label "RFIO" (at 2 0 0))
          (wire (pts (xy 1 -1) (xy 1 1))) (global_label "RFI" (at 1 -1 0))
          %s)"""
        _, pins = schematic(parse(text % "", "kicad_sch"))
        self.assertEqual(pins["U1.1"]["labels"], ["RFIO"])
        self.assertEqual(pins["U2.1"]["labels"], ["RFI"])
        _, pins = schematic(parse(text % "(junction (at 1 0))", "kicad_sch"))
        self.assertEqual(pins["U1.1"]["pins"], ["U1.1", "U2.1"])
        with self.assertRaisesRegex(ValueError, "flat"):
            schematic(parse(text % "(sheet)", "kicad_sch"))

    def test_ambiguous_or_damaged_document(self):
        for data in ("", "(x)(x)", "(x))", "(x", '(x "open)', "(())", "(" * 98):
            with self.assertRaises(ValueError):
                parse(data, "x")
        self.assertEqual(
            parse('; note\n(x "(pcb)" "a\\"b")', "x"), ["x", "(pcb)", 'a"b']
        )
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = folder / "other.zip"
        with ZipFile(source, "x") as z:
            z.writestr("../SW63E.kicad_sch", "unused")
        with self.assertRaisesRegex(ValueError, "reference member"):
            review(source)
        self.assertEqual(list(folder.iterdir()), [source])

    def test_arc_respects_middle_point_and_error_limit(self):
        for sign in (1, -1):
            points = arc_path((1, 0), (0, sign), (-1, 0))
            self.assertGreater(max(y * sign for x, y in points), 0.999)
            for p, q in zip(points, points[1:]):
                self.assertLessEqual(
                    1 - math.hypot(p[0] + q[0], p[1] + q[1]) / 2, 0.0005
                )
        with self.assertRaises(ValueError):
            arc_path((0, 0), (1, 1), (2, 2))


@unittest.skipUnless(
    os.environ.get("ANTENNA_WS63_ARCHIVE"), "Optional external WS63E reference"
)
class Reference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = read(REFERENCE)
        cls.raw, cls.drc = load_pair(
            Path(os.environ["ANTENNA_WS63_ARCHIVE"]), None, cls.cfg
        )
        cls.result, _ = extract(cls.raw, cls.cfg, cls.drc)
        cls.pcb = parse(cls.raw["kicad_pcb"].decode("utf-8-sig"), "kicad_pcb")
        cls.fps, cls.pads, cls.nets = footprints(cls.pcb)
        cls.parts, cls.pins = schematic(
            parse(cls.raw["kicad_sch"].decode("utf-8-sig"), "kicad_sch")
        )

    def test_reference_has_distinct_paths_and_no_edit_permission(self):
        d = self.result
        self.assertTrue(d["reference_match"] and d["routes_connected"])
        self.assertEqual([p["source"] for p in d["paths"]], ["U1.1", "U1.40"])
        self.assertEqual(d["protected"], ["C30", "L5", "C29", "C31", "L6", "C32"])
        self.assertEqual(d["editable"], [])
        self.assertEqual(
            (d["board_thickness_mm"], d["documented_thickness_mm"]), (1.6, 0.8)
        )
        self.assertFalse(
            d["draw_allowed"] or d["drc_run"] or d["field_solver_run"] or d["measured"]
        )
        self.assertEqual(sum(d["upstream_drc_errors"].values()), 18)
        self.assertEqual(
            len({r["via_id"] for p in d["paths"] for r in p["returns"]}), 4
        )
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for key, raw in self.raw.items():
            (folder / ("board." + key)).write_bytes(raw)
        result = execute(
            folder, "rf_review", "board.kicad_pcb", profile="board.kicad_sch"
        )
        self.assertTrue(result["paths_verified"])
        self.assertFalse(result["ok"])
        self.assertIsNone(result["upstream_drc_errors"])

    def test_reviewed_typo_is_bound_to_both_original_files(self):
        for key in self.raw:
            changed = dict(self.raw)
            changed[key] += b"\n"
            with self.assertRaisesRegex(ValueError, "alias"):
                extract(changed, self.cfg)

    def test_unexpected_branch_pin_and_uuid_fail(self):
        def check(parts, pins, nets):
            return cross_trace(parts, pins, self.fps, self.pads, nets, "U1.1", "RFIO")

        pins = copy.deepcopy(self.pins)
        pins["U1.1"]["pins"].append("R9.1")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            check(self.parts, pins, self.nets)
        nets = copy.deepcopy(self.nets)
        nets["/RFIO"].add("R9.1")
        with self.assertRaisesRegex(ValueError, "branch"):
            check(self.parts, pins, nets)
        parts = copy.deepcopy(self.parts)
        parts["C30"]["uuid"] = "other"
        with self.assertRaisesRegex(ValueError, "identity"):
            check(parts, self.pins, self.nets)
        pins["U1.1"]["name"] = "RFI"
        with self.assertRaisesRegex(ValueError, "signal"):
            check(self.parts, pins, self.nets)

    def test_disconnected_arc_and_missing_return(self):
        arcs = [n for n in children(self.pcb, "arc") if value(n, "net") == "/RFIO"]
        self.assertEqual(len(arcs), 2)
        for arc in arcs:
            with self.assertRaisesRegex(ValueError, "Disconnected signal copper"):
                physical(
                    [p for p in self.pcb if p is not arc],
                    copy.deepcopy(self.result["paths"]),
                    self.fps,
                    self.pads,
                )
        with self.assertRaisesRegex(ValueError, "GND via"):
            physical(
                [p for p in self.pcb if p[0] != "via"],
                copy.deepcopy(self.result["paths"]),
                self.fps,
                self.pads,
            )
