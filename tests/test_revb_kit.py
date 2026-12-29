"""Offline RevB package, with optional verification against a local released board."""

from hashlib import sha256
from html.parser import HTMLParser
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from urllib.parse import unquote, urlsplit
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import revb_kit as kit  # noqa:E402
import fixture_view  # noqa:E402
from antenna import read, save  # noqa:E402


class LocalLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        link = dict(attrs).get("href")
        if link and not urlsplit(link).scheme:
            self.hrefs.append(unquote(urlsplit(link).path))


class Kit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_sidecars_required_even_for_the_approved_digest(self):
        p = self.tmp / "source"
        p.mkdir()
        z = p / kit.ZIP
        z.write_bytes(b"test fixture")
        ref = dict(sha256=sha256(z.read_bytes()).hexdigest())
        with self.assertRaisesRegex(ValueError, "evidence"):
            fixture_view.reviewed_board(z, ref, require_evidence=True)
        save(p / "fabrication.json", ref)
        save(p / "geometry.json", {})
        save(p / "readback.json", dict(details=None, **{"pass": True}))
        with self.assertRaisesRegex(ValueError, "readback"):
            fixture_view.reviewed_board(z, ref, require_evidence=True)

    def test_outputs_must_be_fresh_and_not_mix_with_inputs(self):
        a = self.tmp / "archive" / "a.zip"
        p = self.tmp / "board" / "project.eprj3"
        for out in (a.parent / "kit", p.parent / "child"):
            with self.assertRaisesRegex(ValueError, "separate"):
                kit.build(a, p, out)
            self.assertFalse(out.exists())
        with self.assertRaises(FileExistsError):
            kit.build(a, p, self.tmp)
        with (
            patch("revb_kit.manual_project", return_value="legacy"),
            self.assertRaisesRegex(ValueError, "RevB"),
        ):
            kit.build(a, p, self.tmp / "out")

    @unittest.skipUnless(
        os.getenv("ANTENNA_REVB_DIR") and importlib.util.find_spec("shapely"),
        "original RevB export",
    )
    def test_build_complete_local_kit_and_reject_changed_evidence(self):
        ref = Path(os.environ["ANTENNA_REVB_DIR"])
        src = self.tmp / "实际样板"
        src.mkdir()
        for k in [*kit.EVIDENCE, kit.ZIP]:
            shutil.copyfile(ref / k, src / k)
        project = next((ref / "project").glob("*.eprj3"))
        (src / "project/pcb").mkdir(parents=True)
        shutil.copyfile(project, src / "project" / project.name)
        for board in (ref / "project/pcb").glob("*.epcb2"):
            shutil.copyfile(board, src / "project/pcb" / board.name)
        (src / "project/extra.txt").write_text("not part of a board")
        project = src / "project" / project.name
        out = self.tmp / "便携测试包"
        data = kit.build(src / kit.ZIP, project, out)
        self.assertEqual(data, read(out / "kit.json"))
        self.assertFalse(data["measured"] or data["assignment"])
        self.assertEqual((data["pads"], data["plated_vias"]), (9, 5))
        self.assertEqual(data["gap_mm"], dict(P1=0.8, P2=0.8, S1=0.8))
        self.assertEqual(
            data["gerber_sha256"],
            read(ROOT / "examples/v1.7/pi/fabrication.json")["sha256"],
        )
        self.assertFalse((out / "project/extra.txt").exists())
        for file, stamp in data["files"].items():
            path = out / file
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), stamp)
            if file.endswith(".html"):
                reader = LocalLinks()
                text = path.read_text(encoding="utf8")
                reader.feed(text)
                self.assertNotIn(str(self.tmp), text)
                for link in reader.hrefs:
                    self.assertTrue(
                        (path.parent / link).resolve().is_relative_to(out.resolve())
                    )
                    self.assertTrue((path.parent / link).is_file(), (file, link))
        doc = read(src / "readback.json")
        doc["pass"] = False
        save(src / "readback.json", doc)
        new = self.tmp / "bad"
        with self.assertRaisesRegex(ValueError, "readback"):
            kit.build(src / kit.ZIP, project, new)
        self.assertFalse(new.exists())
