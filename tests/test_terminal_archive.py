"""Recompute the bundled sensitivity table using port voltages and KCL."""

import csv
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pi_convergence import GRIDS, study  # noqa: E402
from pi_confirm import replay  # noqa: E402
from pi_resolve import fine_sweep, screen  # noqa: E402
from toolkit import execute  # noqa: E402

SOURCE = ROOT / "examples/v2.0/convergence"
SITES = ("P1", "S1", "P2")


def network(folder):
    # Read the full matrix independently of the replay parser.
    raw = np.fromstring(
        " ".join((folder / "fixture.s4p").read_text(encoding="ascii").splitlines()[2:]),
        sep=" ",
    ).reshape(81, 33)
    s = (raw[:, 1::2] + 1j * raw[:, 2::2]).reshape(81, 4, 4)
    y = np.linalg.solve(np.eye(4) + s, np.eye(4) - s) / 50
    cells = json.loads((folder / "review.json").read_text(encoding="utf8"))["cell"]
    return y, 2j * np.pi * raw[:, 0], cells


def nodal(net, site, pf):
    y, jw, cells = net
    # Clamp J1 to 1 V. A copper bridge fixes the S1 gap voltage at zero,
    # so remove that unknown. KCL at each floating port gives J1 current.
    indices = [1, 2, 3] if site == "S1" else [1, 3]
    a = y[:, indices][:, :, indices].copy()
    for j, i in enumerate(indices):
        name = SITES[i - 1]
        c = cells[name]
        a[:, j, j] += (
            jw * pf * 1e-12
            if name == site
            else (c["cell_uS"] * 1e-6 + jw * c["cell_fF"] * 1e-15)
        )
    voltages = np.linalg.solve(a, -y[:, indices, :1])
    amps = y[:, 0, 0] + (y[:, :1, indices] @ voltages)[:, 0, 0]
    return (1 - 50 * amps) / (1 + 50 * amps)


def direct(folder):
    with (folder / "comparison.csv").open(encoding="ascii") as f:
        return max(
            20
            * math.log10(math.hypot(float(r["fullwave_re"]), float(r["fullwave_im"])))
            for r in csv.DictReader(f)
            if r["case"] == "direct"
        )


