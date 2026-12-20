"""Selection replay and synthetic archive tests. No private board fixtures."""

import csv
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/v1.4"
sys.path.insert(0, str(ROOT / "scripts"))
from product import audit, documents, legacy, render, analyze  # noqa:E402
from select_antenna import prepare, rank, read  # noqa:E402
from matching import db  # noqa:E402
from draw import verify, overlap  # noqa:E402
from planar import geometry  # noqa:E402


class Product(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.rows = [
            ("DOCHEAD", "", dict(docType="FOOTPRINT", uuid="fp")),
            ("META", "meta", dict(title="BMH63")),
            ("DOCHEAD", "", dict(docType="PCB", uuid="board")),
            ("POLY", "a", dict(layerId=11, path=["R", 0, 0, 1000, 1200, 0, 0])),
            ("COMPONENT", "chip", dict(layerId=1, x=50, y=-500)),
            ("ATTR", "f", dict(parentId="chip", key="Footprint", value="fp")),
            ("ATTR", "d", dict(parentId="chip", key="Designator", value="U1")),
            ("PAD_NET", '["PAD_NET","chip","1","x"]', dict(padNet="RF_IN")),
            (
                "VIA",
                "v",
                dict(centerX=500, centerY=-100, viaDiameter=20, netName="<unsafe>"),
            ),
        ]

    def native(self):
        return "\n".join(
            json.dumps(dict(type=t, id=i)) + "||" + json.dumps(v) + "|"
            for t, i, v in self.rows
        )

    def test_archive(self):
        src = self.root / "demo.epro2"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("demo.epru", self.native())
        original = src.read_bytes()
        audit(src, self.root / "out")
        data = read(self.root / "out/board1.json")
        self.assertEqual(data["modules"][0]["model"], "BMH63")
        self.assertEqual(data["feed_candidates"][0]["net"], "RF_IN")
        self.assertEqual(data["items"][-1]["edges"], ["top"])
        self.assertNotIn("<unsafe>", render(data))
        self.assertEqual(original, src.read_bytes())
        with self.assertRaises(FileExistsError):
            audit(src, self.root / "out")

    def test_deleted_rf(self):
        self.rows.append(("PAD_NET", self.rows[-2][1], None))
        data = analyze(list(documents(self.native()))[-1][1], {}, 8)
        self.assertEqual(data["feed_candidates"], [])

    def test_legacy(self):
        rows = legacy(
            '["POLY","f",0,"",11,10,["R",0,0,1000,1000,0,0]]\n["LINE","l",0,"DATA",2,0,-50,500,-50,10,0]'
        )
        data = analyze(rows, {}, 5)
        self.assertEqual(data["size_mm"], [25.4, 25.4])
        self.assertEqual(data["items"][0]["edges"], ["top", "left"])

    def test_comparison_guard(self):
        class Mock:
            def prepare(self, c, **kw):
                return c | dict(board_mm=[23, 45], margin_mm=1, clearance_mm=8), {}

        cfg = read(ROOT / "assets/nearlink_candidates.json")
        self.assertEqual(len(prepare(Mock(), cfg)), 3)
        cfg[1]["er"] = 2
        with self.assertRaises(ValueError):
            prepare(Mock(), cfg)

    def test_ports(self):
        data = read(DATA / "runs.json")
        curves = {}
        with (DATA / "ports.csv").open() as fp:
            for row in csv.DictReader(fp):
                v = db(complex(float(row["R_ohm"]), float(row["X_ohm"])), 50)
                self.assertAlmostEqual(v, float(row["S11_dB"]))
                curves.setdefault((row["structure"], row["case"]), []).append(v)
        self.assertEqual(len(curves), 16)
        result = []
        for k, v in data.items():
            opt = v["summary"]
            for case in v["cases"]:
                self.assertAlmostEqual(max(curves[k, case["case"]]), case["score"])
            scores = [
                max(curves[k, opt[key]]) for key in ["search", "fine", "boundary"]
            ]
            result.append(dict(type=k, passed=max(scores) <= -10, worst_db=max(scores)))
        for a, b in zip(rank(result), read(DATA / "ranking.json"), strict=True):
            self.assertEqual(a["type"], b["type"])
            self.assertAlmostEqual(a["worst_db"], b["worst_db"])
        winner = data[rank(result)[0]["type"]]
        p = next(
            c["input"]
            for c in winner["cases"]
            if c["case"] == winner["summary"]["fine"]
        )
        g = geometry(p)
        g["fills"] = overlap(g["fills"])
        g["lines"] = [["TEST", 2, 4.5, 30, 18.5, 30, 1]]
        g["pads"].extend(
            [
                [2, "TEST", 4.5, 30, 1],
                [2, "TEST", 18.5, 30, 1],
                [1, "GND", 10.5, 35.5, 1],
            ]
        )
        board = read(DATA / "readback.json")
        verify(g, board)
        self.assertTrue(board["pass"])
        diff = read(DATA / "diff.json")
        self.assertEqual(diff["source_before"], diff["source_after"])
        ElementTree.parse(DATA / "selection.svg")
