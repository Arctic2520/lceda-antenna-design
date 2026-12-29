"""RevB P2 replay, privacy and failure paths. All sweeps are test vectors."""

import csv
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_decision20 import ROOT, context, create
import bench_check
import bench_input as source
import bench_ledger
import bench_report as report
from bench_session import digest, demo_curve
from toolkit import execute

ABR = (-8.5, -8.4, -12.2, -12.3, -8.6, -8.5)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")


def prepare(folder, values=ABR, *, meta=None, photos=False, **kwargs):
    scans, loads = create(folder, values, **kwargs)
    facts = context() if meta is None else meta.copy()
    facts["support"] = {}
    if photos:
        for name, data in (
            ("assembly.jpg", b"\xff\xd8\xff"),
            ("calibration.png", b"\x89PNG\r\n\x1a\n"),
        ):
            path = folder / name
            path.write_bytes(data + b"UNIT-TEST-PRIVATE-BYTES")
            facts["support"][path.stem] = digest(path)
    data = {
        "schema": source.FORMAT,
        "facts": facts,
        "digests": {p.stem: digest(p) for p in scans + loads},
    }
    write(folder / source.EVIDENCE, data)
    return data


def snapshot(folder):
    return {p.relative_to(folder): digest(p) for p in folder.rglob("*") if p.is_file()}


