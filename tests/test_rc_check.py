"""Offline reproduction in a fresh directory and archive rejection before copying."""

from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from test_decision20 import ROOT
import rc_check
from rc_package import PackageError, fingerprint, identity, manifest, validate_package

PREFIX = "lceda-antenna-design/"


class Checks(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.archive = self.base / "skill.zip"
        self.sums = self.base / "SHA256SUMS.txt"
        self.local = {"SKILL.md": sha256(b"version one").hexdigest()}

    def write(self, extra=()):
        with ZipFile(self.archive, "w") as bundle:
            bundle.comment = b"1" * 40
            bundle.writestr(PREFIX, "")
            bundle.writestr(PREFIX + "SKILL.md", b"version one")
            bundle.writestr(PREFIX + "tests/test.py", b"raise RuntimeError()")
            for name in extra:
                if isinstance(name, str) and "\\" in name:
                    # ZipInfo normally converts backslashes on Windows. Keep the
                    # original bytes to exercise rejection on both platforms.
                    raw = ZipInfo(name)
                    raw.filename = name
                    name = raw
                bundle.writestr(name, b"must not execute")
        self.sums.write_text(f"{identity(self.archive)}  skill.zip\n", encoding="utf8")

    def test_package_compares_contents_and_digest_without_extracting(self):
        self.write()
        answer = validate_package(self.archive, self.sums, self.local)
        self.assertEqual(answer["files"], 1)
        self.assertEqual(answer["commit"], "1" * 40)
        self.assertEqual(answer["sha256"], identity(self.archive))
        with self.assertRaises(PackageError):
            validate_package(self.archive, self.sums, {"SKILL.md": "2" * 64})
        self.write([PREFIX + "scripts/untracked.py"])
        with self.assertRaises(PackageError):
            validate_package(self.archive, self.sums, self.local)
        self.assertEqual(set(self.base.iterdir()), {self.sums, self.archive})

    def test_ambiguous_zip_names_and_links_are_rejected(self):
        link = ZipInfo(PREFIX + "assets/shortcut")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in (
            "../escaped",
            "other/foo.md",
            PREFIX + "../escaped",
            PREFIX + "/abc",
            PREFIX + "skill.md",
            PREFIX + "SKILL.md.",
            PREFIX + "SKILL.md ",
            PREFIX + "tests/a\\b",
            PREFIX + "tests/a:stream",
            link,
        ):
            with self.subTest(name=str(name)):
                self.write([name])
                with self.assertRaises(PackageError):
                    validate_package(self.archive, self.sums, self.local)
        self.assertEqual(set(self.base.iterdir()), {self.sums, self.archive})

    def test_bad_checksum_list_and_invalid_zip_stop_before_install(self):
        self.write()
        entry = self.sums.read_text(encoding="utf8")
        for record in (
            "",
            "garbage\n",
            entry + entry.upper(),
            entry.replace("skill", "old"),
            "a" * 64 + "  skill.zip\n",
        ):
            with self.subTest(record=record):
                self.sums.write_text(record, encoding="utf8")
                with self.assertRaises(PackageError):
                    validate_package(self.archive, self.sums, self.local)
        with patch.object(
            rc_check,
            "install_skill",
            side_effect=AssertionError("Copied after rejection"),
        ):
            fresh = self.base / "output"
            result = rc_check.build(fresh, archive=self.archive)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["checks"][0]["key"], "archive")
            self.assertIn("SHA-256", result["checks"][0]["detail"])
            self.assertIsNone(result["installed_snapshot"])
            self.assertEqual(
                {p.name for p in fresh.iterdir()}, {"check.json", "index.html"}
            )
            self.assertNotIn(
                str(self.base), (fresh / "index.html").read_text(encoding="utf8")
            )
            self.archive.write_bytes(b"damaged file")
            self.sums.write_text(
                f"{identity(self.archive)}  skill.zip\n", encoding="utf8"
            )
            broken = rc_check.build(self.base / "broken", archive=self.archive)
            self.assertEqual(broken["status"], "failed")
            self.assertIn("ZIP", broken["checks"][0]["detail"])

    def test_refuse_existing_or_misplaced_output(self):
        with self.assertRaises(FileExistsError):
            rc_check.build(self.base)
        with self.assertRaises(ValueError):
            rc_check.build(ROOT / "scripts" / self.base.name)
        with self.assertRaises(ValueError):
            rc_check.build(self.base / "orphan", checksums=self.sums)
        self.assertFalse(list(self.base.iterdir()))

    def test_action_reason_frequency_and_types_are_checked(self):
        expected = dict(action="retest", reason=["motion"], peak=2441.0, accepted=False)
        rc_check.compare(expected | {"peak": 2441 + 1e-11}, expected)
        for delta in (
            {"action": "keep_link"},
            {"reason": ["drift"]},
            {"peak": 2442.0},
            {"peak": float("nan")},
            {"accepted": 0},
            {"extra": 1},
        ):
            with self.subTest(delta=delta), self.assertRaises(rc_check.CheckError):
                rc_check.compare(expected | delta, expected)

    def test_standard_library_only_with_old_active_skill_and_a_space_in_path(self):
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() not in ("PYTHONPATH", "NODE_PATH", "PYTHONHOME")
        }
        env.update(
            PATH=str(self.base),
            ANTENNA_SKILL_HOME=str(self.base / "older"),
            ANTENNA_PY="old-python",
        )
        folder = self.base / "离线 检查"
        source = manifest(ROOT)
        process = subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                "-X",
                "utf8",
                str(ROOT / "scripts/rc_check.py"),
                str(folder),
                "--full",
            ],
            cwd=self.base,
            env=env,
            capture_output=True,
            encoding="utf8",
            timeout=90,
        )
        self.assertEqual(process.returncode, 2, process.stdout + process.stderr)
        data = json.loads((folder / "check.json").read_text(encoding="utf8"))
        self.assertEqual(data["status"], "partial")
        self.assertFalse(
            data["full"]
            or data["measured"]
            or data["solver_runs"]
            or data["board_writes"]
            or data["model_requests"]
        )
        states = {row["key"]: row["status"] for row in data["checks"]}
        self.assertEqual(states["archive"], "not_requested")
        self.assertEqual(states["cli"], "passed")
        for key in ("viewer", "dom", "mcp", "engineering"):
            self.assertEqual(states[key], "missing")
        self.assertEqual(len(data["scenarios"]), 10)
        self.assertEqual(data["source_snapshot"], fingerprint(source))
        self.assertEqual(data["source_snapshot"], data["installed_snapshot"])
        self.assertEqual(manifest(ROOT), source)
        self.assertEqual(manifest(folder / "lceda-antenna-design"), source)
        page = (folder / "index.html").read_text(encoding="utf8")
        self.assertIn("缺少依赖", page)
        self.assertNotIn("host.json", page)
        self.assertNotIn("review/index.html", page)
        self.assertTrue((folder / "checks/motion/index.html").is_file())
        self.assertTrue((folder / "batches/batches.json").is_file())


if __name__ == "__main__":
    unittest.main()
