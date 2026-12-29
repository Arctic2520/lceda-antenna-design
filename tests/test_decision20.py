"""Offline RevB decision probes. All samples here are generated test vectors."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bench_check as check  # noqa:E402
import bench_decision as rules  # noqa:E402
import bench_parts  # noqa:E402


TRIAL = "GRM1885C1H1R1BA01D"


def context():
    return dict(
        kind="measurement",
        plane="SMA",
        manual_revb=True,
        setup_unchanged=True,
        board_id="board-k",
        calibration_id="cal-k",
        instrument="instrument-k",
        fixture="cable-k",
        posture="holder-k",
        ufl_mating_count=2,
        load_id="load-k",
        load_role="independent",
        load_plane="SMA",
        load_calibration_id="cal-k",
        replacement=dict(
            site="S1",
            part_number=TRIAL,
            value="1.1 pF",
            lot="lot-k",
            tolerance="±0.1 pF",
        ),
    )


def wave(db, phase, n=201, bounds=(2390, 2490)):
    lo, hi = bounds
    lines = ["! Generated unit test fixture only", "# MHz S DB R 50"]
    for i in range(n):
        f = lo + (hi - lo) * i / (n - 1)
        lines.append(
            f"{f:.9f} {db - 0.001 * (2480 - f):.10f} {phase + 0.4 * (f - 2402):.8f}"
        )
    return "\n".join(lines) + "\n"


def create(
    folder, values, *, load=(-31.4, -31.3), phase=None, n=201, bounds=(2390, 2490)
):
    folder.mkdir(parents=True, exist_ok=True)
    slots = rules.SLOTS[: len(values)] + ("L1", "L2")[: len(load)]
    angles = phase or [i * 0.9 + 1 for i in range(len(slots))]
    files = []
    for i, (k, val) in enumerate(zip(slots, list(values) + list(load), strict=True)):
        f = folder / (k + ".s1p")
        f.write_bytes(wave(val, angles[i], n, bounds).encode())
        files.append(f)
    return files[: len(values)], files[len(values) :]


def evaluate(folder, values, *, meta=None, role="independent", ref="SMA", **kw):
    a, b = create(folder, values, **kw)
    board = check.read_group(a, "SMA") if a else None
    load = check.read_group(b, ref, load=role) if b else None
    return check.assessment(board, load, context() if meta is None else meta)


class Policy(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def decide(self, *a, **kw):
        return evaluate(self.base, *a, **kw)

    def test_all_ordering_codes_match_the_interval_screen(self):
        import pi_sensitivity

        rows = pi_sensitivity.ranking(pi_sensitivity.stored())
        data = {p["part"]: p for p in bench_parts.table()}
        self.assertEqual(len(rows), len(data))
        for row in rows:
            code = row["model"] + "D"
            self.assertEqual(data[code], bench_parts.lookup("  " + code.lower()))
            for name in (
                "nominal_pf",
                "worst_db",
                "worst_pf",
                "worst_mhz",
                "spread_bound_db",
            ):
                self.assertEqual(row[name], data[code][name])
            part = context()["replacement"]
            part.update(part_number=code, value=str(row["nominal_pf"]) + " pF")
            issues = []
            rules._check_part(part, lambda *args: issues.append(args))
            self.assertFalse(issues)
            part["tolerance"] = "±0.2 pF"
            rules._check_part(part, lambda *args: issues.append(args))
            self.assertEqual(issues, [("part_mismatch", "B")])
        valid = [r for r in rows if r["status"] == "screened"]
        best = bench_parts.candidate(-10)
        self.assertEqual(best["part"], valid[0]["model"] + "D")
        self.assertEqual((best["checked"], best["eligible"]), (26, 9))
        self.assertEqual(best["eligible"], len(valid))
        self.assertFalse(best["measured"] or best["tolerance_verified"])
        with self.assertRaises(ValueError):
            bench_parts.candidate(-100)

    def test_missing_or_changed_study_never_yields_a_part(self):
        folder = self.base / "broken"
        folder.mkdir()
        for entry in ("catalog.json", "nominal.json", "sensitivity.json"):
            original = (bench_parts.PARTS / entry).read_bytes()
            (folder / entry).write_bytes(original + b" ")
            with patch.object(bench_parts, "PARTS", folder):
                result = self.decide((-8.6, -8.5))
                self.assertEqual(result["confidence"], "incomplete")
                self.assertEqual(result["action"], "complete_record")
                self.assertIsNone(result["candidate"])
                self.assertIn("catalog", {i["code"] for i in result["issues"]})
                self.assertEqual(self.decide((-12.5, -12.6))["action"], "keep_link")
                self.assertEqual(
                    self.decide((-8.6, -8.5, -13, -13.1))["action"], "complete_record"
                )
            (folder / entry).write_bytes(original)

    def test_acquisition_is_separate_from_advice(self):
        for a, want in [
            ((-12.2, -12.1), "keep_link"),
            ((-8.6, -8.5), "try_series"),
            ((-10.1, -9.9), "retest"),
            ((-10, -10.2), "retest"),
            ((-10.1, -10.2), "retest"),
            ((-9.8, -9.9), "retest"),
            ((-8.6, -8.5, -12, -12.1), "restore_link"),
        ]:
            with self.subTest(values=a):
                dec = self.decide(a)
                self.assertEqual(dec["action"], want)
                self.assertEqual(bool(dec["candidate"]), want == "try_series")
                if dec["candidate"]:
                    self.assertTrue(dec["candidate"]["trial_only"])
                    self.assertEqual(dec["candidate"]["part"], TRIAL)
                    self.assertEqual(dec["candidate"], bench_parts.candidate(-10))
                self.assertFalse(
                    dec["assignment"]
                    or dec["calibration_verified"]
                    or dec["model_compared"]
                )
                if len(a) == 2 and want != "retest":
                    files, _ = create(self.base, a)
                    summary = check.inspect(files, "SMA")
                    self.assertEqual(summary["next_step"], "B")
                    self.assertIsNone(summary["decision"]["candidate"])
                    self.assertEqual(
                        summary["decision"]["action"],
                        "hold_link" if want == "keep_link" else "complete_record",
                    )

    def test_change_and_absolute_goal_are_separate(self):
        for a, want, passes, verdict in [
            ((-8, -8.2, -9.4, -9.6, -8.1, -8.3), "review_match", False, "improved"),
            ((-10.1, -10.3, -10.3, -10.5, -10.3, -10.5), "retest", True, "withheld"),
            (
                (-12.1, -12.3, -12.3, -12.5, -12.3, -12.5),
                "keep_link",
                True,
                "indistinguishable",
            ),
            (
                (-8, -8.1, -8.1, -8.2, -8.2, -8.3),
                "inconclusive",
                False,
                "indistinguishable",
            ),
            ((-8, -8.1, -12, -12.1, -8.1, -8.2), "confirm_trial", True, "improved"),
            ((-8, -8.1, -6, -6.1, -8.1, -8.2), "reject_trial", False, "worse"),
            ((-8, -8.1, -12, -12.1, -12.3, -12.4), "retest", True, "withheld"),
        ]:
            with self.subTest(want=want):
                dec = self.decide(a)
                self.assertEqual(
                    (dec["action"], dec["trial_pass"], dec["comparison"]),
                    (want, passes, verdict),
                )
                self.assertIsNone(dec["candidate"])

    def test_load_and_identity_guards(self):
        for kwargs, reason in [
            (dict(load=()), "load_count"),
            (dict(load=(-35,)), "load_count"),
            (dict(load=(-19, -18)), "load_mismatch"),
            (dict(load=(-20, -25)), "boundary"),
            (dict(role="calibration"), "load_identity"),
            (dict(role="unknown"), "load_identity"),
            (dict(ref="J1"), "plane"),
            (
                dict(meta=context() | dict(load_calibration_id="wrong")),
                "calibration_changed",
            ),
            (dict(meta=context() | dict(manual_revb=False)), "assembly"),
            (dict(meta=context() | dict(ufl_mating_count=True)), "count"),
            (dict(meta=context() | dict(plane="J1")), "plane"),
            (dict(meta=context() | dict(setup_unchanged=False)), "changed"),
            (dict(meta=context() | dict(kind="file_check")), "provenance"),
            (
                dict(meta=context() | dict(calibration_id="RECORD_CALIBRATION")),
                "metadata",
            ),
            (dict(n=101, bounds=(2300, 2600)), "coarse"),
            (dict(n=201, bounds=(2390.1, 2490.1)), "edge"),
        ]:
            with self.subTest(reason=reason):
                d = self.decide((-8.5, -8.6), **kwargs)
                self.assertIn(reason, [i["code"] for i in d["issues"]])
                self.assertIsNone(d["candidate"])
        board, loads = create(self.base, [-8.5, -8.6])
        loads[0].write_text(wave(-35, 15, n=301, bounds=(2350, 2500)))
        loads[1].write_text(wave(-34, 14, n=301, bounds=(2350, 2500)))
        x = check.read_group(board, "SMA")
        res = check.assessment(
            x, check.read_group(loads, "SMA", load="independent"), context()
        )
        self.assertIn("grid", [i["code"] for i in res["issues"]])
        for to, src in zip(loads, board, strict=True):
            to.write_bytes(
                src.read_bytes() + b"! a comment does not make this another sample"
            )
        with self.assertRaisesRegex(ValueError, "acquisition"):
            check.assessment(
                x, check.read_group(loads, "SMA", load="independent"), context()
            )

    def test_phase_only_motion_is_visible_at_its_frequency(self):
        item = self.decide([-8.5, -8.5], phase=[0, 75, 0, 1])
        self.assertIn("phase_repeat", [e["code"] for e in item["issues"]])
        self.assertEqual(item["confidence"], "retest")
        self.assertEqual(item["groups"][0]["peak_mhz"], 2480)
        item = self.decide(
            [-8.5, -8.6, -12.1, -12.2, -8.5, -8.6], phase=[0, 1, 4, 5, 91, 92, 0, 1]
        )
        self.assertIn("recovery_phase", [e["code"] for e in item["issues"]])
        self.assertEqual(item["comparison"], "withheld")

    def test_incomplete_b_provenance_and_synthetic_protection(self):
        for part in (
            None,
            {},
            dict(value="0R", lot="l", tolerance="1%", part_number="r", site="S1"),
        ):
            d = self.decide(
                [-8.5, -8.6, -12, -12.1, -8.7, -8.8],
                meta=context() | dict(replacement=part),
            )
            self.assertEqual(d["comparison"], "withheld")
            self.assertIsNone(d["candidate"])
        d = self.decide([-8.5, -8.6], meta=context() | dict(kind="synthetic"))
        self.assertEqual(d["source"], "synthetic")
        self.assertIsNone(d["candidate"])
        self.assertEqual(self.decide([])["action"], "measure_direct")
        self.assertNotEqual(self.decide([], role="unknown")["action"], "measure_direct")
