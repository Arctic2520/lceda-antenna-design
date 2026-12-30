"""Independent synthetic recordings. No comparison may reassign a sweep across batches."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_bench_report20 import ABR, prepare, snapshot, write
from test_decision20 import context
from bench_session import digest
import bench_batches as batches
import bench_input
import bench_archive


def sample(folder, batch, *, meta=None, values=None, **opts):
    n = batch
    facts = context()
    facts.update(calibration_id=f"cal-{n}", load_calibration_id=f"cal-{n}")
    facts.update(meta or {})
    return prepare(
        folder,
        values or [v - 0.014 * n for v in ABR],
        meta=facts,
        load=(-32.4 - n * 0.02, -32.5 - n * 0.02),
        **opts,
    )


def codes(result):
    return {i["code"] for i in result["issues"]}


class BatchCheck(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.home / "private"
        self.a = self.source / "unit 01"
        self.b = self.source / "unit 02"
        self.c = self.source / "unit 03"
        self.output = self.home / "result"

    def observe(self, *paths):
        before = snapshot(self.source)
        d = batches.review(paths)
        self.assertEqual(snapshot(self.source), before)
        self.assertFalse(d["merged"] or d["assignment"] or d["calibration_verified"])
        text = json.dumps(d, ensure_ascii=False, allow_nan=False)
        for s in (
            "cal-",
            "unit ",
            "board-k",
            "load-k",
            "operator",
            "part-01",
            "sha256",
            "improvement_db",
            "observed_change",
            "candidate",
            "lot-k",
            "cable-k",
        ):
            self.assertNotIn(s, text)
        return d

    def test_two_calibrations_different_fixture_plane_grid_and_assembly(self):
        sample(self.a, 1, values=(-12.34, -12.33))
        sample(
            self.b,
            2,
            meta=dict(
                fixture="cable-two",
                posture="hand",
                plane="J1",
                load_plane="J1",
                instrument="operator",
                ufl_mating_count=4,
            ),
            n=101,
            bounds=(2402, 2480),
        )
        d = self.observe(self.a, self.b)
        self.assertEqual(d["status"], "separate")
        self.assertEqual(
            [x["decision"]["action"] for x in d["batches"]],
            ["keep_link", "confirm_trial"],
        )
        cols = d["differences"][0]["fields"]
        for k in [
            "instrument",
            "calibration_id",
            "fixture",
            "posture",
            "plane",
            "ufl_mating_count",
            "load_plane",
            "grid",
            "stage",
            "part_number",
            "lot",
        ]:
            self.assertIn(k, cols)
        d2 = self.observe(self.b, self.a)
        self.assertEqual(
            [v["decision"] for v in d2["batches"]],
            [v["decision"] for v in d["batches"][::-1]],
        )
        self.assertEqual(cols, d2["differences"][0]["fields"])

    def test_same_calibration_and_different_board_suppress_actionable_results(self):
        sample(self.a, 1)
        new = "  ＣＡＬ-１  "
        sample(self.b, 2, meta=dict(calibration_id=new, load_calibration_id=new))
        sample(self.c, 3, meta=dict(board_id="other-board"))
        for second, code in [(self.b, "calibration"), (self.c, "board")]:
            d = self.observe(self.a, second)
            self.assertEqual(codes(d), {code})
            self.assertEqual(d["status"], "blocked")
            self.assertEqual([r["decision"] for r in d["batches"]], [None, None])

    def test_reformatted_curve_shared_between_second_and_third_only(self):
        sample(self.a, 1)
        sample(self.b, 2)
        third = sample(self.c, 3)
        file = self.c / "A1.s1p"
        file.write_bytes(b"! alternate export\n" + (self.b / "A1.s1p").read_bytes())
        third["digests"]["A1"] = digest(file)
        write(self.c / bench_input.EVIDENCE, third)
        d = self.observe(self.a, self.b, self.c)
        self.assertEqual(
            d["issues"], [dict(code="reuse", batches=[2, 3], slots=["A1"])]
        )
        self.assertTrue(d["batches"][0]["decision"])
        self.assertFalse(any(r["decision"] for r in d["batches"][1:]))

    def test_unbound_incomplete_and_substituted_records_cannot_fill_another_batch(self):
        sample(self.a, 1)
        note = sample(self.b, 2, meta=dict(calibration_id="", load_calibration_id=""))
        self.assertEqual(codes(self.observe(self.a, self.b)), {"unbound"})
        note["facts"].update(calibration_id="other", load_calibration_id="another")
        write(self.b / bench_input.EVIDENCE, note)
        d = self.observe(self.a, self.b)
        self.assertIn("retest", codes(d))
        self.assertEqual(d["batches"][1]["decision"]["action"], "retest")
        (self.b / "R2.s1p").unlink()
        self.assertEqual(codes(self.observe(self.a, self.b)), {"invalid"})
        (self.b / "R2.s1p").write_bytes((self.a / "R2.s1p").read_bytes())
        self.assertEqual(codes(self.observe(self.a, self.b)), {"invalid"})
        with self.assertRaises(ValueError):
            batches.build(self.output, [self.a, self.b], archive_raw=True)
        self.assertFalse(self.output.exists())

    def test_original_change_during_comparison_invalidates_the_affected_result(self):
        sample(self.a, 1)
        sample(self.b, 2)

        def swap(folder):
            if folder == self.b:
                with (self.a / "A1.s1p").open("ab") as f:
                    f.write(b"\n! change")
            return bench_input.capture(folder)

        with patch.object(batches, "capture", swap):
            d = batches.review([self.a, self.b])
        self.assertEqual(codes(d), {"changed"})
        self.assertIsNone(d["batches"][0]["decision"])
        self.assertTrue(d["batches"][1]["decision"])

    def test_optional_private_copies_reproduce_all_inputs_independently(self):
        sample(self.a, 1, photos=True)
        sample(self.b, 2, values=(-8.11, -8.12))
        (self.a / "A1.s1p").rename(self.a / "a1.S1P")
        original = snapshot(self.source)
        d = batches.build(self.output, [self.a, self.b], archive_raw=True)
        self.assertEqual(snapshot(self.source), original)
        files = sorted((self.output / "private").glob("*.zip"))
        self.assertEqual(len(files), 2)
        self.assertEqual(d, self.observe(*files))
        for f, p in zip(files, [self.a, self.b], strict=True):
            with bench_archive.unpack(f) as folder:
                self.assertEqual(
                    bench_input.record(bench_input.capture(folder)),
                    bench_input.record(bench_input.capture(p)),
                )
        html = (self.output / "index.html").read_text(encoding="utf8")
        for s in ["board-k", "instrument-k", "cal-1", "lot-k", "UNIT-TEST-PRIVATE"]:
            self.assertNotIn(s, html)
        with self.assertRaises(FileExistsError):
            batches.build(self.output, [self.a, self.b])
        with self.assertRaises(ValueError):
            batches.build(self.a / "nested", [self.a, self.b])
        self.assertFalse((self.a / "nested").exists())

    def test_only_original_archives_and_real_bound_records_are_admitted(self):
        demo = batches.review(demo=True)
        self.assertEqual(demo["source"], "synthetic")
        self.assertEqual(len(demo["batches"]), 2)
        sample(self.a, 1)
        sample(self.b, 2, meta=dict(kind="file_check"))
        self.assertEqual(codes(self.observe(self.a, self.b)), {"unbound"})
        for paths in [[self.a], [self.a] * 9]:
            with self.assertRaises(ValueError):
                batches.review(paths)
        with self.assertRaises(ValueError):
            batches.review([self.a], demo=True)
        with self.assertRaises(ValueError):
            batches.build(self.output, demo=True, archive_raw=True)
        d = self.observe(self.a, self.b / bench_input.EVIDENCE)
        self.assertIn("invalid", codes(d))
        self.assertFalse(self.output.exists())
