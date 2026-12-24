"""V1.9 analytical fixtures. No field solver or manufacturer data required."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import save  # noqa:E402
from pi_extract import PORTS, STATES, Z0, digest, gaps, run  # noqa:E402
from pi_faces import probes, dielectric, check_termination  # noqa:E402
from pi_network import (  # noqa:E402
    FREQ,
    checked_load,
    compare,
    ideal,
    quality,
    scattering,
    terminate,
)
from pi_part import as_floating, component, predict  # noqa:E402
from pi_review_em import evidence, fourier, touchstone  # noqa:E402

HAS_RF = importlib.util.find_spec("skrf") is not None


def board():
    rng = np.random.default_rng(19)
    raw = rng.normal(size=(len(FREQ), 4, 4)) + 1j * rng.normal(size=(len(FREQ), 4, 4))
    return (raw + raw.swapaxes(-2, -1)) / 22


class FourPort(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.s = board()
        self.traces = {
            k: np.full(len(FREQ), a, complex)
            for k, a in zip(STATES, [0.5, 0.1, 0.35, 0.2])
        }

    def test_drive_columns_with_residual_reverse_waves(self):
        a = np.eye(4)[None, :, :] + self.s * 0.37j
        a[:, :, 1] *= 3.2
        a[:, :, 2] += 0.11j
        b = self.s @ a
        s, condition = scattering(np.sqrt(Z0) * (a + b), (a - b) / np.sqrt(Z0))
        np.testing.assert_allclose(s, self.s, atol=1e-14)
        self.assertGreater(condition, 1)
        self.assertTrue(quality(s)["passivity_ok"])

    def test_single_drive_reflection_has_one_finite_passive_port(self):
        from pi_network import fullwave_reflection

        v = np.ones((len(FREQ), 1), complex)
        np.testing.assert_allclose(fullwave_reflection(v, v / Z0), 0)
        np.testing.assert_allclose(fullwave_reflection(v, 0 * v), 1)
        for i in (-v / Z0, -0.1 * v / Z0, v[:1], np.column_stack((v, v))):
            with self.assertRaises(ValueError):
                fullwave_reflection(v, i)

    def test_singular_or_nonfinite_system(self):
        for a in (
            np.zeros_like(self.s),
            self.s[:, :, :3],
            np.full_like(self.s, np.nan),
        ):
            with self.assertRaises(ValueError):
                scattering(a, a)
        with self.assertRaises(ValueError):
            terminate(np.broadcast_to(np.eye(4), self.s.shape), ideal({}))
        with self.assertRaises(ValueError):
            terminate(self.s, ideal({}) * 1.1)

    def test_frequency_wise_limits_without_clipping(self):
        s = np.zeros_like(self.s)
        s[32, 1, 2] = 0.001
        s[-1, 0, 0] = 1.005
        q = quality(s)
        self.assertFalse(q["reciprocity_ok"])
        self.assertEqual(q["worst_pair"], ["P1", "S1"])
        self.assertTrue(q["passivity_ok"])
        s[-1, 0, 0] += 1e-7
        s[32, 2, 1] = 0.001
        q = quality(s)
        self.assertFalse(q["passivity_ok"])
        self.assertEqual(q["passivity_mhz"], 2480)
        self.assertTrue(q["reciprocity_ok"])

    def test_ideal_through_and_capacitor(self):
        s = np.zeros_like(self.s)
        s[:, 0, 2] = s[:, 2, 0] = 1
        for state, g in [({}, 1), ({"S1": "link"}, -1)]:
            np.testing.assert_allclose(terminate(s, ideal(state))[0], g)
        z = 1 / (2j * np.pi * FREQ * 1.5e-12)
        np.testing.assert_allclose(
            terminate(s, ideal(STATES["series"]))[0], (z - Z0) / (z + Z0)
        )
        for state in [
            {"J1": 1},
            {"S1": True},
            {"P2": "link"},
            {"P1": -1},
            {"P2": np.nan},
        ]:
            with self.assertRaises(ValueError):
                ideal(state)

    def test_verdict_rank_and_worst_error_are_independent(self):
        ok = compare(self.s, self.traces, self.traces)
        self.assertEqual(ok["method"], "circuit")
        self.assertEqual(ok["fullwave_order"], ["series", "output", "input", "direct"])
        for key, change in [
            ("verdicts", dict(input=np.full(len(FREQ), 0.315))),
            ("order", dict(direct=self.traces["input"])),
            ("order", dict(direct=self.traces["series"], series=self.traces["direct"])),
            ("worst_error", dict(series=self.traces["series"] * 0.8)),
        ]:
            report = compare(self.s, self.traces, {**self.traces, **change})
            self.assertFalse(report["gates"][key])
            self.assertEqual(report["method"], "per_assembly_fullwave")
            with self.assertRaises(ValueError):
                predict(self.tmp / "absent.s2p", self.s, report)
        with self.assertRaises(ValueError):
            compare(self.s, {}, self.traces)

    @unittest.skipUnless(HAS_RF, "optional scikit-rf")
    def test_circuit_independent_and_touchstone_order(self):
        s = self.s.copy()
        s[:, 0, 2] += 0.012j  # break symmetry to detect a hidden transpose
        touchstone(self.tmp / "test.s4p", s)
        for state in STATES.values():
            _, check = checked_load(self.s, ideal(state))
            self.assertLess(check["max_delta_gamma"], 1e-12)

    def test_timebase_and_probe_offset(self):
        t = np.arange(80) * 1e-11 + 4e-13
        v = np.sin(2 * np.pi * FREQ[40] * t)
        path = self.tmp / "probe"
        np.savetxt(path, np.column_stack((t, v)))
        np.testing.assert_allclose(
            fourier(path),
            2e-11 * np.array([sum(v * np.exp(-2j * np.pi * f * t)) for f in FREQ]),
            atol=1e-21,
        )
        t[19] += 1e-12
        np.savetxt(path, np.column_stack((t, v)))
        with self.assertRaises(ValueError):
            fourier(path)

    def test_hash_guard_detects_artifact_change(self):
        src = self.tmp / "trace"
        src.write_bytes(b"original")
        save(self.tmp / "manifest.json", {"trace": digest(src)})
        h = digest(self.tmp / "manifest.json")
        evidence(self.tmp, h)
        src.write_bytes(b"replacement")
        with self.assertRaises(ValueError):
            evidence(self.tmp, h)
        with self.assertRaises(FileExistsError):
            run(self.tmp)

    def test_known_series_network_without_ground_path(self):
        z = 0.3 + 1 / (2j * np.pi * FREQ * 1.5e-12)
        r = z / (z + 2 * Z0)
        s = np.array([[r, 1 - r], [1 - r, r]]).transpose(2, 0, 1)
        np.testing.assert_allclose(
            as_floating(FREQ, s, Z0), (z - Z0) / (z + Z0), atol=2e-15
        )
        for freq, data, z0 in [
            (FREQ, s * 0.9, Z0),
            (FREQ, s * 1.1, Z0),
            (FREQ, s, 75),
            (FREQ[::-1], s, Z0),
            (FREQ[1:], s[1:], Z0),
            (FREQ[::40], s[::40], Z0),
        ]:
            with self.assertRaises(ValueError):
                as_floating(freq, data, z0)
        path = self.tmp / "unknown.s2p"
        path.write_bytes(b"unknown")
        with self.assertRaises(ValueError):
            component(path)

    def test_quadrature_and_empty_cell(self):
        axes = [
            [7.9, 8, 8.45, 8.8, 9.0],
            [9, 9.1, 9.35, 9.5, 9.65, 9.9, 10],
            [-1.8, -1, -0.75],
        ]
        face = gaps(0.8)["P2"]
        plan = probes(axes, "P2", face)
        self.assertEqual(len(plan["u"]), 5)
        self.assertAlmostEqual(sum(v["weight"] for v in plan["u"]), 1.0)
        np.testing.assert_allclose([v["weight"] for v in plan["i"]], [0.5625, 0.4375])
        cell = dielectric(face, plan)
        self.assertAlmostEqual(cell["cell_fF"], 9.3384012088125, places=6)
        cells = {k: cell for k in PORTS[1:]}
        gamma = ideal(STATES["direct"], cells)
        self.assertTrue((abs(gamma[:, 0]) < 1).all())
        self.assertTrue((gamma[:, 1] == -1).all())
        dt = 2e-13
        v = np.ones((len(FREQ), 1), complex)
        i = -(
            np.cos(np.pi * FREQ * dt) / 50
            + 2j * np.sin(np.pi * FREQ * dt) * cell["cell_fF"] * 1e-15 / dt
        )[:, None]
        self.assertLess(
            check_termination(FREQ, v, i, {"P2": face}, {"P2": plan}, "S1", dt, 50),
            1e-14,
        )
        with self.assertRaises(ValueError):
            check_termination(FREQ, v, -i, {"P2": face}, {"P2": plan}, "S1", dt, 50)
        with self.assertRaises(ValueError):
            probes(axes, "P2", gaps(0.6)["P2"])
