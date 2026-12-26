"""Exercises approval binding offline. The numerical stand-in is never a board result."""

import asyncio
import importlib.util
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import test_edges20 as fixture
from antenna import read, save, fingerprint
from pcb_source import Board
from pcb_copy import snapshot, fingerprint as source_digest
from joint import run, candidates
from planar import geometry
from placement_review import make_preview, file_sum, evidence_digest, confirm, publish
from toolkit import prepare, placement_job, place_reviewed


class Approval(unittest.TestCase):
    def setUp(self):
        fixture.EdgeChecks.setUp(self)
        fixture.EdgeChecks.build(self)
        self.cfg = self.root / "cfg.json"
        self.config = read(fixture.ROOT / "assets/joint_short.json")
        save(self.cfg, self.config)
        self.request = dict(
            op="joint", file="PCB/sample.eprj3", config="cfg.json", draw=True
        )
        self.job = prepare(self.root, **self.request)
        self.out = self.root / "results"
        self.tentative()

    def tentative(self):
        board = Board(self.source)
        possible, _ = candidates(board, self.config)
        label, params, model, _ = possible[0]
        _, plan = board.prepare(params, edge=label["edge"])
        design = dict(
            config=self.config,
            source_hash=source_digest(snapshot(self.folder)),
            viable=[label],
            rejected=[],
        )
        win = dict(
            **label,
            passed=True,
            stability=dict(converged=True, shift_percent=0.1, spread_db=0.5),
            cases=dict(base=-11.0),
            worst_db=-11.0,
        )
        case = self.out / "c00/base"
        case.mkdir(parents=True)
        for name in (
            "input.json",
            "geometry.json",
            "result.json",
            "sweep.csv",
            "run.log",
        ):
            (case / name).write_text("test-only", encoding="utf8")
        save(case / "checksums.json", fingerprint(case))
        save(case.parent / "execution.json", [dict(status="complete", case="base")])
        save(self.out / "ranking.json", [win])
        save(self.out / "plan.json", design)
        self.evidence = evidence_digest(self.out, [win])
        self.preview = make_preview(
            board,
            design,
            win,
            plan,
            geometry(model),
            self.evidence,
            file_sum(self.cfg),
            ranking=[win],
        )
        publish(self.out, board, design, 8, "pending", [win], self.preview)
        save(self.out / "status.json", dict(exit_code=0))

    def test_two_approvals_and_immutable_inputs(self):
        self.assertNotIn("--draw", self.job["arguments"])
        self.assertTrue(self.job["review_copper"])
        self.assertEqual(self.job["solves_upper_bound"], 8)
        pending = placement_job(self.root, self.job)
        self.assertEqual(pending["solves_upper_bound"], 0)
        self.assertIn("--draw", pending["arguments"])
        self.assertEqual(pending["summary"]["additions"], 14)
        for file in (
            self.cfg,
            self.source,
            self.pcb,
            self.out / "index.html",
            self.out / "preview.json",
            self.out / "c00/base/run.log",
            self.out / "c00/base/sweep.csv",
        ):
            with self.subTest(file=file), patch("toolkit._run") as launch:
                original = file.read_bytes()
                file.write_bytes(original + b" ")
                with self.assertRaises(ValueError):
                    place_reviewed(self.root, self.job, pending)
                launch.assert_not_called()
                file.write_bytes(original)
        with patch("toolkit._run") as launch:
            place_reviewed(self.root, self.job, pending)
            launch.assert_called_once_with(pending)
        self.assertFalse((self.root / "placed").exists())

    def test_replay_requires_matching_review_and_logs(self):
        token = self.preview["approval_sha256"]

        def check():
            confirm(token, self.out, self.preview, self.evidence, self.cfg)

        check()
        with self.assertRaises(ValueError):
            confirm("0" * 64, self.out, self.preview, self.evidence, self.cfg)
        for key in [
            "ranking.json",
            "preview.json",
            "plan.json",
            "c00/base/sweep.csv",
            "c00/base/run.log",
        ]:
            with self.subTest(key=key):
                file = self.out / key
                original = file.read_bytes()
                file.write_bytes(b"[]" if key.endswith(".json") else b"tamper")
                with self.assertRaises(ValueError):
                    check()
                file.write_bytes(original)
        with self.assertRaises(ValueError):
            run(self.source, self.config, self.root / "unsafe", draw=True)
        self.assertFalse((self.root / "unsafe").exists())

    def test_mcp_decline_and_no_elicitation(self):
        if not (spec := importlib.util.find_spec("mcp")) or not spec.origin:
            self.skipTest("optional MCP SDK")
        spec = importlib.util.spec_from_file_location(
            "antenna_server20", fixture.ROOT / "mcp/server.py"
        )
        api = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, ANTENNA_WORKSPACE=str(self.root)):
            spec.loader.exec_module(api)

        async def ask(*, message, schema):
            questions.append(message)
            if len(questions) == 2:
                if fail:
                    raise RuntimeError("No second prompt")
                return SimpleNamespace(action="decline", data=None)
            return SimpleNamespace(action="accept", data=SimpleNamespace(approve=True))

        for fail in (False, True):
            questions = []
            with (
                patch.object(api, "prepare", return_value=self.job),
                patch.object(
                    api,
                    "approved",
                    return_value=dict(
                        exit_code=0, decision=read(self.out / "decision.json")
                    ),
                ),
                patch.object(api, "place_reviewed") as writer,
            ):
                result = asyncio.run(
                    api.submit(SimpleNamespace(elicit=ask), **self.request)
                )
                self.assertEqual(
                    result["status"], "approval_required" if fail else "declined"
                )
                self.assertEqual(len(questions), 2)
                self.assertIn(self.preview["approval_sha256"], questions[1])
                writer.assert_not_called()
