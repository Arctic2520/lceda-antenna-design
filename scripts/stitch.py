"""Join consecutive one-port sweeps on one calibrated plane. No interpolation."""

import argparse
from pathlib import Path
import hashlib
import math
from antenna import save
from tune import touchstone
from outcome import outcome
from bench_session import has_simulation_label


def join(paths, out, plane, tolerance=0.03):
    if not plane.strip() or not 0 <= tolerance <= 0.2 or not 2 <= len(paths) <= 16:
        raise ValueError("Supply 2–16 ordered sweeps, plane and a valid seam tolerance")
    data = []
    reference = None
    seams = []
    inputs = []
    for file in paths:
        z, part = touchstone(file)
        if len(part) < 3:
            raise ValueError("Need at least three points per segment")
        if reference is None:
            reference = z
        if reference != z:
            raise ValueError("Different S1P reference impedances")
        inputs.append(
            dict(
                name=file.name,
                sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
                count=len(part),
                first_mhz=part[0][0],
                last_mhz=part[-1][0],
            )
        )
        if data:
            if not math.isclose(part[0][0], data[-1][0], rel_tol=0, abs_tol=1e-7):
                raise ValueError("Adjacent sweeps must share exactly one endpoint")
            delta = abs(part[0][1] - data[-1][1])
            if delta > tolerance:
                raise ValueError(
                    f"Complex reflection difference at seam {delta:.5g} exceeds limit"
                )
            seams.append(dict(mhz=part[0][0], delta_gamma=delta, retained="left"))
            part = part[1:]
        data.extend(part)
    synthetic = any(has_simulation_label(file) for file in paths)
    out.mkdir(parents=True)
    with (out / "combined.s1p").open("w", encoding="ascii") as f:
        print(
            ("! SYNTHETIC " if synthetic else "! ")
            + "Consecutive one-port sweeps. See segments.json for provenance.",
            file=f,
        )
        print("# MHz S RI R", reference, file=f)
        for freq, g in data:
            print(freq, g.real, g.imag, file=f)
    report = dict(
        plane=plane,
        simulation_label=synthetic,
        reference_ohm=reference,
        tolerance=tolerance,
        segments=inputs,
        seams=seams,
        points=len(data),
        first_mhz=data[0][0],
        last_mhz=data[-1][0],
    )
    save(out / "segments.json", report)
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("output", type=Path)
    ap.add_argument("inputs", type=Path, nargs="+")
    ap.add_argument("--plane", required=True)
    ap.add_argument("--tolerance", type=float, default=0.03)
    args = ap.parse_args()
    with outcome(args.output):
        try:
            print(
                join(args.inputs, args.output, args.plane, args.tolerance)["points"],
                "points",
            )
        except (ValueError, OSError) as e:
            ap.error(str(e))
