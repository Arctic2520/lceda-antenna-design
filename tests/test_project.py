"""Exercise local PCB copy handling without launching the solver or EDA."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch as mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read, save  # noqa:E402
from pcb_source import Board, mil, rotate_box  # noqa:E402
from pcb_copy import patch, apply, snapshot, confirm_geometry  # noqa:E402
from project import run, verify_run  # noqa:E402
from planar import geometry  # noqa:E402


class Projects(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = self.root / "original"
        self.out = self.root / "result"
        self.project = self.src / "demo.eprj3"
        self.pcb = self.src / "pcb/main.epcb2"
        self.pcb.parent.mkdir(parents=True)
        save(self.project, {"format": "folder", "profile": {"pcbs": {"board": {}}}})
        self.config = read(ROOT / "assets/project_sle.json")
        self.make()

    def make(self, edge=0, y=30):
        x0, y0 = -12.5, 4.75
        w, h = (45, 23) if edge % 2 else (23, 45)

        def rect(box):
            x, y, a, b = box
            return ["R", mil(x + x0), mil(-y - y0), mil(a), mil(b), 0, 0]

        def local(x, y):
            X, Y, _, _ = rotate_box([x, y, 0, 0], 23, 45, -edge % 4)
            return mil(X + x0), mil(-Y - y0)

        x1, y1 = local(4.5, y)
        x2, y2 = local(18.5, y)
        self.rows = []
        self.append("DOCHEAD", {"uuid": "board", "editVersion": "4.1.128"})
        self.append("POLY", dict(layerId=11, path=rect([0, 0, w, h])))
        self.append(
            "FILL",
            dict(
                netName="GND",
                layerId=1,
                fillStyle="SOLID",
                path=[rect(rotate_box([1, 8, 21, 36], 23, 45, -edge % 4))],
            ),
        )
        self.append(
            "LINE",
            dict(
                netName="TEST",
                layerId=2,
                startX=x1,
                startY=y1,
                endX=x2,
                endY=y2,
                width=mil(1),
            ),
        )

    def append(self, kind, record):
        i = len(self.rows)
        self.rows.append(
            json.dumps(dict(type=kind, id=str(i), ticket=i)) + "||" + json.dumps(record)
        )
        self.pcb.write_text("|\n".join(self.rows), encoding="utf8")

    def test_rotate_translate_and_add(self):
        for i, name in enumerate(["top", "right", "bottom", "left"]):
            self.make(i)
            board = Board(self.project)
            p, plan = board.prepare(self.config)
            self.assertEqual(plan["edge"], name)
            self.assertEqual(p["board_mm"], [23, 45])
            self.assertEqual(p["existing_copper"], [[2, "TEST", 4, 29.5, 15, 1]])
            self.assertEqual(board.inspect()["edges"][name]["strip_mm"], 8)
            g = geometry(p)
            added = patch(board, plan, g, self.pcb)
            after = Board(self.project)
            confirm_geometry(after, plan, g, added)
            self.assertTrue(all(after.raw[k] == v for k, v in board.raw.items()))
            self.assertEqual(len(added), 10)

    def test_replace_preserves_terminals(self):
        first = Board(self.project)
        p, plan = first.prepare(self.config)
        patch(first, plan, geometry(p), self.pcb)
        old = Board(self.project)
        with self.assertRaises(ValueError):
            old.prepare(self.config)
        _, plan = old.prepare(self.config, True)
        self.assertEqual(len(plan["remove"]), 8)
        self.assertEqual(len(plan["reuse_pads"]), 2)
        g = geometry(p | dict(folds=2, tail_mm=2))
        added = patch(old, plan, g, self.pcb)
        self.assertEqual(len(added), 12)
        after = Board(self.project)
        confirm_geometry(after, plan, g, added)
        self.assertTrue(all(old.raw[k] == after.raw[k] for k in plan["reuse_pads"]))
        with self.assertRaises(ValueError):
            after.prepare(self.config, True)

    def test_locked_antenna(self):
        b = Board(self.project)
        p, plan = b.prepare(self.config)
        patch(b, plan, geometry(p), self.pcb)
        self.pcb.write_text(
            self.pcb.read_text().replace('"locked":false', '"locked":true', 1)
        )
        with self.assertRaisesRegex(ValueError, "锁定"):
            Board(self.project).prepare(self.config, True)

    def test_bottom_trace_stops_before_solver(self):
        self.make(y=4)
        with mock("project.search") as solve:
            with self.assertRaisesRegex(ValueError, "占用"):
                run(self.project, self.out, self.config)
            solve.assert_not_called()
        self.assertEqual(Board(self.project).inspect()["edges"]["top"]["strip_mm"], 3.5)
        self.assertFalse((self.out / "project").exists())

    def test_unhandled_copper(self):
        for kind in ("COMPONENT", "POUR", "REGION", "ARC"):
            self.make()
            self.append(kind, {"layerId": 1})
            b = Board(self.project)
            self.assertFalse(b.inspect()["complete"])
            with self.assertRaises(ValueError):
                b.prepare(self.config)

    def test_ambiguous_frame(self):
        self.append("POLY", dict(layerId=11, path=["R", 1, 1, 10, 10, 0, 0]))
        with self.assertRaisesRegex(ValueError, "板框"):
            Board(self.project)

    def test_locked_dimensions(self):
        with self.assertRaisesRegex(ValueError, "board_mm"):
            Board(self.project).prepare(self.config | {"board_mm": [40, 45]})

    def test_output_restrictions(self):
        original = snapshot(self.src)
        for dest in [self.src / "out", self.root]:
            with self.assertRaises((ValueError, FileExistsError)):
                run(self.project, dest, self.config, plan_only=True)
        self.assertEqual(snapshot(self.src), original)

    def test_stale_simulation(self):
        p, _ = Board(self.project).prepare(self.config)
        save(self.root / "config.json", self.config)
        with self.assertRaisesRegex(ValueError, "不能复用"):
            verify_run(self.root, p)

    def test_source_changed(self):
        b = Board(self.project)
        p, plan = b.prepare(self.config)
        before = snapshot(self.src)
        (self.src / "notes.txt").write_text("updated")
        with self.assertRaisesRegex(ValueError, "原工程"):
            apply(b, plan, geometry(p), self.out, before)

    def test_failed_drc(self):
        b = Board(self.project)
        p, plan = b.prepare(self.config)
        before = snapshot(self.src)
        with (
            mock("pcb_copy.readback", return_value={"pass": False}),
            mock("pcb_copy.verify_readback", side_effect=ValueError("DRC")),
        ):
            with self.assertRaisesRegex(ValueError, "DRC"):
                apply(b, plan, geometry(p), self.out, before)
        self.assertFalse((self.out / "project").exists())
        self.assertEqual(before, snapshot(self.src))

    def test_format_fingerprint(self):
        raw = self.pcb.read_bytes()
        for other in [b"9.9.999", b""]:
            self.pcb.write_bytes(raw.replace(b"4.1.128", other))
            with self.assertRaisesRegex(ValueError, "Unverified"):
                Board(self.project)

    def test_minor_version_structure(self):
        raw = self.pcb.read_bytes().replace(b"4.1.128", b"4.1.129")
        self.pcb.write_bytes(raw)
        board = Board(self.project)
        self.assertEqual(board.inspect()["warnings"], ["unverified_minor_version"])
        self.pcb.write_bytes(raw.replace(b'"startX"', b'"otherX"'))
        with self.assertRaisesRegex(ValueError, "Missing required LINE"):
            Board(self.project)

    def test_unstable(self):
        opt = dict(
            passed=True,
            solves=3,
            worst_db=-15,
            limit_db=-10,
            stability={"converged": False},
        )
        with (
            mock("project.verify_run", return_value=(opt, {})),
            mock("project.apply") as writer,
        ):
            self.assertEqual(
                run(self.project, self.out, self.config, reuse=self.src), 4
            )
            writer.assert_not_called()

    def test_gate_unmatched(self):
        with (
            mock(
                "project.verify_run",
                return_value=(
                    {"passed": False, "solves": 1, "worst_db": -8, "limit_db": -10},
                    {},
                ),
            ),
            mock("project.apply") as writer,
        ):
            self.assertEqual(
                run(self.project, self.out, self.config, reuse=self.src), 3
            )
            writer.assert_not_called()
