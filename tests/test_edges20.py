"""Compare every board-edge view against the original source coordinates."""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from product import SIDES, analyze, audit, pad_position, render  # noqa: E402
from toolkit import execute  # noqa: E402
from pcb_source import mil, rotate_box  # noqa: E402
from pcb_copy import snapshot  # noqa: E402


class EdgeChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "PCB"
        self.source = self.folder / "sample.eprj3"
        self.pcb = self.folder / "pcb/PCB.epcb2"
        self.pcb.parent.mkdir(parents=True)
        self.source.write_text(
            json.dumps(dict(format="folder", profile=dict(pcbs={"board": {}}))),
            encoding="utf8",
        )

    def build(self, edge=0, extra=()):
        w, h = (45, 23) if edge % 2 else (23, 45)

        def box(x, y, a, b):
            return ["R", mil(x - 8.5), mil(-y + 3.25), mil(a), mil(b), 0, 0]

        rows = [
            ("DOCHEAD", dict(docType="PCB", uuid="board", editVersion="4.1.128")),
            ("POLY", dict(layerId=11, path=box(0, 0, w, h))),
            (
                "FILL",
                dict(
                    netName="GND",
                    layerId=1,
                    fillStyle="SOLID",
                    path=[box(*rotate_box([1, 8, 21, 36], 23, 45, -edge % 4))],
                ),
            ),
            *extra,
        ]
        text = "".join(
            json.dumps(dict(type=k, id=str(i), ticket=i))
            + "||"
            + json.dumps(record)
            + "|\n"
            for i, (k, record) in enumerate(rows)
        )
        self.pcb.write_text(text, encoding="utf8")
        return text

    def inspect(self, depth=8):
        return execute(self.root, "inspect", "PCB/sample.eprj3", depth=depth)[0]

    def test_rotated_origin_cli_mcp_match(self):
        for i, edge in enumerate(SIDES):
            self.build(i)
            before = snapshot(self.folder)
            cli = self.root / edge
            audit(self.source, cli)
            record = json.loads((cli / "board1.json").read_text(encoding="utf8"))
            mcp = self.inspect()
            self.assertEqual(mcp["edges"], record["edges"])
            self.assertEqual(mcp["geometry_check"], record["geometry_check"])
            self.assertEqual(mcp["geometry_check"]["edges"][edge]["strip_mm"], 8)
            self.assertEqual(mcp["geometry_check"]["origin_mm"], [-8.5, -3.25])
            self.assertEqual(mcp["conflicts"], [] if i == 0 else ["2"])
            for side, hits in mcp["edges"].items():
                self.assertEqual(hits["count"], int(side != edge))
                if hits["count"]:
                    self.assertEqual(hits["hits"][0]["layer"], 1)
                    self.assertEqual(hits["hits"][0]["id"], "2")
            self.assertEqual(self.inspect(8.1)["edges"][edge]["count"], 1)
            self.assertEqual(snapshot(self.folder), before)

    def test_failed_contour_does_not_hide_other_boards(self):
        a = self.build()
        b = '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"missing"}|\n'
        with zipfile.ZipFile(self.root / "a.epro2", "w") as z:
            z.writestr("a.epru", b + a)
        first, second = execute(self.root, "inspect", "a.epro2")
        self.assertTrue(first["inspection_error"])
        self.assertIsNone(first["edges"])
        self.assertEqual(second["pcb_index"], 2)
        self.assertEqual(second["size_mm"], [23, 45])
        self.assertFalse(second["geometry_check"]["available"])
        with self.assertRaises(ValueError):
            execute(self.root, "trace", "a.epro2")

    def test_unknown_copper_never_means_empty_board(self):
        self.build(extra=[("ARC", dict(layerId=1))])
        result = self.inspect()
        self.assertEqual(result["unresolved"], 1)
        self.assertEqual(result["unresolved_items"][0]["id"], "3")
        self.assertFalse(result["geometry_check"]["complete"])
        for depth in (float("nan"), 0, 1000, True):
            with self.assertRaises(ValueError):
                self.inspect(depth)

    def test_mirrored_pad_and_untrusted_label(self):
        path = ["R", 0, 0, 1000, 1000, 0, 0]
        lib = {
            "p": (
                "QFN",
                [
                    dict(
                        centerX=0,
                        centerY=300,
                        num=1,
                        defaultPad=dict(width=40, height=40),
                    )
                ],
            )
        }
        for side, edge in ((1, "top"), (2, "bottom")):
            rows = [
                ("POLY", "o", dict(layerId=11, path=path)),
                ("COMPONENT", "U1", dict(x=500, y=-500, layerId=side)),
                ("ATTR", "key", dict(parentId="U1", key="Footprint", value="p")),
                ("ARC", '<img onerror="bad">', dict(layerId=1)),
            ]
            board = analyze(rows, lib, 8)
            self.assertEqual(board["items"][0]["edges"], [edge])
            self.assertEqual(
                board["pad_centers"][0]["y_mm"],
                round(pad_position(500, -500, side, 0, 0, 300)[1] * 0.0254, 5),
            )
            self.assertNotIn("<img onerror=", render(board))
            self.assertIn("&lt;img", render(board))
