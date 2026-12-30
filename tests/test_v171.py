"""Local regression and authorization boundaries for the 23 mm fixture."""

import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from tune import constrained, alternatives, assign, run, window, touchstone  # noqa:E402
from line_screen import screen, report  # noqa:E402
from rf_path import trace  # noqa:E402
from bench_session import validate, distinguish, compare  # noqa:E402
from toolkit import prepare, approved  # noqa:E402
from reference_boards import mesh_lines  # noqa:E402
from pcb_source import supported_version  # noqa:E402
from outcome import outcome, notice  # noqa:E402


class Tests(unittest.TestCase):
    def setUp(self):
        self.d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = self.d / "meas.s1p"
        self.src.write_text("# MHz S RI R 50\n2402 .35 .2\n2441 .4 .15\n2480 .43 .12\n")
        self.dest = self.d / "out"
        self.m = dict(
            board_id="board1",
            plane="SMA",
            project_sha256="a" * 64,
            sha256=hashlib.sha256(self.src.read_bytes()).hexdigest(),
            fixture="adapter",
            posture="fixed",
            calibration_id="cal1",
            assembly_id="A",
            ufl_mating_count=1,
            assembly=dict(P1="DNP", P2="DNP", S1="link", J1="U.FL"),
        )
        self.manifest = self.d / "meas.json"
        self.manifest.write_text(json.dumps(self.m))

    def test_continuous_reference_preserves_discrete_metadata(self):
        with patch("continuous.search", return_value={"score_db": -15.0}):
            run(self.src, self.dest, 2402, 2480, "load", reference="continuous")
        record = json.loads((self.dest / "tuning.json").read_text(encoding="utf8"))
        self.assertEqual(record["search"]["parts_per_site"], 46)
        self.assertEqual(record["continuous_reference"]["score_db"], -15.0)

    def test_physical_search(self):
        slots = [("shunt", "P1"), ("series", "S1"), ("shunt", "P2")]
        self.assertEqual(sum(1 for _ in constrained(slots)), 47**3)
        choices = list(constrained(slots, [("C", 0.8)]))
        self.assertIn((("shunt", "P2", "C", 0.8),), choices)
        self.assertIn((("shunt", "P1", "C", 0.8),), choices)
        net = [("shunt", "C", 0.8)]
        self.assertEqual(len(alternatives(slots, net)), 2)
        self.assertFalse(assign(slots, net))

    def test_line_model(self):
        # Complex J1 inputs sampled from the V1.7 raised direct simulation.
        sample = ROOT / "examples/v1.7/pi/direct.s1p"
        _, rows = window(sample, 2402, 2480)
        results = {r["site"]: r for r in screen(rows, -10)}
        self.assertAlmostEqual(results["S1"]["j1_ideal_db"], -8.14022, 4)
        self.assertEqual(results["P1"]["classification"], "all_miss")
        self.assertEqual(results["P2"]["classification"], "all_pass")
        self.assertEqual(results["S1"]["classification"], "all_pass")
        self.assertEqual(results["P1"]["j1_ideal_db"], results["P2"]["j1_ideal_db"])
        self.assertFalse(
            report(sample, self.dest, 2402, 2480, -10, "simulation")["assignment"]
        )

    def test_reject_line_measurement(self):
        with self.assertRaises(ValueError):
            report(self.src, self.dest, 2402, 2480, -10, "measurement")
        self.assertFalse(self.dest.exists())

    def test_short_path(self):
        def p(r, *nets):
            return dict(
                ref=r, model="", pins={str(i): v for i, v in enumerate(nets, 1)}
            )

        parts = [
            p("J1", "RF", "GND"),
            p("S1", "RF", "GND"),
            p("P1", "RF", "GND"),
            p("P2", "GND", "GND"),
        ]
        path = trace(parts, "J1.1")[0]
        self.assertEqual(path["status"], "dc_shorted_antenna_candidate")
        self.assertFalse(path["steps"][0]["shunt"])
        regular = trace([p("U1", "RF"), p("P1", "RF", "GND")])[0]
        self.assertEqual(regular["terminal"]["ref"], "P1")

    def test_unconfirmed_energy_cannot_publish(self):
        from reference_boards import run as reference

        with patch(
            "reference_boards.subprocess.run",
            return_value=SimpleNamespace(returncode=0),
        ):
            with self.assertRaisesRegex(RuntimeError, "Unverified"):
                reference("DN007-stack", self.dest)
        self.assertFalse((self.dest / "result.json").exists())

    def test_port_anchors_and_version(self):
        self.assertEqual(
            mesh_lines([0, 1, 1.03, 1.4, 1.46], {1.03, 1.46}), [0, 1.03, 1.46]
        )
        self.assertTrue(supported_version("4.1.129"))
        for bad in ("4.1", None, "4.2.1", "4.1.8-beta"):
            self.assertFalse(supported_version(bad))
        with outcome(self.dest):
            self.dest.mkdir()
            notice("unverified_minor_version")
        self.assertEqual(
            json.loads((self.dest / "status.json").read_text())["warnings"],
            ["unverified_minor_version"],
        )

    def test_touchstone(self):
        body = self.src.read_text()
        opts, data = body.split("\n", 1)
        v2 = f"[Version] 2.0\n{opts}\n[Number of Ports] 1\n[Number of Frequencies] 3\n[Network Data]\n{data}[End]\n"
        old = touchstone(self.src)
        self.src.write_text(v2)
        self.assertEqual(touchstone(self.src), old)
        for invalid in (
            v2.replace("Ports] 1", "Ports] 2"),
            v2.replace("ies] 3", "ies] 4"),
            v2[:-6],
        ):
            self.src.write_text(invalid)
            with self.assertRaises(ValueError):
                touchstone(self.src)

    def test_common_single_port_exports(self):
        # Synthetic export styles only. No instrument or firmware certification.
        for header, unit, row in [
            (
                "! NanoVNA-Saver",
                "HZ",
                "2402000000 0.5 0\n2441000000 0.4 0\n2480000000 0.3 0",
            ),
            ("! LibreVNA", "GHz", "2.402 0.5 0\n2.441 0.4 0\n2.480 0.3 0"),
        ]:
            self.src.write_text(f"{header}\n# {unit} S RI R 50\n{row}\n")
            self.assertEqual(touchstone(self.src)[1][0], (2402, 0.5 + 0j))

    def test_connector_and_manifest(self):
        t = run(self.src, self.dest, 2402, 2480, "SMA", manifest=self.manifest)
        self.assertIsNone(t["network"])
        extra = run(self.src, self.d / "extra", 2402, 2480, "SMA cable end")
        self.assertIsNone(extra["network"])
        self.assertFalse(t["assignment"])
        with self.assertRaises(ValueError):
            run(
                self.src,
                self.d / "bad",
                2402,
                2480,
                "SMA",
                board=ROOT / "examples/v1.7/pi/bench.json",
                confirm_load="J1.1",
            )
        self.src.write_text(self.src.read_text() + "!changed")
        with self.assertRaises(ValueError):
            validate(self.manifest, self.src)

    def test_drift_direction(self):
        for b, state in [
            (-12, "improved"),
            (-8, "worse"),
            (-10.5, "indistinguishable"),
        ]:
            self.assertEqual(
                distinguish([-10, -10], [b, b], [-10.25, -10.25])["state"], state
            )
        with self.assertRaises(ValueError):
            distinguish([-10], [-12, -12], [-10, -10])

    def test_repeat_manifest(self):
        files = []
        for i, state in enumerate(("A", "A", "B", "B", "A2", "A2")):
            f = self.d / f"run{i}.json"
            raw = (
                self.src.read_text().replace(".43", ".2")
                if state == "B"
                else self.src.read_text()
            ) + f"! run{i}\n"
            raw = raw.replace(".35 .2", f"{0.35 + i * 0.0001:.5f} .2")
            f.with_suffix(".s1p").write_bytes(raw.encode())
            m = self.m | dict(
                assembly_id=state, sha256=hashlib.sha256(raw.encode()).hexdigest()
            )
            if state == "B":
                m.update(part_number="test", tolerance="0.1 pF", lot="sample")
                m["assembly"] = m["assembly"] | dict(S1="C1.5")
            f.write_text(json.dumps(m))
            files.append(f)
        self.assertEqual(compare(files, self.dest)["state"], "improved")
        page = (self.dest / "report.html").read_text(encoding="utf8")
        self.assertIn("史密斯圆图", page)
        self.assertIn("改善", page)
        saved = files[3].read_bytes()
        mixed = json.loads(saved)
        files[3].write_text(json.dumps(mixed | dict(lot="mixed")))
        with self.assertRaisesRegex(ValueError, "Mixed replacement"):
            compare(files, self.d / "mixed")
        files[3].write_bytes(saved)
        f.write_text(json.dumps(m | dict(board_id="other")))
        with self.assertRaises(ValueError):
            compare(files, self.d / "other")

    def test_job_recheck(self):
        request = dict(op="tune", file="meas.s1p", manifest="meas.json")
        job = prepare(self.d, **request)
        self.manifest.write_text(json.dumps(self.m | dict(board_id="changed")))
        with self.assertRaises(ValueError):
            approved(self.d, job, **request)
        self.assertFalse((self.d / "results").exists())

    def test_mcp_host(self):
        if not (spec := importlib.util.find_spec("mcp")) or spec.origin is None:
            self.skipTest("optional MCP SDK")
        spec = importlib.util.spec_from_file_location(
            "test_antenna_server", ROOT / "mcp/server.py"
        )
        api = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, ANTENNA_WORKSPACE=str(self.d)):
            spec.loader.exec_module(api)

        async def check():
            tools = await api.server.list_tools()
            self.assertEqual(len(tools), 15)
            for t in tools:
                self.assertNotIn("confirm", t.inputSchema["properties"])
                self.assertEqual(
                    t.annotations.readOnlyHint,
                    t.name
                    in (
                        "sweep",
                        "screen",
                        "inspect",
                        "trace",
                        "sweep_quality",
                        "bench_decision",
                        "bench_preflight",
                        "bench_batches",
                        "rf_review",
                        "pi_sites",
                    ),
                )

            async def deny(**kw):
                return SimpleNamespace(action="decline")

            async def yes(**kw):
                return SimpleNamespace(action="accept", data=api.Approval(approve=True))

            for context, status in [
                (None, "approval_required"),
                (SimpleNamespace(elicit=deny), "declined"),
            ]:
                r = await api.tune("meas.s1p", "meas.json", context)
                self.assertEqual(r["status"], status)
                self.assertFalse((self.d / "results").exists())
            answer = await api.tune(
                "meas.s1p", "meas.json", SimpleNamespace(elicit=yes)
            )
            self.assertEqual(answer["status"], "ok")
            self.assertIsNone(answer["tuning"]["network"])

        asyncio.run(check())
