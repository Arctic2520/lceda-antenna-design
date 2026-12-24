"""Inspect one-port VNA exports for calibration issues before matching."""

import argparse
import hashlib
from pathlib import Path
from antenna import save
from tune import touchstone, window
from matching import db
from outcome import outcome


def inspect(path, lo=2402, hi=2480):
    ref, samples = touchstone(path, diagnostic=True)
    text = path.read_text(encoding="utf-8-sig")
    header = next(
        line.strip() for line in text.splitlines() if line.strip().startswith("#")
    )
    invalid = [f for f, g in samples if abs(g) >= 1]
    count = sum(lo <= f <= hi for f, _ in samples)
    reasons = []
    if invalid:
        reasons.append("review_calibration_or_passivity")
    if samples[0][0] > lo or samples[-1][0] < hi:
        reasons.append("missing_band_edges")
    if count < 3:
        reasons.append("insufficient_band_samples")
    worst = None
    if not reasons:
        _, band = window(path, lo, hi)
        worst = max(db(z, 50) for _, z in band)
    return dict(
        worst_db_50ohm=worst,
        file=path.name,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        option=header.split("!")[0].strip(),
        reference_ohm=ref,
        samples=len(samples),
        range_mhz=[samples[0][0], samples[-1][0]],
        band_mhz=[lo, hi],
        in_band=count,
        nonpassive_count=len(invalid),
        first_invalid_mhz=invalid[0] if invalid else None,
        eligible_for_review=not reasons,
        issues=reasons,
    )


def scan(paths, out):
    results = []
    for path in paths:
        checksum = None
        try:
            checksum = hashlib.sha256(path.read_bytes()).hexdigest()
            result = inspect(path)
            if result["sha256"] != checksum:
                raise ValueError("Input changed during sweep check")
            results.append(result)
        except (ValueError, ArithmeticError, OSError) as exc:
            results.append(
                dict(
                    file=path.name,
                    sha256=checksum,
                    eligible_for_review=False,
                    issues=[str(exc)],
                )
            )
    out.mkdir(parents=True)
    save(out / "sweeps.json", results)
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("paths", type=Path, nargs="+")
    args = ap.parse_args()
    with outcome(args.out):
        for row in scan(args.paths, args.out):
            print(row["file"], row["issues"] or "Review calibration plane and assembly")
