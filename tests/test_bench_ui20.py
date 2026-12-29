"""Optional browser-DOM exercise of the actual standalone page and its downloaded files."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

from test_bench_report20 import ABR, context, prepare, snapshot
from test_bench_precision20 import exports
import bench_archive
import bench_report

DRIVER = Path(__file__).with_name("bench_ui.cjs")


@unittest.skipUnless(shutil.which("node"), "Node.js for the DOM exercise")
class OfflineWorkspace(unittest.TestCase):
    def test_downloads_privacy_changed_edits_and_progressive_measurements(self):
        ready = subprocess.run(
            ["node", "-e", "require.resolve('jsdom')"],
            cwd=DRIVER.parent,
            capture_output=True,
            timeout=15,
        )
        if ready.returncode:
            self.skipTest("Optional DOM tests require jsdom. See eval/README.md")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name, values in [
                ("direct", ABR[:2]),
                ("ok", (-12.5, -12.4)),
                ("withheld", (-10.1, -9.9, *ABR[2:])),
                ("full", ABR),
            ]:
                metadata = context() | {
                    "board_id": "DECK#01 </script><b>板号</b>",
                    "instrument": "本地仪器-7",
                }
                prepare(base / name, values, meta=metadata, photos=True)
            exports(base / "rounded", "MA", ["0.316"] * 2)
            exports(
                base / "coarse-phase",
                "MA",
                ["0.25000"] * 2,
                angles={"A1": "0.00", "A2": "23"},
            )
            exports(
                base / "rounding-change", "DB", ["-8", "-8", "-9", "-9", "-8", "-8"]
            )
            before = snapshot(base / "full")
            expected = bench_report.build(
                base / "cli", folder=base / "full", local=True, archive_raw=True
            )
            result = subprocess.run(
                ["node", str(DRIVER), str(bench_report.VIEWER), str(base)],
                text=True,
                encoding="utf8",
                capture_output=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(snapshot(base / "full"), before)
            # The README preview must follow the actual synthetic report export.
            expected_svg = DRIVER.parents[1] / "examples/v2.0/bench-demo.svg"

            def plot(path):
                root = ElementTree.parse(path).getroot()
                return (
                    [el.text for el in root.findall("{*}text")],
                    [el.attrib["points"] for el in root.findall("{*}polyline")],
                )

            self.assertEqual(plot(expected_svg), plot(base / "RevB-synthetic.svg"))
            with bench_archive.unpack(base / "from-js.zip") as folder:
                actual = bench_report.capture(folder)
                self.assertEqual(actual.decision, expected["decision"])
                self.assertEqual(actual.facts, expected["facts"])
