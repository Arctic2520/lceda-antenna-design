"""Offline regression tests for the review scenarios and the failure paths."""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import antenna  # noqa: E402
import doctor  # noqa: E402
import screening  # noqa: E402
import setup_windows  # noqa: E402


class Scenarios(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.out = self.base / "run"
        self.config = ROOT / "assets" / "sle_23mm.json"
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_cases(self):
        for asset, want in [("nearlink_sle", 3), ("sle_23mm", 2), ("sle_16mm", 0)]:
            p = antenna.read(ROOT / "assets" / (asset + ".json"))
            rows = screening.plan(p, p.pop("scan"))
            self.assertEqual(len(rows), 3)
            self.assertEqual(sum(r["status"] == "eligible" for r in rows), want)
            if want < 3:
                self.assertIn("24 mm", rows[2]["reason"])

    def test_plan_only(self):
        with patch("antenna.subprocess.run") as solver:
            antenna.run(self.config, self.out, True)
            solver.assert_not_called()
        self.assertFalse((self.out / "case00").exists())
        self.assertIn(
            "保留 2 组", (self.out / "screening.md").read_text(encoding="utf8")
        )
        with self.assertRaises(FileExistsError):
            antenna.run(self.config, self.out, True)
        with self.assertRaisesRegex(ValueError, "没有已选"):
            antenna.verified_case(self.out)

    def test_full_rejection(self):
        with patch("antenna.subprocess.run") as solver:
            with self.assertRaisesRegex(ValueError, "没有可行"):
                antenna.run(ROOT / "assets/sle_16mm.json", self.out)
            solver.assert_not_called()
        self.assertEqual(
            {x.name for x in self.out.iterdir()},
            {"screening.json", "screening.md", "config.json"},
        )

    def test_invalid_scans(self):
        p = antenna.read(self.config)
        for scan in [
            {"tail_mm": []},
            {"tail_mm": [True]},
            {"a": [2]},
            {"tail_mm": list(range(65))},
        ]:
            with self.assertRaises(ValueError):
                screening.plan(p, scan)

    def test_convergence(self):
        log = "RunFDTD: end-criteria of -40.00dB reached"
        self.assertTrue(screening.converged(log))
        self.assertTrue(screening.converged(log.replace("-40", "-50")))
        self.assertFalse(screening.converged(log.replace("-40", "-30")))
        self.assertFalse(
            screening.converged(log + "\nRunFDTD: maximum number of steps reached")
        )

    def test_no_ranking(self):
        for code, status in [(1, "solver_error"), (0, "convergence_unconfirmed")]:
            out = self.base / status
            with patch(
                "antenna.subprocess.run",
                return_value=subprocess.CompletedProcess([], code),
            ):
                with self.assertRaisesRegex(RuntimeError, status):
                    antenna.run(self.config, out)
            self.assertEqual(antenna.read(out / "execution.json")[0]["status"], status)
            self.assertFalse((out / "selection.json").exists())
            with self.assertRaisesRegex(ValueError, "禁止绘图"):
                antenna.verified_case(out / "case00")

    def test_threshold(self):
        p = {"s11_limit_db": -10}
        self.assertIn("余量 0.00", antenna.match_verdict(p, -10))
        self.assertIn("超出 2.39", antenna.match_verdict(p, -7.61))
        self.assertIn("未指定", antenna.match_verdict({}, -15))
        with self.assertRaises(ValueError):
            antenna.match_verdict({"s11_limit_db": 10}, -12)

    def test_bad_archive(self):
        src = self.base / "wrong.zip"
        src.write_bytes(b"not the expected package")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            setup_windows.ems_bundle(self.base, src)
        self.assertFalse((self.base / "ems").exists())

    def test_preserve_skill(self):
        with self.assertRaises(FileExistsError):
            setup_windows.install_skill(self.base)

    def test_missing_eda(self):
        with patch("doctor.locate_eda", return_value=None):
            data = doctor.check("eda")
        self.assertFalse(data["ready"])
        self.assertIn("LCEDA_CLI", data["checks"][-1]["fix"])
