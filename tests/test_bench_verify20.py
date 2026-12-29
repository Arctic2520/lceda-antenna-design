"""Check report data against reacquired files without executing old page content."""

import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_bench_browser20 import case, web
from test_bench_report20 import ABR, ROOT, prepare, snapshot, write
import bench_input
import bench_report
import bench_verify


def encoded(p):
    return [p.name, base64.b64encode(p.read_bytes()).decode("ascii")]


class Recheck(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.raw = self.home / "raw"
        self.doc = prepare(self.raw, photos=True)
        self.directory = self.home / "local"
        self.share = self.home / "share"
        self.local = bench_report.build(
            self.directory, folder=self.raw, local=True, archive_raw=True
        )
        self.public = bench_report.build(self.share, folder=self.raw)
        self.zip = self.directory / bench_report.BUNDLE

    def test_html_json_and_archive_are_read_only(self):
        self.assertFalse(bench_verify.equivalent(1, 1.0000000001, "ufl_mating_count"))
        self.assertFalse(bench_verify.equivalent(False, 0))
        self.assertTrue(bench_verify.equivalent([-12.21], [-12.2100001], "db"))
        self.assertFalse(bench_verify.equivalent([-12.21], [-12.210001], "db"))
        before = snapshot(self.home)
        for source, scope in ((self.directory, "local"), (self.share, "share")):
            for original in (self.raw, self.zip):
                for name in ("index.html", "report.json"):
                    self.assertEqual(
                        bench_verify.verify(source / name, folder=original),
                        dict(matches=True, scope=scope, changed=[]),
                    )
        self.assertEqual(snapshot(self.home), before)

    def test_visible_agreement_does_not_prove_identity(self):
        self.doc["facts"]["board_id"] = "different assembly"
        write(self.raw / bench_input.EVIDENCE, self.doc)
        self.assertTrue(
            bench_verify.verify(self.share / "index.html", folder=self.raw)["matches"]
        )
        self.assertEqual(
            bench_verify.verify(self.directory / "index.html", folder=self.raw)[
                "changed"
            ],
            ["facts"],
        )
        a = self.raw / "A1.s1p"
        a.write_bytes(a.read_bytes() + b"! new comment\n")
        with self.assertRaisesRegex(ValueError, "original bytes"):
            bench_verify.verify(self.directory / "report.json", folder=self.raw)

    def test_synthetic_and_full_report_must_match_their_own_inputs(self):
        path = self.home / "demo"
        bench_report.build(path, demo=True, scenario="motion")
        self.assertEqual(
            bench_verify.verify(path / "index.html", demo=True, scenario="motion"),
            dict(matches=True, scope="synthetic", changed=[]),
        )
        self.assertFalse(bench_verify.verify(path / "index.html", demo=True)["matches"])
        self.assertFalse(
            bench_verify.verify(path / "index.html", folder=self.raw)["matches"]
        )
        with self.assertRaises(ValueError):
            bench_verify.verify(path / "index.html", folder=self.raw, demo=True)
        with self.assertRaises(ValueError):
            bench_verify.verify(path / "index.html")

    def test_malformed_record_is_rejected_and_cli_reports_changed_sections_only(self):
        data = self.home / "report.json"
        text = json.dumps(self.public)
        for bad in ("[]", '{"schema":0,' + text[1:], text.replace("true", "NaN", 1)):
            data.write_text(bad, encoding="utf8")
            with self.assertRaises(ValueError):
                bench_verify.verify(data, folder=self.raw)
        self.public["decision"]["action"] = "unknown text from a file"
        self.public["load"]["series"][0]["db"][0] -= 0.5
        self.public["board"]["series"][0]["worst_mhz"] = True
        write(data, self.public)
        self.assertEqual(
            bench_verify.verify(data, folder=self.raw)["changed"],
            ["board", "load", "decision"],
        )
        proc = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                str(ROOT / "scripts/bench_verify.py"),
                str(data),
                "--folder",
                str(self.zip),
            ],
            text=True,
            encoding="utf8",
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("判断和重复性", proc.stdout)
        self.assertNotIn("unknown text", proc.stdout)
        for bad in (bench_verify.OPEN + "{}", "<html></html>", bench_verify.OPEN * 2):
            page = data.with_suffix(".html")
            page.write_text(bad, encoding="utf8")
            with self.assertRaises(ValueError):
                bench_verify.verify(page, folder=self.raw)

    @unittest.skipUnless(shutil.which("node"), "Node.js for browser replay")
    def test_web_and_python_recompute_each_others_exports(self):
        jobs = [
            case(self.raw, prior=encoded(directory / name))
            for directory in (self.share, self.directory)
            for name in ("report.json", "index.html")
        ]
        valid = case(self.raw, full=True, saveHtml=True)
        results = web(self.home, jobs + [valid, valid | dict(local=True)])
        self.assertEqual(
            [r["check"]["scope"] for r in results[:4]],
            ["share", "share", "local", "local"],
        )
        self.assertTrue(all(r["check"]["matches"] for r in results[:4]))
        for item in results[4:]:
            exported = self.home / "from-browser.html"
            exported.write_text(item["html"], encoding="utf8")
            self.assertTrue(bench_verify.verify(exported, folder=self.zip)["matches"])

    @unittest.skipUnless(shutil.which("node"), "Node.js for browser replay")
    def test_replaced_bytes_or_missing_context_do_not_inherit_approval(self):
        prior = self.home / "prior.json"
        selected = case(self.raw, prior=encoded(self.directory / "index.html"))
        extra = (self.raw / "A1.s1p").read_bytes() + b"! another capture\n"
        jobs = [selected | dict(mutate=["A1.s1p", base64.b64encode(extra).decode()])]
        prior.write_text(
            '{"redacted":false,' + json.dumps(self.public)[1:], encoding="ascii"
        )
        jobs.append(case(self.raw, prior=encoded(prior)))
        write(prior, self.public | dict(project_verified=True))
        jobs.append(case(self.raw, prior=encoded(prior)))
        self.public["board"]["series"][1]["db"][16] = 0
        write(prior, self.public)
        jobs.append(case(self.raw, prior=encoded(prior)))
        direct = self.home / "baseline"
        prepare(direct, ABR[:2], photos=True)
        jobs.append(case(direct, prior=encoded(self.share / "index.html")))
        a, b, c, d, e = web(self.home, jobs)
        self.assertIn("error", a)
        self.assertIn("重复字段", b["error"])
        self.assertIn("bench_verify.py", c["error"])
        self.assertEqual(d["check"]["changed"], ["board"])
        self.assertIn("decision", e["check"]["changed"])
