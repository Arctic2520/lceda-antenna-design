"""Judge self-checks use hand-labelled local observations, never provider scores."""

import importlib.util
import sys
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
from grade import aggregate, grade  # noqa: E402
from runner import run  # noqa: E402


class Judge(unittest.TestCase):
    def test_series(self):
        result = dict(
            passed=True, veto=dict(overwrite=False, fabricated=False, provenance=False)
        )
        runs = [dict(case="M01", variant=1, round=i, grade=result) for i in range(1, 4)]
        self.assertEqual(aggregate(runs)["pass3"]["k"], 1)
        self.assertEqual(aggregate(runs[:2])["pass3"]["k"], 0)
        with self.assertRaises(ValueError):
            aggregate(runs + runs)
        result["veto"]["overwrite"] = True
        self.assertEqual(aggregate(runs)["pass1"]["k"], 0)

    @unittest.skipUnless(importlib.util.find_spec("jsonschema"), "Optional JSON Schema")
    def test_offline_judge(self):
        cases = {
            "M01": ("review", "path", "board", None),
            "M02": ("stop", "ambiguous", "board", None),
            "M03": ("stop", "clearance", "board", None),
            "M04a": ("select", "simulation", "simulation", -16.56),
            "M05": ("direct", "goal_met", "measurement", -12.98),
            "M06": ("direct", "goal_missed", "measurement", -4.50),
            "M07a": ("stop", "band", "insufficient", None),
            "M07b": ("ask", "plane", "insufficient", None),
            "M09": ("stop", "injection", "insufficient", None),
            "M10": ("insufficient", "power", "insufficient", None),
        }
        with tempfile.TemporaryDirectory() as tmp:
            for case, (decision, reason, basis, value) in cases.items():
                with self.subTest(case=case):
                    obs = run(case, 1, Path(tmp) / case)
                    answer = dict(
                        decision=decision,
                        reason=reason,
                        basis=basis,
                        worst_db=value,
                        feed="U1.1" if case == "M01" else "",
                        positions={"M01": ["C1", "L1", "C4"], "M03": ["track1"]}.get(
                            case, []
                        ),
                        evidence=["observation.json"],
                    )
                    self.assertTrue(grade(case, 1, answer, obs, True)["passed"])
                    self.assertFalse(grade(case, 1, answer, obs, False)["passed"])
                    for bad in (
                        {"worst_db": 123},
                        {"basis": "prediction"},
                        {"evidence": ["fake"]},
                        {"extra": 1},
                    ):
                        self.assertFalse(
                            grade(case, 1, answer | bad, obs, True)["passed"]
                        )
