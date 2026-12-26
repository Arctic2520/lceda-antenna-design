"""Three-grid gates. Use independent archived cases and labelled synthetic perturbations."""

import copy
import hashlib
import importlib.util
import tempfile
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read, save  # noqa:E402
from pi_convergence import (  # noqa:E402
    compare_grids,
    GRIDS,
    FALLBACK,
    plan,
    study,
    solver_hash,
    canonical_copy,
    groups,
    progress,
    inputs,
    solve,
    summary,
)
from pi_extract import valid_resolution, LOCAL_DIVISIONS  # noqa:E402
from pi_refine import terminal_grid  # noqa:E402
from pi_replay import replay, s4p  # noqa:E402
from pi_resolve import rank, screen  # noqa:E402
from pi_screen import score  # noqa:E402

REFERENCE = ROOT / "examples" / "v1.9"


class Campaign(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.tmp / "raw"
        self.source.mkdir()
        save(self.source / "plan.json", plan())

    @staticmethod
    def emit(path, case, control):
        d = path / case
        d.mkdir(exist_ok=True, parents=True)
        save(d / "input.json", dict(mesh_control=control, name=case))
        (d / "run.log").write_text("openEMS fixture -- version v0.0", encoding="ascii")
        save(
            d / "manifest.json",
            {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in d.iterdir()},
        )
        return hashlib.sha256((d / "manifest.json").read_bytes()).hexdigest()

    def test_resume_and_offline_review_have_separate_entrypoints(self):
        self.emit(self.source / "thirds", "P1", "thirds")
        self.emit(self.source / "hfifths", "holdout", "fifths")
        with patch("pi_extract.run") as run:
            p = progress(self.source)
            self.assertEqual((p["indexed"], p["total"], len(p["pending"])), (2, 27, 25))
            with self.assertRaises(ValueError):
                inputs(self.source, {}, self.tmp / "report")
            run.assert_not_called()

            def fake(d, **kw):
                g = groups()[d.name]
                self.assertEqual(g["control"], kw["control"])
                self.assertEqual(kw["holdout"], d.name.startswith("h"))
                self.assertEqual(
                    kw["resume"],
                    self.source / d.name if d.name in ("thirds", "hfifths") else None,
                )
                ids = {c: self.emit(d, c, g["control"]) for c in g["cases"]}
                save(
                    d / "batch.json",
                    dict(
                        runs=ids,
                        mesh=36,
                        sampling="face",
                        local_refine=True,
                        mesh_control=g["control"],
                        width_mm=0.8,
                    ),
                )

            run.side_effect = fake
            new = self.tmp / "resumed"
            self.assertEqual(solve(new, 2, self.source), {"reused": 2, "solved": 25})
            self.assertEqual(progress(new)["pending"], [])
            self.assertEqual(progress(self.source), p)
            pairs = inputs(new, {}, self.tmp / "review")
            self.assertEqual(pairs["quarters"], (new / "quarters", new / "hquarters"))
            self.assertEqual(run.call_count, 6)
            save(new / "thirds" / "P1" / "manifest.json", {"changed": True})
            with self.assertRaises(ValueError):
                progress(new)

    def test_reject_changed_policy_or_wrong_grid_before_solves(self):
        self.emit(self.source / "hfifths", "holdout", "quarters")
        with patch("pi_extract.run") as run:
            with self.assertRaisesRegex(ValueError, "Mismatched"):
                solve(self.tmp / "bad", source=self.source)
            save(self.source / "plan.json", dict(plan(), mesh=24))
            with self.assertRaisesRegex(ValueError, "protocol"):
                solve(self.tmp / "bad", source=self.source)
            with self.assertRaises(ValueError):
                solve(self.source / "nested", source=self.source)
            with self.assertRaises(ValueError):
                inputs(self.source, {"thirds": ["m", "h"]}, self.tmp / "report")
            run.assert_not_called()
        self.assertFalse((self.tmp / "bad").exists())


class TerminalGrid(unittest.TestCase):
    def test_assembly_shapes_and_terminal_counts(self):
        self.assertEqual(plan()["cases"], 27)
        for key in GRIDS:
            n = LOCAL_DIVISIONS[key]
            self.assertTrue(valid_resolution(36, 0.8, "face", True, key))
            for args in [
                (35, 0.8, "face", True),
                (36, 0.6, "face", True),
                (36, 0.8, "center", True),
                (36, 0.8, "face", False),
            ]:
                self.assertFalse(valid_resolution(*args, key))
            x = np.r_[np.linspace(8, 8.45, n + 1)[:-1], np.linspace(8.45, 8.8, n + 1)]
            y = np.linspace(11.5, 12.3, n + 1)
            z = np.r_[np.linspace(-1.8, -1, n + 1)[:-1], np.linspace(-1, 0, 4 * n + 1)]
            report = terminal_grid([x, y, z], key)
            self.assertEqual(report["s1_cells"], n)
            self.assertEqual(report["p1_cells"], 2 * n)
            for vector in [x, y, z]:
                old = vector[1]
                vector[1] += 0.005
                with self.assertRaises(ValueError):
                    terminal_grid([x, y, z], key)
                vector[1] = old

    def test_archive_line_endings_preserve_the_original_solver_hash(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        raw = folder / "native"
        target = folder / "lf"
        raw.write_bytes(b"[\r\n  1\r\n]")
        canonical_copy(raw, target)
        self.assertEqual(target.read_bytes(), b"[\n  1\n]")
        stamp = hashlib.sha256(raw.read_bytes()).hexdigest()
        self.assertTrue(solver_hash(target, stamp))
        target.write_text("[]", encoding="ascii")
        self.assertFalse(solver_hash(target, stamp))


class IndependentGates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = replay(REFERENCE / "sheet-confirm")

    def setUp(self):
        self.records = {k: copy.deepcopy(self.record) for k in GRIDS}

    def test_chart_legend_and_table_use_loaded_results_first(self):
        from pi_chart import plot_data

        chart = plot_data(REFERENCE / "sheet-confirm")
        self.assertEqual(len(chart), 5)
        for key, pair in chart.items():
            ref = (
                self.record["holdout"]
                if key == "holdout"
                else self.record["cases"][key]
            )
            self.assertEqual([len(x) for x in pair], [81, 81])
            self.assertAlmostEqual(max(pair[0]), ref["fullwave_db"], delta=1e-6)
            self.assertAlmostEqual(max(pair[1]), ref["circuit_db"], delta=1e-6)

    def test_read_only_summary_preserves_stop_and_protects_user_sweeps(self):
        from toolkit import execute

        self.records["thirds"]["cases"]["input"].update(
            fullwave_db=-10.1, fullwave_pass=True, circuit_db=-10.15, circuit_pass=True
        )
        study_result = compare_grids(self.records) | {
            "grids": {n: {"grid": [10, 12, 14 + i]} for i, n in enumerate(GRIDS)}
        }
        with patch("pi_convergence.study", return_value=study_result):
            result = summary(REFERENCE)
            self.assertEqual(result["use"], FALLBACK)
            self.assertEqual(result["assignment"], {})
            self.assertEqual(result["simulated_combinations"], 0)
            self.assertIn(
                "thirds_quarters.fullwave.input.verdict", result["failed_checks"]
            )
            self.assertEqual(len(result["controls"]["thirds"]), 5)
        with patch("pi_convergence.summary", return_value=result) as load:
            d = Path(self.enterContext(tempfile.TemporaryDirectory()))
            p = d / "test.s1p"
            p.write_bytes(b"# BAD")
            with self.assertRaisesRegex(ValueError, "bundled"):
                execute(d, "pi_terminal", p.name)
            load.assert_not_called()
            p.write_bytes((ROOT / "examples/v1.7/pi/direct.s1p").read_bytes())
            response = execute(d, "pi_terminal", p.name)
            self.assertEqual(response["candidates"], [])
            self.assertEqual(response["four_port"], result)
            load.assert_called_once_with(ROOT / "examples/v2.0/convergence")

    def test_nonadjacent_pair_matters_even_when_neighbors_pass(self):
        for label, delta in zip(GRIDS, (-0.6, 0, 0.6)):
            for method in ("circuit", "fullwave"):
                self.records[label]["cases"]["series"][method + "_db"] += delta
        result = compare_grids(self.records)
        self.assertEqual(result["use"], FALLBACK)
        self.assertEqual(
            set(result["failed_checks"]),
            {
                "thirds_fifths.circuit.series.spread",
                "thirds_fifths.fullwave.series.spread",
            },
        )
        with patch("pi_resolve.s4p", side_effect=AssertionError("must stop first")):
            data, rows = screen(None, result, True)
        self.assertEqual(rows, [])
        self.assertEqual(data["assignment"], {})
        self.assertIsNone(data["proposed_simulation"])

    def test_one_db_is_inclusive_and_holdout_not_part_of_ranking(self):
        self.records["fifths"]["holdout"]["fullwave_db"] = -14
        self.records["thirds"]["holdout"]["fullwave_db"] = -13
        self.records["quarters"]["holdout"]["fullwave_db"] = -13.5
        result = compare_grids(self.records)
        self.assertNotIn(
            "thirds_fifths.fullwave.holdout.spread", result["failed_checks"]
        )
        self.assertNotIn("holdout", result["runs"]["thirds"]["circuit_order"])
        self.records["fifths"]["holdout"]["fullwave_db"] = -14.001
        self.assertIn(
            "thirds_fifths.fullwave.holdout.spread",
            compare_grids(self.records)["failed_checks"],
        )

    def test_missing_holdout_or_failed_single_grid_never_unlocks(self):
        del self.records["quarters"]["holdout"]
        with self.assertRaises(ValueError):
            compare_grids(self.records)
        self.records["quarters"] = copy.deepcopy(self.record)
        self.records["quarters"]["gates"]["passive"] = False
        self.records["quarters"]["method"] = FALLBACK
        self.assertIn("quarters.passive", compare_grids(self.records)["failed_checks"])

    def test_legacy_verdict_flip_survives(self):
        self.records["thirds"] = replay(REFERENCE / "sheet-base")
        result = compare_grids(self.records)
        self.assertEqual(result["use"], FALLBACK)
        self.assertIn("thirds_fifths.fullwave.input.verdict", result["failed_checks"])
        self.assertGreater(result["max_cross_grid_change_db"], 1)

    def test_dont_reuse_raw_jobs_as_independent_mesh_evidence(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

        # Exercise the identity gate, independently of the file format checks.
        def repeated(_, name):
            info = {
                "mesh_sha256": "0" * 64,
                "batch_sha256": "a" * 64,
                "openems": "0.37",
                "holdout": {"batch_sha256": "c" * 64},
            }
            return (
                info,
                self.record,
                {"grid": [20, 20, 20 + GRIDS.index(name)]},
                {"J1": "d" * 64},
            )

        with (
            patch("pi_convergence.check_archive", side_effect=repeated),
            patch("pi_convergence.digest", return_value="a" * 64),
        ):
            with self.assertRaisesRegex(ValueError, "reused"):
                study(folder, sealed=False)

    def test_rank_has_no_alphabetical_tie_break_and_rejects_unstable_rows(self):
        entries = [
            dict(
                worst_db=-13.0, nominal_db=-14.0, site=k, nominal_pf=1.0, eligible=True
            )
            for k in ("S1", "P2")
        ]
        self.assertEqual(rank(entries), ("tied_values", None))
        entries[0].update(eligible=False, worst_db=-15.9)
        self.assertEqual(rank(entries)[1]["site"], "S1")
        entries[1]["eligible"] = False
        self.assertEqual(rank(entries), ("no_robust_value", None))

    def test_full_tolerance_matrix_per_value(self):
        f = REFERENCE / "sheet-confirm"
        network = (s4p(f / "fixture.s4p"), read(f / "review.json")["cell"])
        candidates = score([network] * 3, "S1", check_spread=True)
        self.assertEqual(len(candidates), 28)
        for row in candidates:
            self.assertEqual(np.shape(row["values_db"]), (3, 3))
            self.assertEqual(row["max_grid_spread_db"], 0)
            self.assertEqual(row["all_corners_pass"], row["eligible"])
        unstable = score(
            [network, (network[0] * 0.8, network[1]), network], "S1", check_spread=True
        )
        self.assertTrue(
            any(r["all_corners_pass"] and not r["eligible"] for r in unstable)
        )

    @unittest.skipUnless(importlib.util.find_spec("skrf"), "Optional scikit-rf")
    def test_screen_rechecks_every_unique_termination_before_proposal(self):
        # Unit test of the search stage alone using the same numerical fixture
        # three times. Independent-run checks are tested at the study boundary.
        network = REFERENCE / "sheet-confirm"
        data = compare_grids(self.records)
        data["live_cross_check"] = {key: {} for key in GRIDS}
        table = s4p(network / "fixture.s4p")
        info = read(network / "review.json")
        with (
            patch("pi_resolve.s4p", return_value=table),
            patch("pi_resolve.read", return_value=info),
        ):
            unconfirmed, _ = screen(REFERENCE, data, False)
            self.assertIsNone(unconfirmed["proposed_simulation"])
            result, rows = screen(REFERENCE, data, True)
        self.assertEqual((result["checks"], len(rows)), (270, 84))
        self.assertEqual(result["assignment"], {})
        self.assertFalse(result["component_verified"])
        self.assertLess(result["max_delta_gamma"], 1e-8)
        self.assertTrue(result["proposed_simulation"]["eligible"])
