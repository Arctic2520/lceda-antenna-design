"""Regression checks for the standalone Skill and the repository documentation."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "scripts/setup_windows.py"


class SkillInstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / "天线 skill"

    def command(self, *args, status=0, home=None):
        env = os.environ.copy()
        for key in ("ANTENNA_SKILL_HOME", "ANTENNA_PY"):
            env.pop(key, None)
        if home is not None:
            env["ANTENNA_SKILL_HOME"] = str(home)
        # The offline entry points must work without user packages or site-packages.
        p = subprocess.run(
            [sys.executable, "-E", "-B", "-S", "-X", "utf8", *map(str, args)],
            cwd=self.root,
            env=env,
            text=True,
            encoding="utf8",
            capture_output=True,
            timeout=45,
        )
        self.assertEqual(p.returncode, status, (p.stdout, p.stderr))
        return p.stdout

    def check_links(self, root, documents):
        for doc in documents:
            body = re.sub(r"```.*?```", "", doc.read_text("utf8"), flags=re.S)
            for link in re.findall(r"\]\(([^\s)]+)\)", body):
                url = urlsplit(link.strip("<>"))
                if url.scheme or url.netloc or not url.path:
                    continue
                target = (doc.parent / unquote(url.path)).resolve()
                with self.subTest(document=doc.relative_to(root), link=link):
                    self.assertTrue(target.is_relative_to(root.resolve()))
                    self.assertTrue(target.exists())

    def test_repository_links(self):
        self.check_links(ROOT, ROOT.glob("*.md"))
        for folder in ("examples", "references", "scripts", "eval"):
            self.check_links(ROOT, (ROOT / folder).rglob("*.md"))

    def test_install_without_solver_and_read_sample(self):
        self.command(SETUP, "--skill-only", self.dest, home=self.root / "old-skill")
        self.assertEqual([self.dest], list(self.root.iterdir()))
        self.check_links(self.dest, self.dest.rglob("*.md"))
        scripts = self.dest / "scripts"
        check = self.command(scripts / "doctor.py", "--profile", "skill", "--json")
        self.assertTrue(json.loads(check)["ready"])
        # Use a workspace outside the install, as a real MCP client would.
        sample = self.dest / "examples/v1.7/pi/direct.s1p"
        (self.root / "board.s1p").write_bytes(sample.read_bytes())
        data = self.command(
            "-c",
            "import sys, json; sys.path.insert(0, sys.argv[1]); "
            "from toolkit import execute; "
            "print(json.dumps(execute('.', 'pi_sites', 'board.s1p')))",
            scripts,
        )
        result = json.loads(data)
        self.assertEqual(result["kind"], "simulation")
        self.assertEqual(result["assignment"], {})
        self.assertEqual(len(result["candidates"]), 3)
        self.command(scripts / "rf_example.py", "ws63", "clear")
        self.command(
            scripts / "rf_example.py", "ws63", "blocked", "--mode", "keepout", status=3
        )
        for name, ok in (("clear", True), ("blocked", False)):
            report = self.root / name / "review"
            self.assertTrue((report / "board1.html").is_file())
            board = json.loads((report / "board1.json").read_text("utf8"))
            self.assertEqual(board["interface_check"]["ok"], ok)
        self.assertIn("gnd-via", board["interface_check"]["reason"])

    def test_missing_sample_is_reported_and_copy_is_not_published(self):
        self.command(SETUP, "--skill-only", self.dest)
        sample = self.dest / "examples/v1.7/pi/direct.s1p"
        sample.rename(sample.with_suffix(".bak"))
        check = self.command(
            self.dest / "scripts/doctor.py", "--profile", "skill", "--json", status=1
        )
        self.assertFalse(json.loads(check)["ready"])
        self.assertIn("examples/v1.7/pi/direct.s1p", check)
        self.command(
            self.dest / "scripts/setup_windows.py", "--skill-only", "copy", status=1
        )
        self.assertEqual([self.dest], list(self.root.iterdir()))

    def test_offline_options_and_existing_directories(self):
        self.command(SETUP, "--skill-only", self.dest, "--pi", status=2)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        marker = self.dest / "SKILL.md"
        marker.write_text("local", encoding="utf8")
        self.command(SETUP, "--skill-only", self.dest, status=1)
        self.assertEqual(marker.read_text("utf8"), "local")
        self.assertEqual(list(self.dest.iterdir()), [marker])
