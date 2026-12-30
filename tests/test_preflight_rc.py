"""Synthetic VNA exports exercise per-file recovery and the conservative stop rules."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_bench_report20 import ABR, prepare, snapshot, write
from test_decision20 import create, wave, context
import bench_input
import bench_preflight as check
import bench_review
import bench_archive


def rows(data):
    return {r["slot"]: r for r in data["files"]}


def issues(data):
    return {r["code"]: r for r in data["issues"]}


class FileReview(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.home / "本机原件 01"
        self.note = self.folder / bench_input.EVIDENCE

    def run_check(self, **options):
        before = snapshot(self.folder)
        data = check.preflight(self.folder, **options)
        self.assertEqual(snapshot(self.folder), before)
        self.assertEqual(data["assignment"], {})
        self.assertFalse(data["calibration_verified"])
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False)
        for value in (
            "board-k",
            "load-k",
            "cal-k",
            "instrument-k",
            "fixture-k",
            "lot-k",
            "本机原件",
            "sha256",
            "part_number_unknown",
            "GRM188",
        ):
            self.assertNotIn(value, raw)
        return data

    def test_unknown_plane_and_immediate_no_solder_baseline(self):
        create(self.folder, (-12.1, -12.2))
        d = self.run_check()
        self.assertIn("plane_required", issues(d))
        self.assertIsNone(d["decision"])
        self.assertEqual(set(rows(d)), {"A1", "A2", "L1", "L2"})
        d = self.run_check(plane="SMA")
        self.assertEqual(d["status"], "incomplete")
        self.assertIn("board_id", d["missing_fields"])
        self.assertEqual(rows(d)["L1"]["status"], "review")
        self.assertIn("load_unknown", issues(d))
        self.assertEqual(
            rows(check.preflight(scenario="calibration"))["L1"]["status"], "repeat"
        )
        self.assertIsNone(rows(d)["L1"]["plane"])
        prepare(self.folder, (-12.1, -12.2))
        d = self.run_check()
        self.assertEqual(d["status"], "ready")
        self.assertEqual(d["decision"]["action"], "keep_link")
        self.assertFalse(d["issues"] or d["missing_fields"])
        self.assertEqual(rows(d)["A1"]["points"], 201)
        self.assertEqual(rows(d)["A1"]["printed_step"], [1e-10, 1e-8])
        self.assertEqual(rows(d)["A1"]["worst_mhz"], 2480)
        self.assertEqual(rows(d)["L2"]["status"], "keep")

    def test_diagnoses_multiple_failures_in_one_pass_with_physical_line_numbers(self):
        create(self.folder, ABR[:2])
        a = self.folder / "A1.s1p"
        a.write_text(
            "! source\n\n# MHz S DB R 50\n2402 -12 4\n! comment\n2403 xxxx 3\n",
            encoding="ascii",
        )
        b = self.folder / "A2.s1p"
        b.write_text(wave(-12, 5).replace("MHz", "kHz"), encoding="ascii")
        (self.folder / "L1.s1p").unlink()
        d = self.run_check(plane="SMA")
        self.assertIsNone(d["decision"])
        self.assertEqual(d["status"], "reexport")
        self.assertEqual(issues(d)["number"]["line"], 6)
        self.assertEqual(issues(d)["unit"]["line"], 2)
        self.assertEqual(issues(d)["missing"]["slots"], ["L1"])
        self.assertEqual(rows(d)["L2"]["status"], "keep")
        self.assertEqual(rows(d)["A2"]["unit"], "KHZ")
        self.assertEqual(rows(d)["A1"]["status"], "export")

    def test_nonfinite_and_nonpassive_input_cannot_reach_decision(self):
        create(self.folder, ABR[:2])
        for code, text in [
            ("header", "! none\n"),
            ("number", "# MHz S RI R 50\n2402 inf 0"),
            ("structure", "[Version] 2.0\n# MHz S DB R 50\n[End]"),
            ("short", "# MHz S RI R 50\n2402 .1 0"),
            ("reflection", "# MHz S DB R 50\n2402 0 0"),
            ("order", "# MHz S RI R 50\n2402 .1 0\n2402 .1 0"),
            ("reference", wave(-12, 4).replace("R 50", "R 75")),
            ("band", wave(-12, 4, bounds=(2410, 2475))),
            ("sample", "! SYNTHETIC\n" + wave(-12, 4)),
        ]:
            with self.subTest(code=code):
                (self.folder / "A2.s1p").write_text(text, encoding="ascii")
                d = self.run_check(plane="SMA")
                self.assertEqual(issues(d)[code]["slots"], ["A2"])
                self.assertIsNone(d["decision"])

    def test_incomplete_pair_does_not_hide_fault_in_another_pair(self):
        create(self.folder, ABR[:4], phase=[0, 80, 1, 2, 3, 4])
        (self.folder / "B1.s1p").unlink()
        d = self.run_check(plane="J1")
        self.assertEqual(issues(d)["missing"]["slots"], ["B1"])
        self.assertEqual(issues(d)["phase_repeat"]["slots"], ["A1", "A2"])
        self.assertEqual(issues(d)["phase_repeat"]["mhz"], [2480.0])
        self.assertEqual(rows(d)["A1"]["status"], "repeat")
        self.assertEqual(rows(d)["B2"]["status"], "keep")
        self.assertIsNone(d["decision"])

    def test_rounded_and_edge_errors_on_each_original_grid(self):
        create(self.folder, ABR[:2])
        body = "# MHz S MA R 50\n" + "".join(
            f"{2402 + i * 0.5} 0.316 0.0000\n" for i in range(157)
        )
        (self.folder / "A1.s1p").write_text(body, encoding="ascii")
        (self.folder / "A2.s1p").write_text(wave(-10, 1), encoding="ascii")
        d = self.run_check(plane="SMA")
        self.assertEqual(issues(d)["boundary"]["mhz"], [2480.0])
        self.assertEqual(issues(d)["rounding"]["slots"], ["A1"])
        self.assertIn("file_grid", issues(d))
        self.assertLess(rows(d)["A1"]["printed_bounds_db"][0], -10)
        self.assertGreater(rows(d)["A1"]["printed_bounds_db"][1], -10)
        create(self.folder, ABR[:2], bounds=(2390.1, 2490.1), n=51)
        d = self.run_check(plane="SMA")
        self.assertIn("coarse", issues(d))
        self.assertEqual(issues(d)["edge"]["mhz"], [2402, 2480])

    def test_duplicate_even_when_reformatted_and_cross_role(self):
        create(self.folder, ABR[:2])
        b = (self.folder / "A1.s1p").read_text(encoding="ascii")
        (self.folder / "L2.s1p").write_text("! duplicate\n" + b, encoding="ascii")
        d = self.run_check(plane="SMA")
        self.assertEqual(issues(d)["duplicate"]["slots"], ["L2", "A1"])
        self.assertIsNone(d["decision"])
        self.assertEqual(rows(d)["A2"]["status"], "keep")

    def test_record_cannot_supply_missing_sweeps_or_override_plane(self):
        prepare(self.folder)
        d = self.run_check(plane="J1")
        self.assertIn("binding", issues(d))
        for key in ("R1", "R2"):
            (self.folder / (key + ".s1p")).unlink()
        d = self.run_check()
        self.assertEqual(rows(d)["R1"]["status"], "missing")
        self.assertEqual(issues(d)["binding"]["slots"], ["R1", "R2"])
        self.assertIsNone(d["decision"])

    def test_record_change_and_stale_approval_stop_the_check(self):
        doc = prepare(self.folder, ABR[:2])
        original = check.capture

        def changed(*args, **kw):
            current = original(*args, **kw)
            doc["facts"]["calibration_id"] = "another"
            write(self.note, doc)
            return current

        with patch.object(check, "capture", changed):
            d = check.preflight(self.folder)
        self.assertIn("changed_input", issues(d))
        self.assertIsNone(d["decision"])
        d = self.run_check()
        self.assertIn("calibration_changed", issues(d))
        self.assertEqual(d["decision"]["action"], "retest")

    def test_file_changed_after_capture_never_retains_advice(self):
        original = check.capture
        for name in ("A1.s1p", "revb-evidence.json"):
            with self.subTest(name=name):
                prepare(self.folder, ABR[:2])

                def changed(*args, **kw):
                    data = original(*args, **kw)
                    file = self.folder / name
                    if name.endswith(".s1p"):
                        file.write_bytes(file.read_bytes() + b"! new data\n")
                    else:
                        file.unlink()
                    return data

                with patch.object(check, "capture", changed):
                    result = check.preflight(self.folder)
                self.assertIn("changed_input", issues(result))
                self.assertIsNone(result["decision"])

    def test_archive_equivalent_and_owner_data_redacted(self):
        prepare(
            self.folder,
            meta=context() | {"instrument": "<script>test</script>"},
            photos=True,
        )
        path = self.home / "original.zip"
        bench_archive.archive(
            path, bench_input.capture(self.folder), folder=self.folder
        )
        d = self.run_check()
        self.assertEqual(check.preflight(path), d)
        self.assertNotIn("script", json.dumps(d))
        self.assertEqual(d["decision"]["comparison"], "improved")

    def test_all_ten_demonstrations_preserve_issues_and_quantities(self):
        for name in check.SCENARIOS:
            d = check.preflight(scenario=name)
            self.assertEqual(d["source"], "synthetic")
            self.assertEqual(
                d["decision"], bench_review.conclusion(bench_input.example(name))
            )
            self.assertEqual(
                {v["code"] for v in d["decision"]["issues"]}, set(issues(d))
            )
            if name == "motion":
                from bench_session import demo_curve

                first = demo_curve(0, "motion")
                second = demo_curve(1, "motion")
                _, peak = max(
                    (abs(a - b), f)
                    for (f, a), (_, b) in zip(first, second)
                    if 2402 <= f <= 2480
                )
                self.assertEqual(issues(d)["phase_repeat"]["mhz"], [peak])
        with self.assertRaises(ValueError):
            check.preflight(self.folder, scenario="keep")
