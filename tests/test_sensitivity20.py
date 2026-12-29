"""Sensitivity of the fixed residual model; never claim physical tolerance evidence."""

from copy import deepcopy
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pi_sensitivity as sens  # noqa:E402
from pi_network import FREQ, ideal, terminate  # noqa:E402
from pi_catalog import NETWORK, catalog  # noqa:E402
from pi_replay import s4p  # noqa:E402
from antenna import read  # noqa:E402


class Sensitivity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sens.stored()

    def test_replayed_json_matches_the_distributed_files_byte_for_byte(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module, name, original in (
            (sens, "sensitivity.json", sens.ARCHIVE),
            (sens.pi_catalog, "nominal.json", sens.pi_catalog.REFERENCE),
        ):
            out = tmp / Path(name).stem
            module.run(out)
            self.assertNotIn(b"\r", original.read_bytes())
            self.assertEqual((out / name).read_bytes(), original.read_bytes())

    def test_interior_extremum_pole_and_constant(self):
        # Real response with a peak between the grid nodes. |1/(c-m + j)| peaks at m.
        def vector(v):
            return np.full(FREQ.shape, v, dtype=complex)

        m = 1.03337
        terms = (vector(0), vector(0.8), vector(1), vector(-m + 1j))
        axis = np.linspace(0.9, 1.1, 5)
        peaks, lower, upper, c, _ = sens.envelope(terms, axis)
        self.assertAlmostEqual(c, m)
        self.assertAlmostEqual(upper.max(), 20 * np.log10(0.8))
        self.assertGreater(upper.max(), peaks.max())
        self.assertTrue(np.all(lower <= upper))
        with self.assertRaisesRegex(ValueError, "Unstable"):
            sens.envelope((*terms[:3], vector(-m)), axis)
        constant = vector(0.15), vector(0.3), vector(1), vector(2)
        p, low, high, *_ = sens.envelope(constant, axis)
        for item in (p, low, high):
            np.testing.assert_allclose(item, 20 * np.log10(0.15), atol=1e-10)

    def test_same_capacitance_bounds_for_general_complex_ratios(self):
        rng = np.random.default_rng(817)

        def complex_vector():
            return rng.normal(size=len(FREQ)) + 1j * rng.normal(size=len(FREQ))

        terms = (
            complex_vector() * 0.03,
            complex_vector() * 0.04,
            complex_vector() * 0.2,
            2 + 0.1 * complex_vector(),
        )
        for a, b in [(0.4, 0.6), (1.0, 1.2), (2.2, 2.4)]:
            axis = np.linspace(a, b, 11)
            _, lo, hi, _, _ = sens.envelope(terms, axis)
            for i in range(len(axis) - 1):
                vals = 20 * np.log10(
                    abs(
                        sens.evaluate(
                            terms, np.linspace(axis[i], axis[i + 1], 251)[:, None]
                        )
                    )
                )
                self.assertLessEqual(vals.max(), hi[i] + 1e-10)
                self.assertGreaterEqual(vals.max(axis=1).min(), lo[i] - 1e-10)

    def test_schur_response_agrees_with_original_board_for_each_grid(self):
        for mesh in sens.GRIDS:
            net = s4p(NETWORK / mesh / "fixture.s4p")
            cell = read(NETWORK / mesh / "review.json")["cell"]
            board = sens.fixture(net, cell)
            # Deliberate series loss and package inductance, with no vendor input.
            rz = 0.92 + 2j * np.pi * FREQ * 0.5e-9
            z = rz + sens.CAP / 1.1
            port = (z - 50) / (z + 50)
            coeff = sens.coefficients(board, port, 1.1)
            for c in np.linspace(1.0, 1.2, 13):
                load = ideal({}, cell)
                z = rz + 1 / (2j * np.pi * FREQ * c * 1e-12)
                load[:, 1] = (z - 50) / (z + 50)
                g, _ = terminate(net, load)
                np.testing.assert_allclose(
                    sens.evaluate(coeff, c), g, atol=1e-12, rtol=0
                )
            with self.assertRaises(ValueError):
                sens.coefficients(board, port, 0.05)
            with self.assertRaises(ValueError):
                sens.coefficients(board, np.ones_like(port), 1.1)

    def test_only_the_scenario_is_screened(self):
        rows = sens.ranking(self.data)
        self.assertEqual(len(rows), 26)
        self.assertEqual(sum(x["status"] == "screened" for x in rows), 9)
        self.assertEqual(rows[0]["nominal_pf"], 1.0)
        self.assertEqual(rows[0]["status"], "mesh")
        self.assertAlmostEqual(rows[0]["spread_pf"], 1.012)
        self.assertAlmostEqual(rows[0]["sampled_spread_db"], 1.023697730492)
        self.assertAlmostEqual(rows[0]["worst_db"], -16.101551, places=5)
        first = next(row for row in rows if row["status"] == "screened")
        self.assertEqual(first["nominal_pf"], 1.1)
        self.assertAlmostEqual(first["worst_db"], -14.235772, places=5)
        self.assertLess(first["spread_bound_db"], 1.0)
        self.assertGreater(first["sampled_spread_db"], 0.98)
        self.assertFalse(
            any(
                self.data[k]
                for k in (
                    "assignment",
                    "measured",
                    "tolerance_verified",
                    "independent_assembly_validation",
                )
            )
        )
        self.assertTrue(
            all(r["sampled_spread_db"] <= r["spread_bound_db"] + 1e-10 for r in rows)
        )

    def test_guard_changed_file_mesh_and_ambiguous_bound(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        changed = tmp / "changed.json"
        changed.write_bytes(sens.ARCHIVE.read_bytes() + b" ")
        with patch("pi_sensitivity.ARCHIVE", changed), self.assertRaises(ValueError):
            sens.stored()
        for variant in (
            "measured",
            "tolerance_verified",
            "independent_assembly_validation",
        ):
            with self.assertRaises(ValueError):
                sens.ranking(self.data | {variant: True})
        item = deepcopy(self.data)
        part = "GRM1885C1H1R1BA01"
        x = item["models"][part]
        x["spread_bound_db"] = 1.0005
        self.assertEqual(
            next(r for r in sens.ranking(item) if r["model"] == part)["status"],
            "unresolved",
        )
        x["grids"]["quarters"]["nominal_db"] += 0.1
        with self.assertRaises(ValueError):
            sens.ranking(item)
        del x["grids"]["quarters"]
        with self.assertRaises(ValueError):
            sens.ranking(item)
        out = tmp / "结果"
        sens.run(out)
        self.assertEqual(read(out / "sensitivity.json"), self.data)
        self.assertNotIn(".s2p", (out / "index.html").read_text("utf8"))
        with self.assertRaises(ValueError):
            sens.run(out)
        with self.assertRaises(ValueError):
            sens.run(NETWORK / "nested")

    @unittest.skipUnless(
        os.getenv("ANTENNA_GRM_V79") and importlib.util.find_spec("skrf"),
        "local reviewed S2P files and scikit-rf",
    )
    def test_all_local_vendor_files_and_independent_impedance_solve(self):
        """Read raw S21 separately; solve in impedance variables at 12,642,318 points."""
        folder = Path(os.environ["ANTENNA_GRM_V79"])
        source = sens.compute(folder)
        target = sens.ranking(self.data)
        for left, right in zip(sens.ranking(source), target, strict=True):
            for k in left:
                if isinstance(left[k], float):
                    self.assertAlmostEqual(left[k], right[k], places=6)
                else:
                    self.assertEqual(left[k], right[k])
        results = {}
        for grid in sens.GRIDS:
            sub = NETWORK / grid
            s = s4p(sub / "fixture.s4p")
            z = 50 * (np.eye(4) + s) @ np.linalg.inv(np.eye(4) - s)
            cell = read(sub / "review.json")["cell"]
            gaps = np.empty((2001, len(FREQ), 3), complex)
            for pos, key in [(0, "P1"), (2, "P2")]:
                shunt = cell[key]
                gaps[:, :, pos] = 1 / (
                    shunt["cell_uS"] * 1e-6
                    + 2j * np.pi * FREQ * shunt["cell_fF"] * 1e-15
                )
            for name, spec in catalog().items():
                file = folder / (name + ".s2p")
                self.assertEqual(
                    hashlib.sha256(file.read_bytes()).hexdigest(), spec["sha256"]
                )
                y = np.loadtxt(file, comments=("!", "#"))
                t = np.interp(FREQ, y[:, 0], y[:, 3] + 1j * y[:, 4])
                nominal = spec["nominal_pf"]
                vals = nominal + np.linspace(-0.1, 0.1, len(gaps))
                gaps[:, :, 1] = 100 * (1 / t - 1) + (
                    1 / vals[:, None] - 1 / nominal
                ) / (2j * np.pi * FREQ * 1e-12)
                scores = []
                for block in np.array_split(gaps, 12):
                    system = z[None, :, 1:, 1:] + np.eye(3) * block[:, :, None, :]
                    rhs = np.broadcast_to(
                        z[None, :, 1:, :1], (len(block), len(FREQ), 3, 1)
                    )
                    v = np.linalg.solve(system, rhs)
                    zin = z[:, 0, 0] - (z[None, :, :1, 1:] @ v)[:, :, 0, 0]
                    scores.extend(
                        (20 * np.log10(abs((zin - 50) / (zin + 50)))).max(axis=1)
                    )
                row = self.data["models"][name]["grids"][grid]
                for val, k in [
                    (max(scores), "worst_db"),
                    (scores[0], "minus_db"),
                    (scores[-1], "plus_db"),
                    (scores[1000], "nominal_db"),
                ]:
                    self.assertAlmostEqual(val, row[k], places=6)
                results.setdefault(name, []).append(scores)
        for name, scores in results.items():
            row = self.data["models"][name]
            delta = np.ptp(scores, axis=0)
            self.assertAlmostEqual(delta.max(), row["sampled_spread_db"], places=6)
            self.assertLessEqual(delta.max(), row["spread_bound_db"] + 1e-8)
