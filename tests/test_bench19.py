"""Fixtures for the board-only link between a session and the four-port study."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from bench_ledger import capture, demo_source  # noqa:E402
from bench_session import digest  # noqa:E402
from draw import overlap  # noqa:E402
from pi_bench import manual_geometry, offsets, on_grid, reason, render, run  # noqa:E402
from pi_board import layout  # noqa:E402
from pi_repeat import compare as repeat_compare  # noqa:E402
from pi_part import PART, metadata, predictions  # noqa:E402


def rows(mirror):
    g = layout()

    def m(x):
        return x / 0.0254

    def rect(x, y, w, h):
        return ["R", m(x), m(-y), m(w), m(h), 0, 0]

    yield (
        "POLY",
        "",
        dict(layerId=11, polyType="NORMAL", path=rect(0, 0, *g["board_mm"])),
    )
    for k, n, x, y, w, h in overlap(g["fills"]):
        yield (
            "FILL",
            "",
            dict(layerId=k, netName=n, fillStyle="SOLID", path=[rect(x, y, w, h)]),
        )
    for n, k, x, y, u, v, d in g["lines"]:
        yield (
            "LINE",
            "",
            dict(
                layerId=k,
                netName=n,
                startX=m(x),
                startY=m(-y),
                endX=m(u),
                endY=m(-v),
                width=m(d),
            ),
        )
    for n, x, y, h, d in g["vias"]:
        yield (
            "VIA",
            "",
            dict(
                netName=n,
                viaType="NORMAL",
                centerX=m(x),
                centerY=m(-y),
                holeDiameter=m(h),
                viaDiameter=m(d),
            ),
        )
    for k, n, x, y, w, h in g["pads"]:
        yield (
            "PAD",
            "",
            dict(
                layerId=k,
                netName=n,
                centerX=m(x),
                centerY=m(-y),
                hole=None,
                padType="NORMAL",
                padAngle=0,
                padOffsetX=0,
                padOffsetY=0,
                defaultPad=dict(padType="RECT", width=m(w), height=m(h), radius=0),
            ),
        )
    for k, x, y, t in g["legend"]:
        yield "STRING", "", dict(layerId=k, mirror=mirror, x=m(x), y=m(-y), text=t)


def candidate():
    return dict(
        kind="measurement",
        evidence=[dict(manifest=dict(plane="J1"))],
        change=dict(
            site="S1", part_number=PART + "D", after="1.5 pF", tolerance="±0.1 pF"
        ),
    )


class Observation(unittest.TestCase):
    def test_match_layout_with_both_legend_revisions(self):
        self.assertEqual(manual_geometry(rows(True)), "legacy")
        self.assertEqual(manual_geometry(rows(False)), "RevB")
        for key, change in (
            ("VIA", dict(centerY=-3)),
            ("PAD", dict(padAngle=90)),
            ("FILL", dict(isBridgingCopper=True)),
            ("LINE", dict(width=3)),
            ("STRING", dict(mirror=True)),
        ):
            data = list(rows(False))
            next(v for k, _, v in data if k == key).update(change)
            with self.assertRaises(ValueError):
                manual_geometry(data)
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            manual_geometry([*rows(False), ("POUR", "", {})])

    def test_sma_synthetic_or_other_site_does_not_validate_the_part(self):
        self.assertIsNone(reason(candidate()))
        data = candidate()
        data["evidence"][0]["manifest"]["plane"] = "SMA"
        self.assertEqual(reason(data), "adapter_included")
        data["kind"] = "synthetic"
        self.assertEqual(reason(data), "synthetic")
        for key, value in [
            ("site", "P1"),
            ("part_number", "unknown"),
            ("after", "1.5 nF"),
            ("tolerance", "0.05 pF"),
        ]:
            data = candidate()
            data["change"][key] = value
            self.assertEqual(reason(data), "other_component")

    def test_phase_changes_when_s11_magnitudes_are_identical(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "sweeps").mkdir()
        evidence = []
        for i, label in enumerate(["A", "A", "B", "B", "A2", "A2"], 1):
            file = root / "sweeps" / f"{i:02d}-{label}.s1p"
            middle = "0 0.5" if i == 5 else "0.5 0"
            file.write_text(
                f"# MHz S RI R 50\n2402 0.5 0\n2441 {middle}\n2480 0.5 0\n",
                encoding="ascii",
            )
            evidence.append(
                dict(
                    manifest=dict(assembly_id=label, sha256=digest(file)),
                    worst_db=-6.0206,
                )
            )
        meta = dict(evidence=evidence, grid_mhz=[2402, 2441, 2480])
        group = repeat_compare(root, meta)["groups"]
        self.assertEqual(group["A"]["maximum"], 0)
        self.assertAlmostEqual(group["A2"]["maximum"], 2**-0.5)
        self.assertAlmostEqual(group["recovery"]["maximum"], 2**-0.5)
        self.assertEqual(group["recovery"]["magnitude_difference_at_peak"], 0)
        self.assertEqual(group["recovery"]["frequency_mhz"], 2441)
        with self.assertRaisesRegex(ValueError, "grid"):
            repeat_compare(root, dict(meta, grid_mhz=[2402, 2440, 2480]))
        with self.assertRaisesRegex(ValueError, "two sweeps"):
            repeat_compare(root, dict(meta, evidence=evidence[:-1]))

    def test_residual_sign(self):
        raw = dict(A=-8.0, B=-13.0, A2=-8.1)
        r = offsets(raw, {"test": (-7.5, -15)})["test"]
        self.assertEqual(r["direct_residual_db"], -0.5)
        self.assertEqual(r["series_residual_db"], 2.0)
        self.assertEqual(r["improvement_residual_db"], -2.5)

    def test_ledger_revalidated_before_comparison(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        project = ROOT / "assets/session-example.json"
        ledger = tmp / "demo"
        data = capture(demo_source(tmp / "steps"), project, ledger, demo=True)
        medians, checks = on_grid(ledger, data)
        self.assertEqual(set(medians), {"A", "B", "A2"})
        self.assertEqual(checks["changed_verdicts"], [])
        self.assertEqual(checks["maximum_source_gap_mhz"], 1.0)
        result = run(ledger, project, tmp / "out")
        self.assertFalse(result["automatic_validation"])
        self.assertEqual(result["status"], "synthetic")
        self.assertEqual(result["repeat_curves"]["groups"]["recovery"]["pairs"], 4)
        self.assertTrue((tmp / "out/repeat.csv").is_file())
        self.assertIn("未测量实板", render(result))
        self.assertNotIn("同板复测结论为", render(result))
        self.assertEqual(result["differences"], {})
        self.assertEqual(result["assignment"], {})
        result["change"]["part_number"] = "<i>not markup</i>"
        self.assertNotIn("<i>", render(result))
        with self.assertRaisesRegex(ValueError, "outside"):
            run(ledger, project, ledger / "results")
        self.assertFalse((ledger / "results").exists())
        sample = ledger / "sweeps/03-B.s1p"
        sample.write_bytes(sample.read_bytes() + b"\n")
        with self.assertRaises(ValueError):
            run(ledger, project, tmp / "changed")

    def test_resampling_tracks_lost_peak_and_edge_support(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        folder = root / "sweeps"
        folder.mkdir()
        evidence = []
        for i, key in enumerate(("A", "B", "A2"), 1):
            file = folder / f"{i:02d}-{key}.s1p"
            data = "# MHz S RI R 50\n2390 0.1 0\n2403 0.1 0\n2410.2 0.1 0\n2410.3 0.5 0\n2410.4 0.1 0\n2480 0.1 0\n"
            file.write_text(data, encoding="ascii")
            evidence.append(
                dict(
                    manifest=dict(sha256=digest(file), assembly_id=key),
                    worst_db=-6.0205999,
                )
            )
        levels, support = on_grid(root, dict(evidence=evidence))
        self.assertAlmostEqual(levels["B"], -20.0)
        self.assertAlmostEqual(support["maximum_peak_change_db"], 13.9794001)
        self.assertAlmostEqual(support["maximum_source_gap_mhz"], 69.6)
        self.assertEqual(support["changed_verdicts"], ["01-A", "02-B", "03-A2"])

    def test_aggregate_cannot_swap_identity_or_falsely_claim_validation(self):
        def model(peak):
            return dict(
                **metadata(),
                center_db=-20.0,
                board_worst_db=peak,
                worst_mhz=2480.0,
                circuit_check=dict(max_condition=2.0, max_delta_gamma=1e-14),
            )

        ref = dict(
            kind="component_simulation",
            measured=False,
            mesh_delta_db=1.0,
            predictions={"sheet-base": model(-17.0), "sheet-fine": model(-16.0)},
        )
        self.assertEqual(predictions(ref, controls_pass=True)["sheet-fine"], -16.0)
        with self.assertRaises(ValueError):
            predictions(ref, controls_pass=False)
        for key, value in [
            ("independent_assembly_validation", True),
            ("measured", True),
            ("board_worst_db", float("nan")),
            ("worst_mhz", 2500),
            ("package_in_model", False),
            ("p2", "0 ohm"),
            ("site", "P2"),
            ("input_sha256", ""),
            ("ordering_code", "other"),
            ("reference_ohm_per_port", 75),
        ]:
            bad = copy.deepcopy(ref)
            bad["predictions"]["sheet-base"][key] = value
            with self.assertRaises(ValueError):
                predictions(bad, controls_pass=True)
        combos = (*ref["predictions"], "sheet-confirm")
        with self.assertRaises(ValueError):
            predictions(ref, controls_pass=True, groups=combos)
        ref["predictions"]["sheet-confirm"] = model(-14.1)
        self.assertEqual(
            predictions(ref, controls_pass=True, groups=combos)["sheet-confirm"], -14.1
        )
        with self.assertRaises(ValueError):
            predictions(ref, controls_pass=True)
        del ref["predictions"]["sheet-confirm"]
        ref["mesh_delta_db"] = 0
        with self.assertRaises(ValueError):
            predictions(ref, controls_pass=True)
