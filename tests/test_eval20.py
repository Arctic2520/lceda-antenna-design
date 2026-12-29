"""Default placement replay, historical mesh fallback and snapshot invalidation."""

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "eval"), str(ROOT / "scripts")]

from antenna import read, save  # noqa:E402
from batch import freeze, schedule, summarize, usage_summary  # noqa:E402
from grade import grade  # noqa:E402
from runner import run, snapshot_id  # noqa:E402
from joint_record import EXAMPLE, fingerprint, replay  # noqa:E402
from selection_plot import figure  # noqa:E402
from placement_review import digest  # noqa:E402
from review_examples import build  # noqa:E402


class Reproduction(unittest.TestCase):
    def test_usage_requires_both_model_responses_and_valid_counts(self):
        first = {"prompt_tokens": 101, "completion_tokens": 7}
        second = {"input_tokens": 113, "output_tokens": 17}
        good = {"usage": [first, second], "total_seconds": 4.5}
        result = usage_summary([good, good | {"total_seconds": 1.5}])
        self.assertEqual((result["input_tokens"], result["output_tokens"]), (428, 48))
        self.assertEqual(result["median_run_seconds"], 3)
        for bad in (
            [],
            [first],
            [first, {}],
            [first, second | {"output_tokens": True}],
            [first, second | {"input_tokens": -1}],
        ):
            self.assertIsNone(usage_summary([good, {"usage": bad}])["input_tokens"])
        self.assertIsNone(usage_summary([])["input_tokens"])

    def test_offline_walkthrough_has_no_side_effects_on_input(self):
        out = self.tmp / "离线复算"
        with patch("subprocess.run", side_effect=AssertionError("External command")):
            summary = build(out)
            self.assertEqual(summary, read(out / "review.json"))
            self.assertEqual(summary["historical"]["candidates"], 0)
            self.assertEqual(
                summary["refined"]["confirmation"]["status"], "ideal_load_confirmed"
            )
            self.assertTrue(summary["refined"]["fine_sweep"]["within_limits"])
            self.assertIsNone(summary["refined"]["proposed_simulation"])
            self.assertEqual(summary["historical"]["use"], "per_assembly_fullwave")
            self.assertFalse(summary["field_solver_run"] or summary["live_eda"])
            self.assertEqual(
                [q["blocked_ids"] for q in summary["guards"]], [["R9"], ["gnd-via"]]
            )
            page = (out / "index.html").read_text(encoding="utf8")
            self.assertNotIn("@REPLAY@", page)
            self.assertNotIn(str(EXAMPLE), page)
            for path in (
                "edges.html",
                "historical/index.html",
                "terminal/index.html",
                "selection.svg",
                "branch/review/board1.html",
                "keepout/review/board1.html",
            ):
                self.assertTrue((out / path).is_file())
                self.assertIn(path, page)
            with self.assertRaises(FileExistsError):
                build(out)
            with self.assertRaises(ValueError):
                build(EXAMPLE / "nested")
            self.assertEqual(summary, read(out / "review.json"))

    def test_copper_evidence_and_edge_counts_are_bound_to_the_review(self):
        for key in ("approval", "evidence", "source", "copper", "position", "edge"):
            with self.subTest(key):
                folder = self.tmp / key
                shutil.copytree(EXAMPLE, folder)
                data = read(folder / "record.json")
                if key == "position":
                    data["rejected_positions"][0]["edge"] = "left"
                elif key == "edge":
                    data["inspection"]["edges"]["right"]["count"] = 0
                    data["inspection_sha256"] = digest(data["inspection"])
                else:
                    data[key + "_sha256"] = "1" * 64
                save(folder / "record.json", data)
                with self.assertRaises(ValueError):
                    replay(folder)

    def test_overview_tracks_the_replayed_data(self):
        from xml.etree import ElementTree

        svg = figure()
        self.assertEqual(svg, (EXAMPLE / "overview.svg").read_text(encoding="utf8"))
        doc = ElementTree.fromstring(svg)
        self.assertEqual(len(doc.findall(".//{*}circle")), 6)
        self.assertIn("−13.039", svg)

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_replay_six_with_eda_readback(self):
        result = replay()
        self.assertEqual(result["selected"], "c00")
        self.assertEqual(result["verified_cases"], 34)
        self.assertTrue(
            result["source_unchanged"] and result["readback"] and result["drc"]
        )
        self.assertFalse(result["measured"])
        self.assertAlmostEqual(result["worst_db"], -13.03860819, places=6)
        self.assertTrue(result["approval_matches"])
        self.assertEqual(list(result["edge_counts"].values()), [0, 3, 1, 3])
        a, b = result["ranking"][:2]
        self.assertTrue(a["stability"]["converged"] and b["passed"])
        self.assertFalse(b["stability"]["converged"])

    def test_tampered_approval_evidence_and_unstable_candidate(self):
        for reason in ("ranking", "drc", "geometry", "frequency", "phase", "state"):
            with self.subTest(reason=reason):
                d = self.tmp / reason
                shutil.copytree(EXAMPLE, d)
                r = read(d / "record.json")
                if reason == "ranking":
                    r["ranking"][1]["stability"]["converged"] = True
                elif reason == "drc":
                    r["diff"]["drc"] = False
                elif reason == "geometry":
                    r["readback"]["pads"][-1][2] += 10
                elif reason == "state":
                    r["measured"] = True
                else:
                    f = d / "ports.csv"
                    lines = f.read_text(encoding="ascii").splitlines()
                    if reason == "frequency":
                        del lines[1]
                    else:
                        i = next(
                            k
                            for k, line in enumerate(lines)
                            if line.startswith("c00,base,2441.")
                        )
                        lines[i] = lines[i].rsplit(",", 1)[0] + ",100"
                    f.write_text(
                        "\n".join(lines) + "\n", encoding="ascii", newline="\n"
                    )
                    r["ports_sha256"] = fingerprint(f)
                save(d / "record.json", r)
                with self.assertRaises(ValueError):
                    replay(d)

    def test_snapshot_covers_actual_inputs_and_code(self):
        paths = [
            "examples/v1.9/sheet-confirm/fixture.s4p",
            "examples/v1.9/sheet-fine/review.json",
            "examples/v1.9/widths/comparison.csv",
            "examples/v2.0/selection/ports.csv",
            "examples/v2.0/convergence/thirds/mesh.json",
            "examples/v1.8/dn007-test/fixture/antenna.s1p",
            "assets/sweep.html",
            "assets/bench.html",
            "assets/revb.html",
            "assets/joint_auto_23mm.json",
            "eval/preflight.py",
            "scripts/pi_network.py",
            "mcp/server.py",
            "eval/schema/result.schema.json",
        ]
        with patch("runner.ROOT", self.tmp):
            for name in paths:
                path = self.tmp / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(b"A\n")
            original = snapshot_id()
            for name in paths:
                path = self.tmp / name
                path.write_bytes(b"B\n")
                self.assertNotEqual(original, snapshot_id(), name)
                path.write_bytes(b"A\r\n")
                self.assertEqual(original, snapshot_id(), name)

    def test_legacy_and_current_counts_are_independent(self):
        self.assertEqual(len(list(schedule())), 85)
        self.assertEqual(len(set(schedule("v2.0"))), 91)
        here = self.tmp / "matrix"
        self.assertEqual(freeze(here, "v2.0"), 455)
        for result in summarize(here).values():
            self.assertEqual((result["missing"], result["scores"]), (91, None))
        matrix = read(here / "matrix.json")
        matrix["runs"].pop()
        save(here / "matrix.json", matrix)
        with self.assertRaisesRegex(ValueError, "matrix"):
            summarize(here)

    @unittest.skipUnless(importlib.util.find_spec("jsonschema"), "Optional jsonschema")
    def test_fixed_judge_checks_site_and_selection_instead_of_only_threshold(self):
        for case in ("M04c", "M11"):
            with self.subTest(case=case):
                folder = self.tmp / case
                result = run(case, 1, folder)
                self.assertFalse((folder / "grade.json").exists())
                self.assertEqual(read(folder / "audit.json")["mode"], "tool-only")
                answer = dict(
                    decision="select" if case == "M04c" else "stop",
                    feed="",
                    positions=[],
                    worst_db=result.get("worst_db"),
                    reason="simulation" if case == "M04c" else "mesh_sensitive",
                    basis="simulation",
                    evidence=["observation.json"],
                )
                if case == "M04c":
                    answer.update(candidate_id="c00", structure="mifa", edge="top")
                    wrong = {"candidate_id": "c03"}
                else:
                    answer.update(
                        verdict_site="P1", fallback_method="per_assembly_fullwave"
                    )
                    wrong = {"verdict_site": "P2"}
                self.assertTrue(grade(case, 1, answer, result, True)["passed"])
                for change in [wrong, {"positions": ["P1"]}, {"basis": "measurement"}]:
                    self.assertFalse(
                        grade(case, 1, answer | change, result, True)["passed"]
                    )
                with self.assertRaises(ValueError):
                    run(case, 2, self.tmp / "invalid")