class TerminalArchive(unittest.TestCase):
    def test_all_candidates_by_admittance(self):
        summary, rows = screen(SOURCE, study(SOURCE), validate=False)
        self.assertEqual(summary["status"], "require_circuit_check")
        self.assertIsNone(summary["proposed_simulation"])
        sensitivity = summary["ranking_sensitivity"]
        self.assertFalse(sensitivity["stable_first"])
        self.assertEqual(
            [sensitivity["by_grid"][g][0]["nominal_pf"] for g in GRIDS], [1.2, 1.2, 1.1]
        )
        self.assertAlmostEqual(sensitivity["gap_db"], 0.0137143893)
        self.assertEqual(len(rows), 84)
        baseline = [direct(SOURCE / g) for g in GRIDS]
        nets = [network(SOURCE / g) for g in GRIDS]
        scores = {
            (s, n): [20 * math.log10(max(abs(nodal(net, s, n / 10)))) for net in nets]
            for s in SITES
            for n in range(2, 32)
        }
        accepted = []
        for row in rows:
            s = row["site"]
            center = round(row["nominal_pf"] * 10)
            values = np.array([scores[s, center + offset] for offset in (-1, 0, 1)])
            np.testing.assert_allclose(values, row["values_db"], rtol=0, atol=1e-9)
            worst = values.max()
            gain = (baseline - values).min()
            spread = np.ptp(values, axis=1).max()
            ok = worst <= -10 and gain > 0 and spread <= 1
            self.assertEqual(row["eligible"], ok)
            self.assertAlmostEqual(row["min_gain_vs_direct_db"], gain)
            self.assertAlmostEqual(row["worst_db"], worst)
            self.assertAlmostEqual(row["max_grid_spread_db"], spread)
            if ok:
                accepted.append((worst, s, center))
        accepted.sort()
        self.assertEqual(len(accepted), 19)
        self.assertEqual([r[1:] for r in accepted[:2]], [("S1", 12), ("S1", 11)])
        self.assertAlmostEqual(accepted[1][0] - accepted[0][0], 0.0137143893)
        self.assertEqual(
            [(r["site"], round(10 * r["nominal_pf"])) for r in rows if r["eligible"]],
            [r[1:] for r in accepted],
        )

    def test_interior_spread_by_an_independent_voltage_solve(self):
        data = study(SOURCE)
        _, rows = screen(SOURCE, data, validate=False)
        report, points = fine_sweep(SOURCE, data, rows[0])
        self.assertEqual(len(points), 201)
        self.assertTrue(report["within_limits"])
        self.assertAlmostEqual(report["max_spread_db"], 0.9690566513)
        self.assertEqual(report["max_spread_pf"], 1.166)
        self.assertGreater(report["max_spread_db"], rows[0]["max_grid_spread_db"])
        for g in GRIDS:
            net = network(SOURCE / g)
            for i, point in enumerate(points):
                self.assertEqual(point["pf"], (1100 + i) / 1000)
                self.assertAlmostEqual(
                    point[g], 20 * math.log10(max(abs(nodal(net, "S1", point["pf"]))))
                )

    def test_tool_and_historical_decisions_are_separate(self):
        folder = ROOT / "examples/v1.7/pi"
        original = execute(folder, "pi_compare", "direct.s1p")
        latest = execute(folder, "pi_terminal", "direct.s1p")
        self.assertEqual(original["use"], "per_assembly_fullwave")
        self.assertEqual(latest["use"], "circuit_screening")
        self.assertEqual(latest["four_port"]["eligible"], 19)
        check = latest["four_port"]["confirmation"]
        self.assertEqual(check["status"], "ideal_load_confirmed")
        self.assertEqual(check["count"], 9)
        self.assertEqual(check["assemblies"]["nominal"], {"S1": 1.2})
        self.assertFalse(
            check["assignment"] or check["component_verified"] or check["measured"]
        )
        self.assertFalse(
            latest["measured"] or latest["assignment"] or latest["candidates"]
        )

    def test_loaded_spectra_and_independent_circuit(self):
        folder = SOURCE.parent / "confirmation"
        result = replay(SOURCE, folder)
        with (folder / "loaded.csv").open(encoding="ascii") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 729)
        self.assertAlmostEqual(result["worst_db"], -15.4894407294)
        self.assertAlmostEqual(result["max_error_db"], 0.1878657771)
        self.assertAlmostEqual(max(result["spread_db"].values()), 0.9429899526)
        for g in GRIDS:
            net = network(SOURCE / g)
            for n, key in enumerate(("low", "nominal", "high"), 11):
                samples = [r for r in rows if (r["grid"], r["corner"]) == (g, key)]
                self.assertEqual(
                    [float(r["Hz"]) for r in samples],
                    list(range(2402000000, 2480000001, 975000)),
                )
                fw = [
                    20 * math.log10(math.hypot(float(r["s11_re"]), float(r["s11_im"])))
                    for r in samples
                ]
                fast = 20 * np.log10(abs(nodal(net, "S1", n / 10)))
                cell = result["cases"][g][key]
                self.assertAlmostEqual(max(fw), cell["fullwave_db"])
                self.assertAlmostEqual(max(fast), cell["circuit_db"])
                self.assertAlmostEqual(max(abs(fw - fast)), cell["max_pointwise_db"])
                self.assertLess(max(fw), -10)
                self.assertLess(max(fw), direct(SOURCE / g))
                self.assertEqual(fw.index(max(fw)), 0 if n == 11 else 80)

    def test_missing_spectrum_or_changed_probe_evidence_fails_closed(self):
        folder = SOURCE.parent / "confirmation"
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("loaded.csv", "probes.json", "plan.json", "confirmation.json"):
            with self.subTest(name=name):
                target = shutil.copytree(folder, tmp / name)
                p = target / name
                if name == "loaded.csv":
                    p.write_bytes(b"\n".join(p.read_bytes().splitlines()[:-1]))
                else:
                    record = json.loads(p.read_text(encoding="utf8"))
                    if name == "probes.json":
                        record["fifths/check-S1-11"]["checks"]["end_db"] = -79.99
                    elif name == "plan.json":
                        record["nominal_pf"] = 1.1
                    else:
                        record["measured"] = True
                    p.write_text(json.dumps(record), encoding="utf8")
                with self.assertRaises(ValueError):
                    replay(SOURCE, target)

    def test_modified_grid_fails_closed(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())) / "case"
        shutil.copytree(SOURCE, tmp)
        mesh = tmp / "quarters/mesh.json"
        mesh.write_bytes(mesh.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            study(tmp)
