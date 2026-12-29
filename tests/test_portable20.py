"""Portable VNA checks on synthetic data. Cross-check the single-file HTML against Python."""

import cmath
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bench_check  # noqa: E402
import bench_ledger  # noqa: E402
from antenna import save, read  # noqa: E402

HTML = (ROOT / "assets/sweep.html").read_text("utf8")
CORE = re.search(r'<script id="sweep-core">(.*?)</script>', HTML, flags=re.S)[1]
PLANS = {
    101: (2402, 2480),
    201: (2390, 2490),
    301: (2350, 2500),
    401: (2300, 2600),
    601: (2300, 2600),
}


def raw(k, n=201, *, mag=None, bounds=None, unit="MHz", fmt="RI", v2=False):
    lo, hi = bounds or PLANS[n]
    scale = dict(Hz=1e6, kHz=1e3, MHz=1, GHz=0.001)[unit]
    lines = ["! Test fixture", f"# {unit} s {fmt} r 50"]
    if v2:
        lines.insert(0, "[Version] 2.0")
        lines.extend(
            ["[Number of Ports] 1", f"[Number of Frequencies] {n}", "[Network Data]"]
        )
    for i in range(n):
        f = lo + (hi - lo) * i / (n - 1)
        theta = math.radians(175 + (f - 2402) * 1.2 + k * 0.3)
        m = (
            (mag if mag is not None else (0.17 if k in (2, 3) else 0.4))
            + k * 0.0002
            + (f - 2441) * 0.00013
        )
        g = cmath.rect(m, theta)
        x, y = {
            "RI": (g.real, g.imag),
            "DB": (20 * math.log10(m), math.degrees(cmath.phase(g))),
            "MA": (m, math.degrees(cmath.phase(g))),
        }[fmt]
        lines.append(f"{f * scale:.13g} {x:.14g} {y:.14g} ! row")
    if v2:
        lines.append("[End]")
    return "\ufeff" + "\r\n".join(lines) + "\r\n"


def run_js(requests):
    program = (
        CORE
        + r"""
const jobs = JSON.parse(require('node:fs').readFileSync(0,'utf8'))
if(!globalThis.crypto) globalThis.crypto = require('node:crypto').webcrypto
async function verifyFiles(){
const results = await Promise.all(jobs.map(async ([entries,plane,role])=>{
  try {
    const files = entries.map(({name,text})=>({name, arrayBuffer:async()=>new TextEncoder().encode(text).buffer}))
    return Sweep.inspect(await Promise.all(files.map(Sweep.readFile)),plane,role).summary
  }
  catch(e){return {reason:e.message}}
}))
const demo=Sweep.inspect(Sweep.example(),'SMA',null,true).summary
process.stdout.write(JSON.stringify([results,Sweep.settings,demo]))
}
verifyFiles()
"""
    )
    result = subprocess.run(
        ["node", "-e", program],
        input=json.dumps(requests),
        text=True,
        encoding="utf8",
        capture_output=True,
        timeout=25,
        check=True,
    )
    return json.loads(result.stdout)


def entry(k, content):
    return dict(
        name=bench_check.STEMS[k].upper() + ".s1p",
        text=content,
        sha256=hashlib.sha256(content.encode("utf8")).hexdigest(),
    )


def flat_db(level, phase):
    return "# MHz S DB R 50\n" + "".join(
        f"{2402 + k * 0.5} {level} {phase}\n" for k in range(157)
    )


