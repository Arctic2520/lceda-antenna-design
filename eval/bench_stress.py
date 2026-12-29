"""Challenge the RevB decision policy with marked perturbations of archived FDTD curves.

No measurements, instrument accuracy estimates, model calls, placement or solves.
The exhaustive mode moves each defect through every in-band point and uses every
supported handheld sweep grid. Inputs live in memory. Report only aggregate checks.
"""

import argparse
import cmath
from collections import Counter
import csv
from dataclasses import dataclass
from hashlib import sha256
import math
from pathlib import Path
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import save  # noqa:E402
from bench_input import _assemble  # noqa:E402
from bench_decision import SLOTS, VERSION  # noqa:E402
from bench_session import digest  # noqa:E402
from pi_confirm import FREQ, summary  # noqa:E402

EXAMPLES = ROOT / "examples/v2.0"
GRIDS = {
    81: (2402, 2480),
    101: (2402, 2480),
    201: (2390, 2490),
    301: (2350, 2500),
    401: (2300, 2600),
    601: (2300, 2600),
}
FORMATS = ("RI", "MA", "DB")
UNITS = {"Hz": (1e6, 3), "kHz": (1e3, 6), "MHz": (1, 9), "GHz": (1e-3, 12)}
FAULTS = {
    "split": ("B2", "split"),
    "phase": ("A2", "phase_repeat"),
    "recovery": ("R1", "recovery_phase"),
    "load": ("L2", "load_mismatch"),
}
SOURCES = (
    [
        "scripts/" + p + ".py"
        for p in (
            "bench_check",
            "bench_decision",
            "bench_input",
            "bench_parts",
            "bench_precision",
            "bench_session",
            "pi_confirm",
            "pi_convergence",
            "pi_network",
            "pi_extract",
            "tune",
        )
    ]
    + ["eval/bench_stress.py"]
    + [
        "examples/v2.0/parts/" + name + ".json"
        for name in ("catalog", "nominal", "sensitivity")
    ]
)


@dataclass(frozen=True)
class Fixture:
    """A byte-exact input to the regular loader. No temporary S1P files on disk."""

    stem: str
    raw: bytes
    suffix: str = ".s1p"
    data_offset: int = 2

    @property
    def name(self):
        return self.stem + self.suffix

    def read_bytes(self):
        return self.raw


def sources(browser=False):
    files = [ROOT / p for p in SOURCES]
    if browser:
        files.extend(
            ROOT / p
            for p in (
                "eval/bench_browser.py",
                "scripts/bench_report.py",
                "assets/sweep.html",
            )
        )
    for folder in ("convergence", "confirmation"):
        files.extend(
            sorted(
                p
                for p in (EXAMPLES / folder).rglob("*")
                if p.suffix in (".json", ".csv", ".s4p")
            )
        )
    return {p.relative_to(ROOT).as_posix(): digest(p) for p in files}


def references():
    curves = {}
    info = summary(EXAMPLES / "convergence", EXAMPLES / "confirmation", traces=curves)
    if (
        info["status"] != "ideal_load_confirmed"
        or info["failed_checks"]
        or info["measured"]
    ):
        raise ValueError("Replay the nine independent ideal loads first")
    for grid, sets in curves.items():
        with (EXAMPLES / "convergence" / grid / "comparison.csv").open(
            encoding="ascii", newline=""
        ) as stream:
            rows = [r for r in csv.DictReader(stream) if r["case"] == "direct"]
        if [float(r["MHz"]) for r in rows] != list(FREQ / 1e6):
            raise ValueError("Original frequency grid changed")
        direct = np.array(
            [complex(float(r["fullwave_re"]), float(r["fullwave_im"])) for r in rows]
        )
        for key, (loaded, _) in sets.items():
            yield grid, info["assemblies"][key]["S1"], direct, loaded


def conditions(pf):
    return dict(
        kind="synthetic",
        board_id="演算样板",
        instrument="数值演算",
        calibration_id="test-cal",
        plane="J1",
        fixture="固定",
        posture="固定",
        ufl_mating_count=1,
        manual_revb=True,
        setup_unchanged=True,
        load_role="independent",
        load_plane="J1",
        load_id="合成负载",
        load_calibration_id="test-cal",
        replacement=dict(
            site="S1",
            value=f"{pf} pF",
            part_number="IDEAL-TEST",
            tolerance="±0.1 pF",
            lot="演算",
        ),
    )


def scaled(z, db, angle):
    return z * cmath.rect(10 ** (db / 20), math.radians(angle))


