"""Band checks for uniformly shifted curves. No extrapolation."""

import csv
import math


def loss(db):
    return -10 * math.log10(1 - 10 ** (db / 10)) if db < 0 else None


def margin(path, band, limit):
    with path.open() as f:
        pts = [(float(r["MHz"]), float(r["S11_dB"])) for r in csv.DictReader(f)]
    return sample_margin(pts, band, limit)


def sample_margin(pts, band, limit):
    lo, hi = band
    if not all(math.isfinite(v) for row in pts for v in row) or any(
        a[0] >= b[0] for a, b in zip(pts, pts[1:])
    ):
        raise ValueError("Invalid sweep")
    if not pts or pts[0][0] > lo + 1e-7 or pts[-1][0] < hi - 1e-7:
        raise ValueError("Incomplete sweep")
    left = next(i for i, (f, _) in enumerate(pts) if math.isclose(f, lo, abs_tol=1e-7))
    h = next(i for i, (f, _) in enumerate(pts) if math.isclose(f, hi, abs_tol=1e-7))
    if max(x for _, x in pts[left : h + 1]) > limit:
        return None
    while left and pts[left - 1][1] <= limit:
        left -= 1
    while h + 1 < len(pts) and pts[h + 1][1] <= limit:
        h += 1
    return dict(
        down=round(pts[h][0] - hi, 6),
        up=round(lo - pts[left][0], 6),
        lower_bound=[
            k for k, x in [("down", h == len(pts) - 1), ("up", left == 0)] if x
        ],
    )


def convergence(results):
    if any(r.get("edge_min", True) or not r.get("min_mhz") for r in results):
        return dict(converged=False, reason="Sweep minimum not resolved")

    def spread(k):
        return max(r[k] for r in results) - min(r[k] for r in results)

    shift = 100 * spread("min_mhz") / results[1]["min_mhz"]
    gap = spread("score")
    return dict(shift_percent=shift, spread_db=gap, converged=shift < 0.5 and gap < 1)


def combine(margins):
    if not margins or not all(margins):
        return None
    out = {k: min(m[k] for m in margins) for k in ("down", "up")}
    out["lower_bound"] = [
        k
        for k in ("down", "up")
        if all(k in m["lower_bound"] for m in margins if m[k] == out[k])
    ]
    return out


def describe(r):
    m = r["detune_margin_mhz"]
    shifts = (
        " / ".join(
            ("≥" if k in m["lower_bound"] else "") + f"{m[k]:.2f}"
            for k in ("down", "up")
        )
        if m
        else "gate missed"
    )
    eff = r.get("total_efficiency")
    return (
        f"detune_margin_mhz (down/up) {shifts}, mismatch_loss_db {r['mismatch_loss_db']}, total_efficiency "
        + (
            f"{eff:.2%} at target"
            if eff is not None
            else "n/a (sheet + NF2FF required)"
        )
    )