class Handheld(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def check(self, entries, load=None, plane="SMA"):
        paths = []
        for row in entries:
            path = self.root / row["name"]
            path.write_bytes(row["text"].encode("utf8"))
            paths.append(path)
        return bench_check.inspect(paths, plane, load=load)

    def test_independent_load_is_an_advisory_check(self):
        a, b = [dict(name=f"L{k}.s1p", text=raw(k, mag=0.042)) for k in (1, 2)]
        self.assertEqual(self.check([a], "independent")["next_step"], "review")
        for role in ("calibration", "unknown"):
            card = self.check([a, b], role)
            self.assertEqual(card["next_step"], "review")
            self.assertIn("原校准件", bench_check.render(card))
        card = self.check([a, b], "independent")
        self.assertEqual(card["next_step"], "A")
        self.assertEqual(card["kind"], "load_screen")
        self.assertFalse(card["calibration_verified"] or card["model_compared"])
        self.assertEqual(card["limit_db"], -20)
        self.assertLess(card["repeat"][0]["max_delta_gamma"], 0.002)
        self.assertEqual(
            self.check([a, b | dict(text=raw(2, mag=0.13))], "independent")[
                "next_step"
            ],
            "review",
        )
        self.assertIsNone(card["comparison"])
        self.assertIn("−20", bench_check.render(card))
        for role, vals in (
            ("bad", [a]),
            ("independent", [a, b, a]),
            ("unknown", [entry(0, raw(0))]),
        ):
            with self.assertRaises(ValueError):
                self.check(vals, role)

    def test_names_samples_and_wrong_reference_are_not_silently_accepted(self):
        a, b = entry(0, raw(0)), entry(1, raw(1))
        for pair in (
            [b, a],
            [a, b | dict(text=raw(0) + "! independent?")],
            [a, b | dict(text=raw(1).replace("! Test", "! SYNTHETIC DEMO"))],
            [a, b | dict(text=raw(1).replace("! Test", "! SIMULATION ONLY"))],
            [a, b | dict(text=raw(1).replace("! Test", "! 合成演示"))],
        ):
            with self.assertRaises(ValueError):
                self.check(pair)
        plan = bench_ledger.demo_source(self.root / "demo")
        for point in plan.parent.glob("*.s1p"):
            point.write_text(
                point.read_text().replace("R 50", "R 75"), encoding="ascii"
            )
        with self.assertRaisesRegex(ValueError, "50 ohm"):
            bench_ledger.capture(
                plan,
                ROOT / "assets/session-example.json",
                self.root / "invalid",
                demo=True,
            )
        self.assertFalse((self.root / "invalid").exists())

    def test_repeated_boundary_sweeps_keep_raw_phase_and_flag_review(self):
        plan = bench_ledger.demo_source(self.root / "near")
        config = read(plan)
        project = ROOT / "assets/session-example.json"
        for i, (s, level) in enumerate(
            zip(config["sweeps"], (-10, -10, -12, -12, -10.001, -9.999), strict=True)
        ):
            f = plan.parent / s["file"]
            f.write_text("! SYNTHETIC\n" + flat_db(level, i * 14 + 1), encoding="utf8")
        ledger = self.root / "precision"
        bench_ledger.capture(plan, project, ledger, demo=True)
        result = bench_ledger.verify(ledger, project)
        self.assertEqual(result["groups"]["A"], [-10, -10])
        self.assertEqual(result["passes_all"], dict(A=True, B=True, A2=False))
        self.assertIn("at_band_limit", result["warnings"])
        self.assertIn("split_band_verdict", result["warnings"])
        self.assertEqual(
            bench_check.distinguish([-10] * 2, [-10.4] * 2, [-10.2] * 2)["state"],
            "indistinguishable",
        )
        self.assertEqual(
            bench_check.distinguish([-10] * 2, [-10.401] * 2, [-10.2] * 2)["state"],
            "improved",
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js for threshold parity")
    def test_phase_roundoff_cannot_flip_a_board_or_load_screen(self):
        jobs = []
        for level, role in ((-10, None), (-20, "independent")):
            for diff in (0, -0.00001, 0.00001):
                entries = [
                    dict(
                        name=("L" if role else "A") + f"{i + 1}.s1p",
                        text=flat_db(level + diff, phase),
                    )
                    for i, phase in enumerate((1, 15))
                ]
                jobs.append((entries, "SMA", role))
        browser, _, _ = run_js(jobs)
        for i, ((entries, plane, role), web) in enumerate(
            zip(jobs, browser, strict=True)
        ):
            for data in (web, self.check(entries, role, plane)):
                self.assertFalse(data["repeat"][0]["split_verdict"])
                self.assertGreater(data["repeat"][0]["max_delta_gamma"], 0.02)
                self.assertEqual(
                    [x["passes"] for x in data["sweeps"]], [i % 3 != 2] * 2
                )
                if i % 3 == 0:
                    self.assertEqual(data["next_step"], "review")
                    self.assertIn("复测", data["warnings"][0])
                    self.assertEqual(
                        [x["worst_db"] for x in data["sweeps"]], [data["limit_db"]] * 2
                    )

    def test_same_201_point_fixture_from_import_to_repeat_and_verify(self):
        plan = bench_ledger.demo_source(self.root / "trial")
        config = read(plan)
        project = ROOT / "assets/session-example.json"
        config["replacement"].update(part_number="GRM1885C1H1R1BA01D", value="1.1 pF")
        originals = {}
        for i, s in enumerate(config["sweeps"]):
            s["file"] = bench_check.STEMS[i].upper() + ".s1p"
            f = plan.parent / s["file"]
            originals[f] = (
                raw(i, fmt=["RI", "DB", "MA"][i % 3], v2=i == 3)
                .replace("! Test fixture", "! SYNTHETIC")
                .encode()
            )
            f.write_bytes(originals[f])
        save(plan, config)
        ledger = self.root / "ledger"
        bench_ledger.capture(plan, project, ledger, demo=True)
        result = bench_ledger.verify(ledger, project)
        self.assertEqual(result["kind"], "synthetic")
        self.assertEqual(result["change"]["after"], "1.1 pF")
        self.assertEqual(len(result["grid_mhz"]), 157)
        self.assertEqual(result["passes_all"], dict(A=False, B=True, A2=False))
        self.assertEqual(result["state"], "improved")
        for f, b in originals.items():
            self.assertEqual(f.read_bytes(), b)

    @unittest.skipUnless(shutil.which("node"), "Node.js for numerical web parity")
    def test_cross_check_all_point_plans_formats_and_partial_groups(self):
        jobs = []
        for n in PLANS:
            entries = [
                entry(
                    i,
                    raw(
                        i,
                        n,
                        unit=["Hz", "kHz", "MHz", "GHz"][i % 4],
                        fmt=["RI", "MA", "DB"][i % 3],
                        v2=i % 2,
                    ),
                )
                for i in range(6)
            ]
            for count in (2, 4, 6):
                jobs.append((entries[:count], "J1" if n == 101 else "SMA", None))
        for role in ("calibration", "unknown", "independent"):
            jobs.append(
                (
                    [dict(name=f"L{i}.s1p", text=raw(i, mag=0.04)) for i in (0, 1)],
                    "SMA",
                    role,
                )
            )
        for bounds in [(2399, 2493), (2300, 2600)]:
            jobs.append(
                ([entry(i, raw(i, 101, bounds=bounds)) for i in range(2)], "SMA", None)
            )
        jobs.append(([entry(0, raw(0, mag=0.15)), entry(1, raw(1))], "SMA", None))
        web, plans, demo = run_js(
            [(e if role else e[::-1], plane, role) for e, plane, role in jobs]
        )
        self.assertEqual(plans, {str(k): list(v) for k, v in PLANS.items()})
        self.assertEqual(demo["kind"], "synthetic")
        self.assertFalse(demo["calibration_verified"])
        for k, ((entries, plane, role), w) in enumerate(zip(jobs, web, strict=True)):
            with self.subTest(test=k):
                py = self.check(entries, role, plane)
                self.assertNotIn("reason", w)
                for key in (
                    "kind",
                    "plane",
                    "limit_db",
                    "points",
                    "in_band",
                    "next_step",
                    "load_role",
                    "interpolated_edges_mhz",
                ):
                    self.assertEqual(py[key], w[key])
                if k < 15:
                    self.assertFalse(py["warnings"] or py["interpolated_edges_mhz"])
                self.assertAlmostEqual(py["max_gap_mhz"], w["max_gap_mhz"], 8)
                self.assertEqual(len(py["warnings"]), len(w["warnings"]))
                for name in ["repeat", "sweeps", "comparison"]:
                    a, b = py[name], w[name]
                    if name == "comparison":
                        a, b = [a or {}], [b or {}]
                    for x, y in zip(a, b, strict=True):
                        for field, val in x.items():
                            if isinstance(val, float):
                                self.assertAlmostEqual(val, y[field], 8)
                            elif field == "printed_bounds_db" and val is not None:
                                self.assertEqual(len(val), 2)
                                for edge, other in zip(val, y[field], strict=True):
                                    self.assertAlmostEqual(edge, other, 10)
                            else:
                                self.assertEqual(val, y[field])

    @unittest.skipUnless(shutil.which("node"), "Node.js for HTML error paths")
    def test_browser_rejects_corruption_and_mixed_assignments(self):
        clean = raw(0)
        bad = [
            clean,
            clean.replace("50", "75", 1),
            "2390 0 0",
            clean.replace("! Test", "! SYNTHETIC DEMO"),
            raw(2, v2=True).replace("201", "301", 1),
            raw(2, 101),
            raw(2, bounds=(2403, 2490)),
            raw(2, fmt="MA", mag=1.08),
            raw(2).replace("2390 ", "NaN ", 1),
            raw(2).replace("2390.5 ", "2390 ", 1),
            raw(2).replace("2390 ", "2390 1 2 ", 1),
        ]
        a = entry(0, clean)
        jobs = [([a, entry(1, item)], "SMA", None) for item in bad]
        jobs.extend(
            [
                ([a, entry(2, raw(3))], "SMA", None),
                ([a, a], "SMA", None),
                ([a, entry(1, raw(1))], "", None),
                ([a], "SMA", "independent"),
            ]
        )
        results, _, _ = run_js(jobs)
        for r in results:
            self.assertIn("reason", r)

    @unittest.skipUnless(shutil.which("node"), "Node.js for browser handoff checks")
    def test_original_sha256_and_plane_survive_handoff_to_ledger(self):
        page = (ROOT / "assets/bench.html").read_text("utf8")
        carry = re.search(r'<script id="carry">(.*?)</script>', page, flags=re.S)[1]
        entries = [entry(i, raw(i)) for i in range(6)]
        program = (
            CORE
            + carry
            + r"""
const entries=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
const summary=Sweep.inspect(entries.reverse(),"SMA").summary
const link=Sweep.handoff(summary)
if (Sweep.handoff({...summary,kind:"synthetic"}) || Sweep.handoff({...summary,next_step:"review"})) throw Error('blocked export')
for(const invalid of [link.replace('A1','R1'),link.slice(0,-2),link.replace('SMA','S21'),link.replace('B2','B<')]){
 let stopped=false
 try {carriedSweeps(invalid)} catch {stopped=true}
 if(!stopped) throw Error('invalid data')
}
process.stdout.write(JSON.stringify(carriedSweeps(link)))
"""
        )
        info = json.loads(
            subprocess.run(
                ["node", "-e", program],
                capture_output=True,
                text=True,
                input=json.dumps(entries),
                check=True,
            ).stdout
        )
        session = dict(preflight=info, plane="SMA", kind="measurement")
        files = []
        for k, row in enumerate(entries):
            file = self.root / (str(k) + ".json")
            save(
                file,
                dict(
                    original_file=row["name"],
                    assembly_id=bench_check.LABELS[k],
                    sha256=row["sha256"],
                ),
            )
            files.append(file)
        bench_ledger.validate_preflight(session, files)
        for bad in [
            session | dict(plane="J1"),
            session | dict(kind="synthetic"),
            session | dict(preflight={}),
        ]:
            with self.assertRaises(ValueError):
                bench_ledger.validate_preflight(bad, files)
        with self.assertRaises(ValueError):
            bench_ledger.validate_preflight(session, files[::-1])
        save(files[0], read(files[0]) | dict(sha256="a" * 64))
        with self.assertRaisesRegex(ValueError, "preflight"):
            bench_ledger.validate_preflight(session, files)