def sample(direct, trial, points):
    lo, hi = GRIDS[points]
    # The 81-point curves cover the target band. Constant padding outside
    # 2402–2480 is solely for exercising the export format, never evaluated.
    axis = np.linspace(lo, hi, points).round(9)
    a, b = (np.interp(axis, FREQ / 1e6, t) for t in (direct, trial))
    rows = {}
    for index, (slot, x) in enumerate(zip(SLOTS, (a, a, b, b, a, a), strict=True)):
        rows[slot] = scaled(
            x, (-0.012, 0.012, -0.016, 0.016, 0.028, 0.052)[index], (index - 2) * 0.22
        )
    rows["L1"] = 0.032 * np.exp(1j * (axis - 2400) / 200)
    rows["L2"] = scaled(rows["L1"], 0.12, -1.2)
    return axis, rows


def encode(slot, axis, row, fmt, *, digits=None, unit="MHz", touchstone2=False):
    """Vary the printed complex values without degrading the frequency grid."""
    scale, places = UNITS[unit]
    values = [f"! SYNTHETIC {slot}"]
    if touchstone2:
        values.append("[Version] 2.0")
    values.append(f"# {unit} S {fmt} R 50")
    if touchstone2:
        values.extend(
            [
                "[Number of Ports] 1",
                f"[Number of Frequencies] {len(axis)}",
                "[Network Data]",
            ]
        )
    offset = len(values)
    code = ".15g" if digits is None else f".{digits - 1}E"
    for f, g in zip(axis, row, strict=True):
        if fmt == "RI":
            a, b = g.real, g.imag
        else:
            a = abs(g) if fmt == "MA" else 20 * math.log10(abs(g))
            b = math.degrees(cmath.phase(g))
        values.append(f"{f * scale:.{places}f} {a:{code}} {b:{code}}")
    if touchstone2:
        values.append("[End]")
    return Fixture(slot, ("\n".join(values) + "\n").encode("ascii"), data_offset=offset)


def defective(rows, key, index):
    slot, _ = FAULTS[key]
    output = {slot: rows[slot].copy()}
    if key == "split":
        output[slot][index] = cmath.rect(
            10 ** (-9.8 / 20), cmath.phase(rows[slot][index])
        )
    elif key == "phase":
        output[slot][index] *= 1j
    elif key == "recovery":
        # Both repeats move together; within-pair agreement alone cannot see it.
        output["R2"] = rows["R2"].copy()
        for s in output:
            output[s][index] *= 1j
    elif key == "load":
        output[slot][index] = cmath.rect(
            10 ** (-19 / 20), cmath.phase(rows[slot][index])
        )
    return output


def check_result(inputs, context, defect=None):
    sample_input = _assemble(inputs, context, synthetic=True)
    dec = sample_input.decision
    if (
        dec["source"] != "synthetic"
        or dec["candidate"]
        or dec["assignment"]
        or dec["model_compared"]
        or dec["calibration_verified"]
    ):
        raise ValueError("Simulation crossed the measurement boundary")
    if defect is None:
        passed = (
            dec["action"] == "confirm_trial"
            and dec["comparison"] == "improved"
            and dec["baseline_pass"] is False
            and dec["trial_pass"] is True
        )
    else:
        reason = FAULTS[defect][1]
        passed = (
            dec["action"] == "retest"
            and dec["comparison"] == "withheld"
            and any(row["code"] == reason for row in dec["issues"])
        )
    return passed, sample_input


