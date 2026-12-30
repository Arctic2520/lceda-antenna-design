"""Compare the downloaded UI checklists with Python, including partially corrupt sets."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_decision20 import ROOT, create, context, wave
from test_bench_report20 import prepare, ABR, snapshot, write
import bench_input
import bench_preflight as check
import bench_review

DRIVER = Path(__file__).with_name("review_ui.cjs")


def run_viewer(home, cases):
    (home / "checks.json").write_text(json.dumps(cases), encoding="utf8")
    before = snapshot(home)
    r = subprocess.run(
        ["node", str(DRIVER), str(ROOT / "assets/sweep.html"), str(home)],
        cwd=DRIVER.parent,
        encoding="utf8",
        capture_output=True,
        timeout=45,
    )
    if r.returncode or before != snapshot(home):
        raise AssertionError(r.stderr[:800] or "viewer changed a source file")
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "Node.js for the local viewer")
class ReviewViewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if subprocess.run(
            ["node", "-e", "require.resolve('jsdom')"],
            cwd=DRIVER.parent,
            capture_output=True,
            timeout=15,
        ).returncode:
            raise unittest.SkipTest("Optional jsdom dependency")

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def compare(self, actual, expected, path=""):
        if isinstance(expected, dict):
            self.assertEqual(set(actual), set(expected), path)
            for k, v in expected.items():
                self.compare(actual[k], v, path + "." + k)
        elif isinstance(expected, list):
            self.assertEqual(len(actual), len(expected), path)
            for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
                self.compare(a, b, path + "." + str(i))
        elif type(expected) in (float, int):
            self.assertAlmostEqual(actual, expected, delta=1e-9, msg=path)
        else:
            self.assertEqual(actual, expected, path)

    def test_file_by_file_browser_comparison(self):
        d = self.home
        prepare(d / "direct", ABR[:2], photos=True)
        prepare(d / "complete", ABR)
        prepare(d / "diff-plane", ABR[:2], meta=context() | {"load_plane": "J1"})
        prepare(d / "unknown", ABR[:2], meta=context() | {"load_role": "unknown"})
        prepare(d / "edge", ABR[:2], bounds=(2390.25, 2490.25))
        for k in (
            "bad",
            "no-plane",
            "missing",
            "mixed",
            "dup",
            "broken",
            "format",
            "load-only",
            "header",
            "stale",
        ):
            create(d / k, ABR[:2])
        (d / "missing/A2.s1p").unlink()
        (d / "bad/A1.s1p").write_text(
            "! text\n\n# MHz S DB R 50\n2402 -12 4\n! note\n2403 invalid 5\n",
            encoding="ascii",
        )
        (d / "bad/A2.s1p").write_text(
            wave(-12, 8).replace("MHz", "kHz"), encoding="ascii"
        )
        (d / "bad/L1.s1p").unlink()
        for slot in ("A1", "A2"):
            (d / "load-only" / (slot + ".s1p")).unlink()
        (d / "dup/L1.s1p").write_bytes(
            b"! new comment\n" + (d / "dup/A2.s1p").read_bytes()
        )
        (d / "mixed/A2.s1p").write_text(
            wave(-11, 90, bounds=(2402, 2480)), encoding="ascii"
        )
        (d / "broken/A2.s1p").write_bytes(b"\xff\xff")
        (d / "format/A2.s1p").write_bytes(b"[Version] 2.0\n[End]")
        (d / "header/A1.s1p").write_text(
            wave(-11, 2).replace("R 50", "R 75"), encoding="ascii"
        )
        prepare(d / "stale")
        for k in ("R1", "R2"):
            (d / "stale" / (k + ".s1p")).unlink()
        for key in ("no-plane-saved", "no-plane-stale", "explicit-conflict"):
            prepare(
                d / key, ABR[:2], meta=context() | {"plane": "J1", "load_plane": "J1"}
            )
        (d / "no-plane-stale/L1.s1p").write_bytes(
            b"! edited\n" + (d / "no-plane-stale/L1.s1p").read_bytes()
        )
        for key in ("bad-json", "invalid-meta", "wrong-photo"):
            record = prepare(d / key, ABR[:2], photos=True)
            if key == "bad-json":
                (d / key / "revb-evidence.json").write_bytes(b"{")
            elif key == "invalid-meta":
                record["facts"]["unexpected"] = 1
                write(d / key / "revb-evidence.json", record)
            else:
                (d / key / "assembly.jpg").write_bytes(b"not a picture")
        for key, index in (("double-header", 2), ("mid-header", 26)):
            create(d / key, ABR[:2])
            lines = wave(-11, 5).splitlines()
            lines.insert(index, "# MHz S RI R 50")
            (d / key / "A1.s1p").write_text("\n".join(lines), encoding="ascii")
        for key, angles in (("round-only", (1, 2)), ("round-motion", (1, 100))):
            folder = d / key
            record = prepare(folder, ABR[:2])
            for slot, angle in zip(("A1", "A2"), angles, strict=True):
                path = folder / (slot + ".s1p")
                text = "# MHz S MA R 50\n" + "".join(
                    f"{2390 + 0.5 * i} 0.316 {angle}.000\n" for i in range(201)
                )
                path.write_bytes(text.encode("ascii"))
                record["digests"][slot] = bench_input.digest(path)
            write(folder / bench_input.EVIDENCE, record)
        expect = {
            f.name: check.preflight(
                f, plane=None if f.name.startswith("no-plane") else "SMA"
            )
            for f in d.iterdir()
        }
        expect.update(
            {"demo-" + s: check.preflight(scenario=s) for s in bench_input.SCENARIOS}
        )
        actual = run_viewer(d, list(expect))
        for k, v in expect.items():
            with self.subTest(example=k):
                self.compare(actual[k], v, k)
        for key in ("bad-json", "invalid-meta", "wrong-photo"):
            self.assertEqual(actual[key]["issues"][0]["code"], "record_invalid")
            self.assertIsNone(actual[key]["decision"])
        self.assertEqual(actual["round-only"]["status"], "reexport")
        self.assertEqual(actual["round-only"]["decision"]["action"], "retest")
        self.assertEqual(actual["round-motion"]["status"], "retest")
        for key, line in (("double-header", 3), ("mid-header", 27)):
            issue = actual[key]["issues"][0]
            self.assertEqual((issue["code"], issue["line"]), ("header", line))
        out = d / "presentation"
        bench_review.publish(out, expect["bad"], "preflight")
        page = (out / "index.html").read_text(encoding="utf8")
        self.assertNotIn("instrument-k", page)
        self.assertNotIn(str(d), page)

    def test_separate_batch_archive_replay(self):
        import bench_batches
        import bench_archive
        from test_batches_rc import sample

        d = self.home
        for i, updates in enumerate(
            (
                {},
                {"plane": "J1", "load_plane": "J1", "fixture": "fixture2"},
                {"calibration_id": "ＣＡＬ-１", "load_calibration_id": "ＣＡＬ-１"},
                {"board_id": "unrelated"},
                {"setup_unchanged": False},
                {"kind": "file_check"},
                *({} for _ in range(6)),
            ),
            1,
        ):
            folder = d / f"stage{i}"
            sample(
                folder,
                i,
                values=(-12.3, -12.4) if i == 1 else None,
                meta=updates,
                photos=True,
            )
            bench_archive.archive(
                d / f"{i}.zip", bench_input.capture(folder), folder=folder
            )
        (d / "failed.zip").write_bytes((d / "2.zip").read_bytes()[:-50])
        jobs = dict(
            valid=["1.zip", "2.zip"],
            eight=["1.zip", "2.zip", *[f"{i}.zip" for i in range(7, 13)]],
            broken_first=[
                "failed.zip",
                "2.zip",
                "7.zip",
                "8.zip",
                "9.zip",
                "10.zip",
                "11.zip",
                "10.zip",
            ],
            demo=[],
            collision=["1.zip", "3.zip"],
            other=["1.zip", "4.zip"],
            samefile=["1.zip", "1.zip"],
            damaged=["1.zip", "failed.zip"],
            unconfirmed=["1.zip", "5.zip"],
            unbound=["1.zip", "6.zip"],
        )
        (d / "batches.json").write_text(json.dumps(jobs), encoding="ascii")
        expected = {
            k: bench_batches.review([d / name for name in files], demo=not files)
            for k, files in jobs.items()
        }
        self.assertEqual(expected["eight"]["status"], "separate")
        self.assertEqual(len(expected["eight"]["differences"]), 7)
        self.assertEqual(expected["broken_first"]["issues"][-1]["batches"], [6, 8])
        self.assertEqual(
            [
                b["number"]
                for b in expected["broken_first"]["batches"]
                if not b["decision"]
            ],
            [1, 6, 8],
        )
        actual = run_viewer(d, [])
        for k in jobs:
            with self.subTest(group=k):
                self.compare(actual[k], expected[k], k)
