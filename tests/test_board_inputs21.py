"""Native sheet, pin and board identity. Synthetic records only."""

from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board_inputs import parse, pcb_parts, snapshot  # noqa: E402

try:
    from board_schematic import compare, place
except ImportError:
    compare = None
from board_example import create, fixture, pack, record, streams, head  # noqa: E402
from board_ports import catalogue, identify, trace  # noqa: E402


def inspect(files):
    b = next(parse(Path(next(iter(files))), files))
    parts = pcb_parts(b)
    pins = compare(b, parts)
    devices = identify(parts, pins)
    return b, pins, devices, trace(parts, pins, devices)


def from_records(records):
    return inspect({"example.epro2": pack("".join(records[1:]))})


@unittest.skipUnless(compare, "Requires Shapely 2")
class NativeIdentity(unittest.TestCase):
    def test_archive_and_folder(self):
        for name, role in [
            ("ws63", "ground"),
            ("ws63e", "radar_rx"),
            ("esp32-c3", None),
        ]:
            for folder in (False, True):
                board, pins, devices, paths = inspect(fixture(name, folder=folder))
                self.assertFalse(board.notes)
                self.assertFalse([p for p in pins if p["status"] == "review"])
                (chip,) = devices
                self.assertEqual(chip["ports"][0]["terminal"], "U1.1")
                if role:
                    self.assertEqual(chip["ports"][1]["role"], role)
                self.assertEqual(paths[0]["terminal"], "ANT1.1")
                self.assertEqual(paths[0]["protected"], ["C1", "L1", "C2"])
                self.assertEqual(paths[0]["candidates"], ["C3", "L2", "C4"])
                self.assertEqual(len(paths), 2 if name == "ws63e" else 1)
                if len(paths) > 1:
                    self.assertEqual(paths[1]["terminal"], "ANT2.1")
                    self.assertEqual(paths[1]["candidates"], [])
                rf = next(p for p in pins if p["terminal"] == "U1.1")
                self.assertEqual(rf["schematic"]["wires"], ["RFIO-0"])
                self.assertEqual(rf["pad_ids"], ["p1"])
                self.assertEqual(rf["schematic"]["at"], (120, 950))

    def test_faults_withhold_candidates(self):
        for case, reason in [
            ("label", "schematic_disagreement"),
            ("swap", "schematic_disagreement"),
            ("shunts", "shared_shunts_ambiguous"),
            ("missing-sheet", "pin_evidence_conflict"),
        ]:
            b, pins, _, paths = inspect(fixture(case=case))
            self.assertIn(reason, paths[0]["issues"])
            self.assertFalse(paths[0]["candidates"])
            if case == "label":
                r = next(p for p in pins if p["terminal"] == "U1.1")
                self.assertEqual(r["schematic"]["labels"], ["OTHER", "RFIO"])
            if case == "missing-sheet":
                self.assertIn("schematic_missing", b.notes)

    def test_module_and_aliases(self):
        _, _, devices, paths = inspect(fixture("bmh63"))
        self.assertFalse(paths)
        self.assertEqual(devices[0]["kind"], "module")
        variants, _ = catalogue()
        for model in ("ESP32-C3FH4", "ESP32-C3FN4"):
            self.assertEqual(variants[model]["ports"][0]["name"], "LNA_IN")
        for model, expected in (
            ("ESP32-C3-WROOM-02-N4", "module"),
            ("ESP32-C3-MINI-1", "module"),
            ("WS63V100X", "unknown"),
        ):
            records = list(streams())
            records[4] = records[4].replace("WS63V100", model)
            _, _, devices, paths = from_records(records)
            self.assertEqual(devices[0]["kind"], expected)
            self.assertFalse(paths)

    def test_pin_shape_name_and_shared_rx(self):
        for idx, a, b, reason in [
            (2, "QFN40", "QFN32", "package_mismatch"),
            (2, '"value": "RFIO"', '"value": "RFI"', "function_mismatch"),
            (4, "RADAR_RX", "RFIO", "shared_chip_ports"),
        ]:
            rec = list(streams("ws63e"))
            rec[idx] = rec[idx].replace(a, b)
            paths = from_records(rec)[-1]
            self.assertIn(reason, paths[0]["issues"])
            self.assertFalse(paths[0]["candidates"])

    def test_sheet_pairing_never_by_filename(self):
        rec = list(streams())
        rec[1] += (
            head("BOARD", "alien")
            + record("META", "meta", title="Example")
            + head("SCH", "ss")
            + record("META", "meta", board="alien")
        )
        rec[3] = rec[3].replace('"schematic": "sch"', '"schematic": "ss"')
        board, _, _, paths = from_records(rec)
        self.assertIn("schematic_missing", board.notes)
        self.assertFalse(paths[0]["candidates"])
        files = fixture(folder=True)
        f = "radio.eprj3"
        obj = json.loads(files[f])
        obj["profile"]["sheets"]["page"]["schematic_uuid"] = "another"
        files[f] = json.dumps(obj).encode()
        self.assertIn("project_index_conflict", inspect(files)[0].notes)

    def test_interior_crossing_is_no_junction_and_t_is(self):
        for y, matched in [(965, True), (950, False)]:
            rec = list(streams())
            rec[3] += (
                record("WIRE", "cross")
                + record(
                    "LINE",
                    "crossing",
                    startX=130,
                    startY=940,
                    endX=130,
                    endY=y,
                    lineGroup="cross",
                )
                + record("ATTR", "mark", parentId="cross", key="NET", value="GND")
            )
            _, rows, _, paths = from_records(rec)
            pin = next(r for r in rows if r["terminal"] == "U1.1")
            self.assertEqual(pin["status"] == "matched", matched)
            self.assertEqual(bool(paths[0]["candidates"]), matched)

    def test_rotation_and_mirror(self):
        self.assertEqual(
            place(
                dict(x=20, y=15, rotation=90, isMirror=True, yAxisDirection="up"),
                dict(x=10, y=5, yAxisDirection="up"),
            ),
            (15, 5),
        )
        self.assertEqual(place(dict(x=20, y=15, rotation=90), dict(x=10, y=5)), (25, 5))

    def test_snapshot_covers_sheet_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = create(Path(tmp) / "example", "ws63", "clear", folder=True)
            before, files = snapshot(p)
            self.assertEqual(len(files), 3)
            self.assertEqual(inspect(files)[3][0]["terminal"], "ANT1.1")
            sheet = p.parent / "sch/main/P1.esch2"
            sheet.write_bytes(sheet.read_bytes() + b"\n")
            self.assertNotEqual(snapshot(p)[0], before)
            with self.assertRaises(FileExistsError):
                create(p.parent, "ws63", "clear")