class Reports(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.raw = self.home / "原始 01"
        self.out = self.home / "复核 01"
        self.sidecar = self.raw / source.EVIDENCE

    def test_export_marks_demo_and_interpolated_edges(self):
        report.build(self.out, demo=True)
        for name in ("board-db.csv", "load-db.csv"):
            header = (self.out / name).read_text("utf-8-sig").splitlines()[0]
            self.assertTrue(header.startswith("synthetic_frequency_MHz,"))
        prepare(self.raw, ABR[:2], bounds=(2390.1, 2490.1))
        self.sidecar.unlink()
        dest = self.home / "check"
        report.build(dest, folder=self.raw, plane="SMA")
        with (dest / "board-db.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        marked = [
            float(row["unchecked_frequency_MHz"])
            for row in rows
            if row["interpolated_edge"] == "1"
        ]
        self.assertEqual(marked, [2402, 2480])

    def test_default_public_projection_contains_no_identifiers_or_raw_phase(self):
        personal = context() | {
            "board_id": "</script><script>throw 93</script>条码-私有"
        }
        sidecar = prepare(self.raw, meta=personal, photos=True)
        before = snapshot(self.raw)
        payload = report.build(self.out, folder=self.raw)
        self.assertEqual(
            {p.name for p in self.out.iterdir()},
            {"index.html", "report.json", "board-db.csv", "load-db.csv"},
        )
        self.assertTrue(payload["redacted"])
        self.assertNotIn("facts", payload)
        self.assertEqual(payload["support"], {"assembly": True, "calibration": True})
        self.assertEqual("confirm_trial", payload["decision"]["action"])
        self.assertEqual("declared_measurement", payload["decision"]["source"])
        self.assertFalse(payload["project_verified"] or payload["ledger_verified"])
        self.assertEqual(payload, read(self.out / "report.json"))
        combined = "".join(
            p.read_text(encoding="utf-8-sig") for p in self.out.iterdir()
        )
        for text in (
            *sidecar["digests"].values(),
            *sidecar["facts"]["support"].values(),
            personal["instrument"],
            personal["calibration_id"],
            personal["load_id"],
            personal["posture"],
            personal["replacement"]["lot"],
            "条码-私有",
            "UNIT-TEST-PRIVATE-BYTES",
            str(self.home),
        ):
            self.assertNotIn(text, combined)
        for name, key in (("board-db.csv", "board"), ("load-db.csv", "load")):
            with (self.out / name).open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            self.assertEqual(
                rows[0],
                ["frequency_MHz"] + [s["slot"] + "_dB" for s in payload[key]["series"]],
            )
            self.assertEqual(len(rows), 158)
            self.assertEqual([float(r[0]) for r in rows[1:]], payload[key]["axis"])
            self.assertEqual(
                [float(r[1]) for r in rows[1:]], payload[key]["series"][0]["db"]
            )
        local = self.home / "local"
        detail = report.build(local, folder=self.raw, local=True)
        self.assertFalse(detail["redacted"])
        self.assertEqual(sidecar, read(local / source.EVIDENCE))
        page = (local / "index.html").read_text("utf8")
        self.assertNotIn("UNIT-TEST-PRIVATE-BYTES", page)
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("</script><script>throw", page)
        self.assertNotIn("__PAYLOAD__", page)
        embedded = json.loads(
            re.search(
                r'<script id="report-data" type="application/json">(.*?)</script>',
                page,
                re.S,
            )[1]
        )
        self.assertEqual(embedded["payload"], detail)
        self.assertEqual(before, snapshot(self.raw))

    def test_without_declarations_only_a_file_check(self):
        create(self.raw, ABR[:2], load=())
        with self.assertRaisesRegex(ValueError, "plane"):
            report.build(self.out, folder=self.raw)
        self.assertFalse(self.out.exists())
        data = report.build(self.out, folder=self.raw, plane="SMA")
        d = data["decision"]
        self.assertEqual(
            (d["source"], d["confidence"], d["action"]),
            ("file_check", "incomplete", "complete_record"),
        )
        self.assertIsNone(d["candidate"])
        self.assertFalse((self.out / "load-db.csv").exists())
        self.assertEqual(data["load"], None)
        demo = report.build(self.home / "demo", demo=True)
        self.assertEqual(demo["decision"]["source"], "synthetic")
        self.assertIn("合成演示", (self.home / "demo/index.html").read_text("utf8"))
        with self.assertRaises(ValueError):
            report.build(self.home / "mislabelled", demo=True, local=True)

    def test_bytes_photos_plane_and_assembly_are_bound(self):
        original = prepare(self.raw, photos=True)
        self.assertEqual(original, source.record(source.capture(self.raw)))
        with self.assertRaisesRegex(ValueError, "plane"):
            source.capture(self.raw, plane="J1")
        for name in ("A2.s1p", "L1.s1p", "assembly.jpg", "calibration.png"):
            path = self.raw / name
            before = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(before + b"! different\n")
                with self.assertRaisesRegex(ValueError, "changed"):
                    report.build(self.out, folder=self.raw)
                self.assertFalse(self.out.exists())
                path.write_bytes(before)
        (self.raw / "assembly.jpg").unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            source.capture(self.raw)
        (self.raw / "assembly.jpg").write_bytes(b"bad photo")
        with self.assertRaisesRegex(ValueError, "PNG"):
            source.capture(self.raw)

    def test_bad_records_unknown_keys_wrong_kind_missing_slots_rejected(self):
        original = prepare(self.raw)
        for change in (
            {"kind": "synthetic"},
            {"plane": "chip"},
            {"board_id": ["x"]},
            {"ufl_mating_count": True},
            {"setup_unchanged": "yes"},
            {"manual_revb": 1},
            {"load_role": "ok"},
            {"load_plane": "SMA?"},
            {"instrument": "A\nB"},
            {"support": {"assembly": "z" * 64}},
            {"replacement": {"extra": 1}},
            {"replacement": None},
            {"decision": {"action": "keep_link"}},
            {"fixture": "x" * 121},
        ):
            with self.subTest(change=change):
                write(self.sidecar, original | dict(facts=original["facts"] | change))
                with self.assertRaises(ValueError):
                    source.capture(self.raw)
        for bad in (
            "[]",
            '{"schema": 1,"schema": 2}',
            "[“bad”]",
            '{"action":"trust"}',
            json.dumps(original | dict(digests={})),
        ):
            self.sidecar.write_text(bad, encoding="utf8")
            with self.assertRaises(ValueError):
                source.capture(self.raw)
        self.sidecar.unlink()
        (self.raw / "A2.s1p").rename(self.raw / "extra.s1p")
        with self.assertRaisesRegex(ValueError, "names"):
            source.capture(self.raw, plane="J1")
        (self.raw / "extra.s1p").unlink()
        with self.assertRaisesRegex(ValueError, "order"):
            source.capture(self.raw, plane="J1")

    def test_report_is_atomic_and_cannot_overwrite_sources(self):
        prepare(self.raw)
        before = snapshot(self.raw)
        with self.assertRaises(ValueError):
            report.build(self.raw / "side", folder=self.raw)
        with self.assertRaises(FileExistsError):
            report.build(self.raw, folder=self.raw)
        with patch.object(report, "write_csv", side_effect=OSError("test abort")):
            with self.assertRaises(OSError):
                report.build(self.out, folder=self.raw)
        self.assertFalse(self.out.exists())
        self.assertEqual(before, snapshot(self.raw))
        self.assertEqual([self.raw], list(self.home.iterdir()))
        report.build(self.out, folder=self.raw)
        published = snapshot(self.out)
        with self.assertRaises(FileExistsError):
            report.build(self.out, folder=self.raw, local=True)
        self.assertEqual(published, snapshot(self.out))

    def test_changed_during_read_or_sibling_added_fails_closed(self):
        prepare(self.raw, ABR[:2])
        original = source._assemble

        def replace(*args, **kwargs):
            data = original(*args, **kwargs)
            (self.raw / "B1.s1p").write_bytes((self.raw / "L1.s1p").read_bytes())
            return data

        with patch.object(source, "_assemble", side_effect=replace):
            with self.assertRaisesRegex(ValueError, "changed"):
                source.capture(self.raw)
        self.assertFalse(self.out.exists())

    def test_p1_synthetic_ledger_stays_synthetic_and_requires_the_original(self):
        project = ROOT / "assets/session-example.json"
        plan = bench_ledger.demo_source(self.raw)
        ledger = self.home / "ledger"
        bench_ledger.capture(plan, project, ledger, demo=True)
        before = snapshot(ledger)
        with self.assertRaises(ValueError):
            source.capture(ledger=ledger)
        payload = report.build(self.out, ledger=ledger, project=project, local=True)
        self.assertTrue(payload["redacted"] and payload["ledger_verified"])
        self.assertFalse(payload["project_verified"])
        self.assertEqual(payload["decision"]["source"], "synthetic")
        self.assertEqual(before, snapshot(ledger))
        bad = ledger / "sweeps/02-A.s1p"
        bad.write_bytes(bad.read_bytes() + b"! test\n")
        with self.assertRaises(ValueError):
            source.capture(ledger=ledger, project=project)

    @unittest.skipUnless(os.environ.get("ANTENNA_REVB_DIR"), "Original RevB project")
    def test_p1_session_and_original_revb_project_agree_or_stop(self):
        project = (
            Path(os.environ["ANTENNA_REVB_DIR"]) / "project/MIFA-PI-0603-RevB.eprj3"
        )
        data = prepare(self.raw)
        session = {
            k: v
            for k, v in context().items()
            if k
            in (*source.METADATA, "kind", "plane", "ufl_mating_count", "replacement")
        }
        session["sweeps"] = [
            dict(file=k + ".s1p", state=label)
            for k, label in zip(
                source.SLOTS, ("A", "A", "B", "B", "A2", "A2"), strict=True
            )
        ]
        session["preflight"] = dict(
            plane="SMA",
            records=[
                dict(s, sha256=data["digests"][s["file"][:-4]])
                for s in session["sweeps"]
            ],
        )
        write(self.raw / "session.json", session)
        before = snapshot(self.raw)
        result = source.capture(self.raw, project=project)
        self.assertTrue(result.project_verified and result.ledger_verified)
        self.assertEqual(result.decision["action"], "confirm_trial")
        self.assertEqual(snapshot(self.raw), before)
        ledger = self.home / "ledger"
        bench_ledger.capture(self.raw / "session.json", project, ledger)
        aux = self.home / "evidence"
        aux.mkdir()
        for name in (source.EVIDENCE, "L1.s1p", "L2.s1p"):
            (aux / name).write_bytes((self.raw / name).read_bytes())
        replay = source.capture(aux, ledger=ledger, project=project)
        self.assertEqual(result.decision, replay.decision)
        self.assertTrue(replay.project_verified and replay.ledger_verified)
        write(self.raw / "session.json", session | dict(calibration_id="conflict"))
        with self.assertRaisesRegex(ValueError, "calibration_id"):
            source.capture(self.raw, project=project)
        session["preflight"]["records"][0]["sha256"] = "0" * 64
        write(self.raw / "session.json", session)
        with self.assertRaisesRegex(ValueError, "preflight"):
            source.capture(self.raw)

    def test_no_reuse_of_public_or_unmarked_demo_curves(self):
        files, _ = create(self.raw, ABR[:2])
        for sample in (ROOT / "examples/v1.5").glob("*.s1p"):
            files[0].write_bytes(sample.read_bytes())
            files[1].write_bytes(sample.read_bytes())
            with self.assertRaises(ValueError):
                bench_check.inspect(files, "SMA")
        for i in range(8):
            text = "# MHz S RI R 50\n" + "".join(
                f"{f} {g.real} {g.imag}\n" for f, g in demo_curve(i)
            )
            files[0].write_text(text, encoding="ascii")
            with self.assertRaisesRegex(ValueError, "reuse"):
                bench_check.inspect(files, "SMA")

    def test_known_part_values_and_independent_load_margin(self):
        for index, (change, code) in enumerate(
            (
                (dict(value="0 pF"), "part_value"),
                (dict(tolerance="5%"), "part_value"),
                (dict(value="1.2 pF"), "part_mismatch"),
                (dict(tolerance="±0.25 pF"), "part_mismatch"),
                (dict(tolerance="+/- .10 pF"), None),
                (dict(part_number="other-0603", value="1.2 pF"), None),
            )
        ):
            f = context()
            f["replacement"].update(change)
            here = self.home / str(index)
            prepare(here, meta=f)
            d = source.capture(here).decision
            with self.subTest(change=change):
                if code:
                    self.assertIn(code, [i["code"] for i in d["issues"]])
                    self.assertEqual("withheld", d["comparison"])
                else:
                    self.assertEqual("confirm_trial", d["action"])
        prepare(self.raw, ABR[:2], load=(-20.3, -30.1))
        d = source.capture(self.raw).decision
        self.assertIn("load_margin", [i["code"] for i in d["issues"]])
        self.assertIsNone(d["candidate"])
        prepare(self.raw, ABR[:2], load=(-60, -90))
        d = source.capture(self.raw).decision
        self.assertEqual("try_series", d["action"])
        self.assertTrue(d["candidate"]["trial_only"])

    def test_readonly_mcp_adapter_does_not_expose_sensitive_fields(self):
        prepare(self.raw, ABR[:2], photos=True)
        before = snapshot(self.home)

        def call(p):
            return execute(self.home, "bench_decision", p)

        r = call(str(self.sidecar.relative_to(self.home)))
        self.assertEqual(r["action"], "try_series")
        self.assertFalse(r["project_verified"] or r["assignment"])
        for key in (
            "cal-k",
            "instrument-k",
            "board-k",
            "load-k",
            "sha256",
            str(self.home),
            "lot-k",
            "support",
        ):
            self.assertNotIn(key, json.dumps(r, ensure_ascii=False))
        self.assertEqual(before, snapshot(self.home))
        for name in (
            "../other/revb-evidence.json",
            str(self.sidecar),
            self.raw.name + "/A1.s1p",
        ):
            with self.assertRaisesRegex(ValueError, "Check revb-evidence"):
                call(name)
        self.sidecar.write_text('{"unknown":1}', encoding="ascii")
        with self.assertRaisesRegex(ValueError, "Check revb-evidence"):
            call(str(self.sidecar.relative_to(self.home)))

    def test_cli_status_and_no_silent_overwrite(self):
        cmd = [
            sys.executable,
            "-B",
            str(ROOT / "scripts/bench_report.py"),
            str(self.out),
            "--demo",
        ]
        first = subprocess.run(cmd, capture_output=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        status = read(self.out / "status.json")
        self.assertEqual(status["message"], "synthetic / consistent / confirm_trial")
        before = snapshot(self.out)
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        self.assertEqual(before, snapshot(self.out))


if __name__ == "__main__":
    unittest.main()
