"""Check report integration against the archived models with generated vectors only."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_bench_report20 import ABR, context, prepare, snapshot, write
from bench_session import digest
import bench_input as inputs
import bench_reference
import bench_verify
from bench_report import build, report


class Terminal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.j1 = context() | dict(plane="J1", load_plane="J1")

    def test_missing_evidence_still_produces_a_board_report_without_residuals(self):
        for index, (expected, values, flags) in enumerate(
            [
                ("adapter_included", ABR, dict(photos=True, meta=context())),
                ("undeclared", ABR, dict(meta=self.j1 | dict(kind="file_check"))),
                ("restore_required", ABR[:4], {}),
                ("record_review", ABR, dict(load=(-14, -17))),
                ("calibration_required", ABR, {}),
                ("project_required", ABR, dict(photos=True)),
            ]
        ):
            target = self.home / str(index)
            raw = target / "input"
            prepare(raw, values, **(dict(meta=self.j1) | flags))
            result = build(target / "report", folder=raw, compare_j1=True)
            with self.subTest(expected=expected):
                self.assertEqual(result["reference"], {"status": expected})
                self.assertFalse(result["decision"]["model_compared"])
                self.assertFalse(result["decision"]["calibration_verified"])
                self.assertEqual(result["decision"]["assignment"], {})
        with self.assertRaises(ValueError):
            build(self.home / "synthetic", demo=True, compare_j1=True)

    @unittest.skipUnless(os.environ.get("ANTENNA_REVB_DIR"), "Original RevB project")
    def test_terminal_comparison_is_bound_to_records_and_preserves_the_raw_decision(
        self,
    ):
        board = Path(os.environ["ANTENNA_REVB_DIR"]) / "project/MIFA-PI-0603-RevB.eprj3"
        raw = self.home / "input"
        doc = prepare(raw, meta=self.j1, photos=True)
        source_before = snapshot(raw)
        pcb_before = snapshot(board.parent)
        data = inputs.capture(raw, project=board)
        plain = report(data)
        result = build(self.home / "report", folder=raw, project=board, compare_j1=True)
        page = self.home / "report/index.html"
        self.assertIn("reference", bench_verify.verify(page, folder=raw)["changed"])
        self.assertTrue(
            bench_verify.verify(page, folder=raw, project=board, compare_j1=True)[
                "matches"
            ]
        )
        ref = result["reference"]
        self.assertEqual(ref["status"], "compared")
        self.assertEqual(
            plain["decision"] | {"model_compared": True}, result["decision"]
        )
        self.assertFalse(plain["decision"]["model_compared"])
        self.assertFalse(ref["automatic_validation"] or ref["calibration_verified"])
        self.assertEqual(set(ref["differences"]), {"thirds", "quarters", "fifths"})
        self.assertAlmostEqual(
            ref["differences"]["thirds"]["direct_db"], -6.3879098134, 7
        )
        self.assertAlmostEqual(
            ref["differences"]["thirds"]["series_db"], -16.6838879068, 7
        )
        for values in ref["differences"].values():
            self.assertAlmostEqual(
                values["improvement_residual_db"],
                values["direct_residual_db"] - values["series_residual_db"],
                9,
            )
        self.assertNotIn("lot-k", json.dumps(result))
        self.assertNotIn("board-k", json.dumps(result))
        self.assertEqual(source_before, snapshot(raw))
        self.assertEqual(pcb_before, snapshot(board.parent))
        doc["facts"]["replacement"]["part_number"] = "different-part"
        write(raw / inputs.EVIDENCE, doc)
        check = build(self.home / "other", folder=raw, project=board, compare_j1=True)
        self.assertEqual(check["reference"], {"status": "other_component"})
        self.assertFalse(check["decision"]["model_compared"])

    @unittest.skipUnless(os.environ.get("ANTENNA_REVB_DIR"), "Original RevB project")
    def test_resampled_peak_cannot_change_the_raw_verdict(self):
        project = (
            Path(os.environ["ANTENNA_REVB_DIR"]) / "project/MIFA-PI-0603-RevB.eprj3"
        )
        raw = self.home / "raw"
        doc = prepare(raw, meta=self.j1, photos=True)
        for k, db in (("B1", -9.1), ("B2", -9.15)):
            file = raw / (k + ".s1p")
            rows = file.read_text(encoding="ascii").splitlines()
            pos = next(i for i, s in enumerate(rows) if s.startswith("2441.500000000 "))
            freq, _, phase = rows[pos].split()
            rows[pos] = f"{freq} {db} {phase}"
            file.write_bytes(("\n".join(rows) + "\n").encode("ascii"))
            doc["digests"][k] = digest(file)
        write(raw / inputs.EVIDENCE, doc)
        result = build(
            self.home / "review", folder=raw, project=project, compare_j1=True
        )
        ref = result["reference"]
        self.assertGreater(ref["raw_medians_db"]["B"], -10)
        self.assertLess(ref["common_grid_db"]["B"], -10)
        self.assertIn("grid_changed", ref["flags"])
        self.assertEqual(ref["changed_verdict_count"], 2)
        self.assertEqual([r["slot"] for r in ref["changed_verdicts"]], ["B1", "B2"])
        for row in ref["changed_verdicts"]:
            self.assertEqual(row["raw_peak_mhz"], 2441.5)
        self.assertFalse(result["decision"]["trial_pass"])
        self.assertEqual(result["decision"]["action"], "review_match")

    @unittest.skipUnless(os.environ.get("ANTENNA_REVB_DIR"), "Original RevB project")
    def test_correspondence_break_during_lookup_stops_publication(self):
        board = Path(os.environ["ANTENNA_REVB_DIR"]) / "project/MIFA-PI-0603-RevB.eprj3"
        raw = self.home / "input"
        prepare(raw, meta=self.j1, photos=True)
        other = inputs.capture(raw, project=board)
        other.facts["board_id"] = "different"
        target = self.home / "bad"
        with patch.object(bench_reference, "capture", return_value=other):
            with self.assertRaisesRegex(ValueError, "changed"):
                build(target, folder=raw, project=board, compare_j1=True)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
