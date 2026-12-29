"""Private capture archive contains only selected evidence and must replay from bytes."""

import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from test_bench_report20 import ABR, prepare, snapshot
import bench_archive as bundle
import bench_input
import bench_report


class Originals(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.source = self.home / "raw"
        self.doc = prepare(self.source, photos=True)
        self.output = self.home / "first"
        self.archive = self.output / bundle.NAME

    def test_only_explicit_local_export_includes_exact_originals(self):
        (self.source / "private unrelated.pdf").write_bytes(b"unrelated")
        (self.source / "not-in-scope.jpg").write_bytes(b"unrelated")
        before = snapshot(self.source)
        with self.assertRaises(ValueError):
            bench_report.build(self.output, folder=self.source, archive_raw=True)
        with self.assertRaises(ValueError):
            bench_report.build(self.output, demo=True, local=True, archive_raw=True)
        data = bench_report.build(
            self.output, folder=self.source, local=True, archive_raw=True
        )
        self.assertEqual(snapshot(self.source), before)
        with ZipFile(self.archive) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 11)
            for name in z.namelist():
                if name == bench_input.EVIDENCE:
                    self.assertEqual(json.loads(z.read(name)), self.doc)
                else:
                    self.assertEqual(z.read(name), (self.source / name).read_bytes())
        share = bench_report.build(self.home / "replay", folder=self.archive)
        self.assertEqual(share["decision"], data["decision"])
        self.assertTrue(share["redacted"])
        self.assertFalse((self.home / "replay" / bundle.NAME).exists())
        self.assertEqual(snapshot(self.source), before)

    def test_unknown_compressed_and_linked_entries_never_extract_to_user_paths(self):
        archive = self.home / "bad.zip"
        source = self.source
        target = self.home / "rejected"
        link = ZipInfo("assembly.jpg")
        link.external_attr = 0o120777 << 16
        for name, compression in [
            ("../overshoot", 0),
            ("drive/file", 0),
            ("A2.S1P", 0),
            ("assembly.png", ZIP_DEFLATED),
            (link, 0),
            ("script.cmd", 0),
            ("revb-evidence.json", 0),
        ]:
            with self.subTest(name=name):
                with ZipFile(archive, "w") as z:
                    for file in ("A1.s1p", "A2.s1p"):
                        z.write(source / file, file)
                    z.writestr(name, b"/private", compress_type=compression)
                with self.assertRaises((ValueError, UnicodeError)):
                    bench_report.build(target, folder=archive)
                self.assertFalse(target.exists())
                self.assertFalse((self.home / "overshoot").exists())
        archive.write_bytes(b"not a zip")
        with self.assertRaisesRegex(ValueError, "Invalid RevB archive"):
            bench_report.build(target, folder=archive)
        self.assertFalse(target.exists())

    def test_changed_original_after_assessment_aborts_archive(self):
        data = bench_input.capture(self.source)
        changed = self.source / "L2.s1p"
        changed.write_bytes(changed.read_bytes() + b"! modified\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            bundle.archive(self.home / "local.zip", data, self.source)
        self.assertFalse((self.home / "local.zip").exists())
        with self.assertRaises(ValueError):
            bench_report.build(
                self.output, folder=self.source, local=True, archive_raw=True
            )
        self.assertFalse(self.output.exists())

    def test_original_export_is_exclusive_and_cannot_have_trailing_data(self):
        data = bench_input.capture(self.source)
        archive = self.home / "original.zip"
        bundle.archive(archive, data, self.source)
        original = archive.read_bytes()
        with self.assertRaises(FileExistsError):
            bundle.archive(archive, data, self.source)
        self.assertEqual(archive.read_bytes(), original)
        for modified in (original + b"stale", b"other" + original):
            archive.write_bytes(modified)
            with self.assertRaises(ValueError):
                with bundle.unpack(archive):
                    self.fail("Unexpected bytes in archive")

    def test_incomplete_stage_is_still_readable_but_no_trial_follows(self):
        raw = self.home / "early"
        prepare(raw, ABR[:2], load=())
        original = bench_report.build(
            self.output, folder=raw, local=True, archive_raw=True
        )
        self.assertIsNone(original["decision"]["candidate"])
        with bundle.unpack(self.archive) as inputs:
            self.assertEqual(len(list(inputs.iterdir())), 3)
            self.assertEqual(bench_input.capture(inputs).decision, original["decision"])
        self.assertFalse(inputs.exists())
        with self.assertRaisesRegex(ValueError, "plane"):
            bench_report.build(self.home / "wrong", folder=self.archive, plane="J1")


if __name__ == "__main__":
    unittest.main()
