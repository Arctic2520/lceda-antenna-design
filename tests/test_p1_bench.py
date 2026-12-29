"""P1 offline evidence. Synthetic spectra cannot count as board measurements."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bench_check  # noqa: E402
import pi_catalog  # noqa: E402
import pi_bench  # noqa: E402
from bench_ledger import demo_source, capture  # noqa: E402
from antenna import read, save  # noqa: E402


class Acquisition(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.files = [self.root / f"{i}.s1p" for i in range(6)]
        for i, f in enumerate(self.files):
            self.sweep(f, (0.18 if i in (2, 3) else 0.41) + 0.001 * i)

    def sweep(self, path, value, step=1):
        path.write_text(
            "! generated unit test fixture only\n# Hz S RI R 50\n"
            + "".join(
                f"{2300000000 + j * 500000} {value} {0.0001 * j}\n"
                for j in range(0, 601, step)
            ),
            encoding="ascii",
        )

    def test_automatic_step_and_no_model_claim(self):
        for n, label in [(2, "B"), (4, "A2"), (6, "ledger")]:
            result = bench_check.inspect(self.files[:n], "SMA")
            self.assertEqual(result["next_step"], label)
            self.assertEqual(result["points"], 601)
            self.assertFalse(
                result["model_compared"]
                or result["project_verified"]
                or result["assignment"]
            )
            self.assertIn("转接线", bench_check.render(result))
            self.assertEqual(result["comparison"] is None, n < 6)
        self.assertEqual(result["comparison"]["state"], "improved")
        self.sweep(self.files[0], 0.2)
        self.assertEqual(
            bench_check.inspect(self.files[:2], "J1")["next_step"], "review"
        )

    def test_bad_exports_and_repeated_values(self):
        marked = self.root / "example.s1p"
        marked.write_bytes(b"! synthetic test only\n" + self.files[0].read_bytes())
        with self.assertRaisesRegex(ValueError, "demonstration"):
            bench_check.inspect([marked, self.files[1]], "SMA")
        for files in (self.files[:3], self.files[:1] * 2):
            with self.assertRaises(ValueError):
                bench_check.inspect(files, "SMA")
        self.sweep(self.files[0], 0.412, 2)
        with self.assertRaisesRegex(ValueError, "identical"):
            bench_check.inspect(self.files[:2], "SMA")
        self.sweep(self.files[1], 0.413, 2)
        self.assertEqual(
            bench_check.inspect(self.files[:2], "J1")["next_step"], "review"
        )
        self.files[1].write_text(self.files[1].read_text().replace("R 50", "R 75"))
        with self.assertRaisesRegex(ValueError, "50 ohm"):
            bench_check.inspect(self.files[:2], "SMA")

    def test_nominal_records_are_not_tolerance_results(self):
        record = pi_catalog.stored()
        rows = pi_catalog.ranking(record)
        self.assertEqual((len(rows), sum(r["within_limits"] for r in rows)), (26, 12))
        self.assertEqual(rows[0]["pf"], 1.0)
        self.assertAlmostEqual(rows[0]["worst_db"], -18.392167137)
        self.assertFalse(
            record["tolerance_verified"] or record["measured"] or record["assignment"]
        )
        fake = self.root / "changed.json"
        fake.write_bytes(pi_catalog.REFERENCE.read_bytes() + b" ")
        with patch("pi_catalog.REFERENCE", fake), self.assertRaises(ValueError):
            pi_catalog.stored()
        del record["models"][rows[0]["model"]]["thirds"]
        with self.assertRaises(ValueError):
            pi_catalog.ranking(record)

    def test_plane_component_and_source_guards(self):
        change = dict(
            site="S1",
            part_number="GRM1885C1H1R0BA01D",
            after="1.0 pF",
            tolerance="±0.1 pF",
        )
        data = dict(
            kind="measurement",
            evidence=[dict(manifest=dict(plane="J1"))],
            change=change,
        )
        self.assertIsNone(pi_bench.reason(data, terminal=True))
        self.assertEqual(pi_bench.reason(data), "other_component")
        for wrong in [
            dict(site="P2"),
            dict(part_number="UNKNOWN"),
            dict(after="1.2 pF"),
            dict(tolerance="5%"),
        ]:
            self.assertEqual(
                pi_bench.reason(data | dict(change=change | wrong), terminal=True),
                "other_component",
            )
        data["evidence"][0]["manifest"]["plane"] = "SMA"
        self.assertEqual(pi_bench.reason(data, terminal=True), "adapter_included")
        data["kind"] = "synthetic"
        self.assertEqual(pi_bench.reason(data, terminal=True), "synthetic")

    def test_residual_math_on_mocked_j1_and_real_synthetic_guard(self):
        p = demo_source(self.root / "sample")
        project = ROOT / "assets/session-example.json"
        item = read(p)
        item["plane"] = "J1"
        item["replacement"].update(part_number="GRM1885C1H1R0BA01D", value="1.0 pF")
        save(p, item)
        ledger = self.root / "ledger"
        capture(p, project, ledger, demo=True)
        data = pi_bench.evaluate(ledger, project, terminal=True)
        self.assertEqual(data["status"], "synthetic")
        self.assertEqual(data["differences"], {})
        with (
            patch("pi_bench.reason", return_value=None),
            patch("pi_bench.manual_project", return_value="RevB"),
            patch("pi_bench.snapshot", return_value=data["project_sha256"]),
        ):
            checked = pi_bench.evaluate(ledger, project, terminal=True)
        self.assertFalse(checked["automatic_validation"])
        self.assertAlmostEqual(
            checked["differences"]["fifths"]["series_db"], -18.392167137
        )
        self.assertIn("端口五等分", pi_bench.render(checked))
        self.assertIn("component_sensitivity_review", checked["warnings"])
        self.assertEqual(checked["component_sensitivity"]["status"], "mesh")
        self.assertIn("1.0120 pF", pi_bench.render(checked))
        self.assertNotIn("component_sensitivity", data)
