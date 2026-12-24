"""Relative output paths must survive openEMS changing its working directory."""

import contextlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from antenna import save  # noqa: E402


class ReferencePaths(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_reference_relative_path(self):
        from unittest.mock import patch
        from reference_boards import run as solve

        def worker(args, **opts):
            folder = Path(args[4])
            self.assertTrue(folder.is_absolute())
            save(folder / "candidate.json", {"score": -15})
            opts["stdout"].write(
                b"RunFDTD: end-criteria of -40.00dB reached after 10 timesteps (-41.00dB)\n"
            )
            return type("Process", (), dict(returncode=0))

        with (
            contextlib.chdir(self.root),
            patch("reference_boards.subprocess.run", side_effect=worker),
        ):
            solve("DN007-ear", Path("relative"))
        self.assertTrue((self.root / "relative/result.json").exists())