def run(
    out,
    mode="smoke",
    *,
    progress=False,
    browser=False,
    digits=None,
    unit="MHz",
    touchstone2=False,
):
    if mode not in ("smoke", "native", "portable"):
        raise ValueError("Choose smoke, native or portable")
    if (
        unit not in UNITS
        or digits is not None
        and (type(digits) is not int or not 3 <= digits <= 15)
    ):
        raise ValueError("Choose Hz, kHz, MHz or GHz and 3 to 15 significant digits")
    export = dict(unit=unit, digits=digits, touchstone2=touchstone2)
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    start = sources(browser)
    compared = 0
    engine = None
    if browser:
        from bench_browser import BrowserBatch
    counters = Counter()
    baseline = []
    failures = []
    coverage = Counter()
    index_sha = sha256()
    data_sha = sha256()

    def fixture(slot, axis, z, fmt):
        f = encode(slot, axis, z, fmt, **export)
        data_sha.update(sha256(f.raw).digest())
        return f

    sizes = tuple(GRIDS) if mode == "portable" else (81,)
    formats = FORMATS if mode != "smoke" else ("RI",)
    for grid, pf, direct, trial in references():
        context = conditions(pf)
        for points in sizes:
            axis, rows = sample(direct, trial, points)
            indices = np.where((axis >= 2402) & (axis <= 2480))[0]
            if mode == "smoke":
                indices = indices[[0, len(indices) // 2, -1]]
            for fmt in formats:
                clean = {s: fixture(s, axis, t, fmt) for s, t in rows.items()}
                ok, control = check_result(clean, context)
                baseline_decision = control.decision
                if not ok:
                    raise ValueError(f"Invalid baseline for {grid} {pf} {points} {fmt}")
                if browser:
                    batch = BrowserBatch(clean, context)
                    batch.add("control", control)
                change = baseline_decision["observed_change"]
                baseline.append(
                    dict(
                        grid=grid,
                        ideal_pf=pf,
                        points=points,
                        format=fmt,
                        improvement_db=change["improvement_db"],
                        threshold_db=change["threshold_db"],
                        action=baseline_decision["action"],
                    )
                )
                for index in indices:
                    for name in FAULTS:
                        extra = {
                            k: fixture(k, axis, v, fmt)
                            for k, v in defective(rows, name, index).items()
                        }
                        ok, item = check_result(clean | extra, context, name)
                        d = item.decision
                        if browser:
                            batch.add(f"{name}/{axis[index]}", item, extra, index)
                        if name == "phase" and d["groups"][0]["peak_mhz"] != float(
                            axis[index]
                        ):
                            ok = False
                        counters[name] += 1
                        coverage[f"{points}/{fmt}"] += 1
                        record = f"{grid}/{pf}/{points}/{fmt}/{axis[index]}/{name}/{d['action']}/{ok}\n"
                        index_sha.update(record.encode("ascii"))
                        if not ok:
                            failures.append(record.strip())
                            if len(failures) >= 20:
                                raise RuntimeError(f"Repeated mismatches: {failures}")
                if browser:
                    try:
                        check = batch.compare()
                    except ValueError as exc:
                        raise ValueError(f"{grid}/{pf}/{points}/{fmt} {exc}") from exc
                    if engine and engine != check["node"]:
                        raise ValueError("Node.js version changed during replay")
                    engine = check["node"]
                    compared += check["cases"]
                if progress:
                    print(
                        grid,
                        pf,
                        points,
                        fmt,
                        sum(counters.values()),
                        "mismatches",
                        len(failures),
                        flush=True,
                    )
    if start != sources(browser):
        raise ValueError("Inputs changed during replay")
    if browser and compared != len(baseline) + sum(counters.values()):
        raise ValueError("Partial viewer coverage")
    result = dict(
        schema="revb-stress/1",
        source="perturbed_ideal_fullwave",
        synthetic=True,
        measured=False,
        assignment={},
        model_requests=0,
        solver_runs=0,
        policy=VERSION,
        mode=mode,
        export=export,
        sweep_bytes_sha256=data_sha.hexdigest(),
        inputs=start,
        baseline=baseline,
        defects=dict(counters),
        coverage=dict(coverage),
        injected=sum(counters.values()),
        browser_compared=compared,
        node=engine,
        failed=failures,
        trace_sha256=index_sha.hexdigest(),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)
        save(stage / "challenge.json", result)
        with (stage / "baseline.csv").open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(
                f, fieldnames=baseline[0].keys(), lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(baseline)
        if out.exists() or out.is_symlink():
            raise FileExistsError(out)
        stage.rename(out)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path)
    ap.add_argument("--mode", choices=("smoke", "native", "portable"), default="smoke")
    ap.add_argument("--progress", action="store_true")
    ap.add_argument(
        "--digits",
        type=int,
        choices=range(3, 16),
        metavar="N",
        help="Write both complex columns with N significant digits (3–15) in scientific notation",
    )
    ap.add_argument("--unit", choices=tuple(UNITS), default="MHz")
    ap.add_argument(
        "--touchstone2",
        action="store_true",
        help="Use single-port Touchstone 2.0 headers",
    )
    ap.add_argument(
        "--browser",
        action="store_true",
        help="Reparse the same files in Node.js using the reporting page",
    )
    a = ap.parse_args()
    result = run(
        a.output,
        a.mode,
        progress=a.progress,
        browser=a.browser,
        digits=a.digits,
        unit=a.unit,
        touchstone2=a.touchstone2,
    )
    print(
        len(result["baseline"]),
        "synthetic baselines,",
        result["injected"],
        "single-frequency challenges,",
        len(result["failed"]),
        "mismatches",
    )
    if a.browser:
        print(
            result["browser_compared"],
            "cross-checked with the offline viewer",
            result["node"],
        )
    if result["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
