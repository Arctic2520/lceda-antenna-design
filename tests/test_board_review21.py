"""End-to-end checks for the paired-board CLI, static report and read-only MCP."""

import asyncio
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import board_review as review  # noqa: E402
from board_example import create, pack, streams, CASES  # noqa: E402
from board_inputs import parse, snapshot  # noqa: E402
import toolkit  # noqa: E402

try:
    import shapely

    if int(shapely.__version__.split(".")[0]) < 2:
        raise ImportError
except ImportError:
    shapely = None


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def inspect(path=None, **options):
    return review.review(path, **options)["boards"][0]


def command(*args):
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts/board_review.py"), *map(str, args)],
        encoding="utf-8",
        timeout=35,
        capture_output=True,
        env=dict(os.environ, PYTHONUTF8="1"),
    )


@unittest.skipUnless(shapely, "Requires Shapely 2")
class PairedReview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)

    def test_status_and_candidate_boundary(self):
        stop = {
            "gap": "feed_open",
            "slot": "signal_outside_substrate",
            "split": "reference_gap",
            "overlap": "foreign_contact",
            "keepout": "no_clear_window",
            "no-return": "ground_not_continuous",
            "swap": "pin_review",
            "shunts": "shared_shunts_ambiguous",
            "reversed": "matching_order_conflict",
            "floating-chip": "ground_pin_missing",
            "label": "pin_review",
            "missing-sheet": "schematic_missing",
            "no-stitch": "return_via_missing",
            "unfilled": "pour_not_built",
        }
        self.assertEqual(set(CASES), {"clear", "via", *stop})
        for case in CASES:
            with self.subTest(case=case):
                b = inspect(demo="ws63", case=case)
                path = b["paths"][0]
                self.assertFalse(b["draw_allowed"] or b["editable"])
                if case in stop:
                    self.assertEqual(b["status"], "review_required")
                    self.assertIn(stop[case], {x["code"] for x in b["issues"]})
                    self.assertEqual(path["candidates"], [])
                    self.assertEqual(
                        set(path["protected"]), {"C1", "L1", "C2", "C3", "L2", "C4"}
                    )
                else:
                    self.assertEqual(b["status"], "inspection_complete")
                    self.assertEqual(path["candidates"], ["C3", "L2", "C4"])
                    self.assertEqual(path["basis"], "topology_package_and_trace_order")
        b = inspect(demo="bmh63")
        self.assertEqual(b["paths"], [])
        self.assertIn(
            "module_external_port_unverified", {i["code"] for i in b["issues"]}
        )

    def test_native_review_is_reproducible(self):
        p = create(self.path / "新工程", "ws63e", "clear", folder=True)
        old = snapshot(p)
        folders = [self.path / "first", self.path / "second"]
        for folder in folders:
            r = review.run(p, folder)
            self.assertEqual(r["source_snapshot"], old[0])
            self.assertTrue(r["synthetic"] and r["source_unchanged"])
            self.assertEqual(r["origin"], "project")
            self.assertEqual(
                r["model_requests"] + r["board_writes"] + r["solver_runs"], 0
            )
            recorded = load(folder / "status.json")
            self.assertEqual(recorded["exit_code"], 0)
            self.assertEqual(
                set(recorded["files"]), {"review.json", "index.html", "pins.csv"}
            )
            for name, h in recorded["files"].items():
                self.assertEqual(digest(folder / name), h)
            with (folder / "pins.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))[1:]
            self.assertEqual(sum(t[8] == "matched" for t in rows), 18)
            self.assertEqual(
                len(load(folder / "review.json")["boards"][0]["reference"]), 2
            )
        self.assertEqual(
            digest(folders[0] / "status.json"), digest(folders[1] / "status.json")
        )
        self.assertEqual(snapshot(p), old)
        with self.assertRaises(FileExistsError):
            review.run(p, folders[1])
        with self.assertRaises(ValueError):
            review.run(p, p.parent / "other")
        self.assertFalse((p.parent / "other").exists())

    def test_unstable_source_discards_report(self):
        p = create(self.path / "project", "ws63", "clear", folder=True)
        out = self.path / "no-result"
        original = review.write_report

        def change(stage, r):
            original(stage, r)
            with (p.parent / "sch/main/P1.esch2").open("ab") as f:
                f.write(b"\n")

        with patch.object(review, "write_report", side_effect=change):
            with self.assertRaisesRegex(ValueError, "project_changed"):
                review.run(p, out)
        self.assertFalse(out.exists())
        self.assertEqual(list(self.path.iterdir()), [p.parent])

    def test_board_ordinal_and_multiple_drawings(self):
        _, header, library, sheet, pcb = streams("ws63")
        other = pcb.replace('"uuid": "pcb"', '"uuid": "copy"').replace(
            '"board": "pair"', '"board": "elsewhere"'
        )
        self.assertNotEqual(other, pcb)
        p = self.path / "several.epro2"
        p.write_bytes(pack(header + library + sheet + pcb + other))
        all_boards = review.review(p)
        self.assertEqual(len(all_boards["boards"]), 2)
        self.assertEqual(all_boards["status"], "review_required")
        self.assertEqual(inspect(p, board=1)["pin_counts"]["matched"], 17)
        b = inspect(p, board=2)
        self.assertEqual(b["pcb_index"], 2)
        self.assertFalse(b["schematics"])
        self.assertFalse(b["paths"][0]["candidates"])
        for n in (0, True, 3, -1):
            with self.assertRaises(ValueError):
                review.review(p, board=n)

    def test_unknown_geometry_keeps_pin_evidence(self):
        p = create(self.path / "project", "ws63", "clear", folder=True)
        b = next(parse(p, snapshot(p)[1]))
        b.rows = [(k, i, r) for k, i, r in b.rows if r.get("layerId") != 11]
        r = review.analyze(b, 1, review.DEFAULTS)
        self.assertIsNone(r["outline"])
        self.assertTrue(all(t["features"] == [] for t in r["pins"]))
        self.assertFalse(r["paths"][0]["candidates"])
        self.assertEqual(r["pin_counts"]["matched"], 17)

    def test_cli_codes_and_input_boundaries(self):
        o = self.path / "report"
        self.assertEqual(
            command("--demo", "esp32-c3", "--case", "split", o).returncode, 3
        )
        self.assertEqual(load(o / "status.json")["exit_code"], 3)
        old = digest(o / "status.json")
        self.assertEqual(command("--demo", "ws63", o).returncode, 2)
        self.assertEqual(digest(o / "status.json"), old)
        new = self.path / "normal"
        result = command("--demo", "ws63e", new)
        self.assertEqual(result.returncode, 0, result.stderr)
        bad = self.path / "bad"
        self.assertEqual(command("--demo", "ws63", "--span", "nan", bad).returncode, 2)
        self.assertFalse(bad.exists())
        for opt in [
            dict(span=0),
            dict(depth=True),
            dict(launch=3),
            dict(stitch=-1),
            dict(margin=0),
        ]:
            with self.assertRaises(ValueError):
                review.review(demo="ws63", **opt)

    def test_compact_tool_sanitizes_content_and_does_not_write(self):
        _, header, lib, sheet, pcb = streams()
        body = header + lib + sheet + pcb
        p = self.path / "design.epro2"
        p.write_bytes(
            pack(
                body.replace("RF_FILTERED", "private_name").replace(
                    "ANT1", "ANT private_name"
                )
            )
        )
        before = digest(p)
        result = toolkit.execute(self.path, "rf_review", p.name)
        raw = json.dumps(result)
        for t in ["private_name", p.name, "合成检查板", "RFIO", str(self.path)]:
            self.assertNotIn(t, raw)
        self.assertTrue(result["source_unchanged"])
        self.assertFalse(result["draw_allowed"] or result["editable"])
        for arg in (str(p), "../" + p.name, "fake:stream", "missing.eprj3", ""):
            with self.assertRaisesRegex(ValueError, "stable local"):
                toolkit.execute(self.path, "rf_review", arg)
        self.assertEqual(list(self.path.iterdir()), [p])
        self.assertEqual(digest(p), before)

    def test_quoted_project_data_cannot_change_markup_or_formulas(self):
        attack = '</script><img id="untrusted" src=x>'
        r = review.review(demo="ws63e")
        b = r["boards"][0]
        b["title"] = attack
        b["pins"][0]["net"] = "    =2+5"
        review.write_report(self.path, r)
        self.assertNotIn(attack, (self.path / "index.html").read_text(encoding="utf8"))
        self.assertEqual(load(self.path / "review.json")["boards"][0]["title"], attack)
        with (self.path / "pins.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(list(csv.reader(f))[1][6], "'    =2+5")
        for s in ("=A1", "+cmd", " -1", " @foo", "\tX", "\rY"):
            self.assertEqual(review._cell(s), "'" + s)

    @unittest.skipUnless(shutil.which("node"), "Node.js is optional")
    def test_offline_interactions(self):
        driver = Path(__file__).with_name("board_review_ui.cjs")
        if subprocess.run(
            ["node", "-e", "require.resolve('jsdom')"],
            cwd=driver.parent,
            timeout=15,
            capture_output=True,
        ).returncode:
            self.skipTest("Optional jsdom dependency")
        r = review.review(demo="ws63e")
        r["boards"][0]["title"] = '</script><img id="untrusted" src=x>'
        for case in ("split", "swap", "clear", "reversed", "no-stitch"):
            b = inspect(demo="esp32-c3", case=case)
            b["pcb_index"] = len(r["boards"]) + 1
            r["boards"].append(b)
        b = r["boards"][3]
        b["outline"] = None
        b["features"] = []
        for pin in b["pins"]:
            pin["features"] = []
        review.write_report(self.path, r)
        page = self.path / "index.html"
        before = digest(page)
        run = subprocess.run(
            ["node", str(driver), str(page)],
            timeout=45,
            capture_output=True,
            encoding="utf8",
        )
        self.assertEqual(run.returncode, 0, run.stderr[:1200])
        self.assertEqual(digest(page), before)

    def test_stdio_mcp_native_selection(self):
        if importlib.util.find_spec("mcp") is None:
            self.skipTest("Optional MCP package")
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("Optional MCP package")
        from rc_mcp import check_tools

        p = create(self.path / "radio", "ws63e", "clear", folder=True)
        old = snapshot(p)

        async def exercise():
            args = StdioServerParameters(
                command=sys.executable,
                args=["-B", str(ROOT / "mcp/server.py")],
                env=dict(
                    ANTENNA_WORKSPACE=str(self.path),
                    PYTHONUTF8="1",
                    PYTHONPATH=os.getenv("PYTHONPATH", ""),
                    ANTENNA_SKILL_HOME=str(ROOT),
                    ANTENNA_PY=sys.executable,
                ),
            )
            async with stdio_client(args) as (incoming, outgoing):
                async with ClientSession(incoming, outgoing) as client:
                    await client.initialize()
                    index = check_tools((await client.list_tools()).tools)
                    self.assertEqual(
                        index["rf_review"].inputSchema["required"], ["file"]
                    )
                    args1 = dict(file=p.relative_to(self.path).as_posix(), board=1)
                    result = await client.call_tool("rf_review", args1)
                    self.assertFalse(result.isError)
                    data = json.loads(result.content[0].text)
                    self.assertEqual(data["status"], "inspection_complete")
                    self.assertFalse(data["draw_allowed"] or data["editable"])
                    self.assertEqual(
                        [x["role"] for x in data["boards"][0]["paths"]],
                        ["communication", "radar_rx"],
                    )
                    self.assertTrue(
                        (
                            await client.call_tool("rf_review", dict(args1, board=9))
                        ).isError
                    )
                    self.assertTrue(
                        (
                            await client.call_tool(
                                "rf_review", dict(args1, profile="legacy.json")
                            )
                        ).isError
                    )

        asyncio.run(asyncio.wait_for(exercise(), timeout=40))
        self.assertEqual(snapshot(p), old)
        self.assertEqual(list(self.path.iterdir()), [p.parent])
