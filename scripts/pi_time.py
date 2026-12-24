"""Independent truncation diagnostic for the 22 J1-only full-wave records.

Retain the actual time column of each channel. Form the face average before
Fourier summation, then compare against the separately processed traces.
The shorter windows do not replace the full record for any acceptance test.
"""

import csv
import json
from pathlib import Path

import numpy as np

FREQ = np.linspace(2402e6, 2480e6, 81)
GROUPS = [
    ("sheet-base", "a24", "h24"),
    ("sheet-fine", "a30", "h30"),
    ("sheet-confirm", "control/thirds36", "h36"),
]
EXTRA = (
    "global30",
    "board24",
    "launch24",
    "vertical24",
    "local24",
    "global36",
    "quarters36",
)


def records(directory, kind):
    paths = json.loads((directory / "quadrature.json").read_text(encoding="utf-8"))[
        "J1"
    ][kind]
    t = None
    values = []
    if not np.isclose(sum(p["weight"] for p in paths), 1, atol=1e-10, rtol=0):
        raise ValueError("Bad quadrature weights")
    for item in paths:
        if item["weight"] <= 0 or Path(item["file"]).name != item["file"]:
            raise ValueError("Bad probe")
        times, raw = np.loadtxt(
            directory / "solver" / item["file"], comments="%", unpack=True
        )
        if t is not None and not np.array_equal(t, times):
            raise ValueError("Mismatched timestamps")
        t = times
        if not np.isfinite(raw).all():
            raise ValueError("Non-finite probe")
        values.append(raw * item["weight"])
    if (
        t is None
        or len(t) < 30
        or t[1] <= t[0]
        or not np.allclose(np.diff(t), t[1] - t[0], atol=0, rtol=1e-6)
    ):
        raise ValueError("Short or irregular record")
    return t, np.sum(values, axis=0)


def levels(g):
    return 20 * np.log10(np.maximum(np.abs(g), 1e-12))


def window(directory, source, name):
    (tu, u), (ti, i) = [records(directory, k) for k in ("u", "i")]
    n = len(tu)
    dt = tu[1] - tu[0]
    if (
        len(ti) != n
        or not (tu[0] == 0 and 0 < ti[0] < dt / 2)
        or not np.allclose(ti - tu, ti[0], atol=2e-18, rtol=0)
    ):
        raise ValueError("Voltage/current clocks disagree")

    def phasors(t, samples):
        return (t[1] - t[0]) * np.cumsum(
            np.exp(-2j * np.pi * FREQ[:, None] * t) * samples, axis=1
        )

    v = phasors(tu, u)
    z = 50 * phasors(ti, i)
    remove = max(1, int(np.ceil(0.05 * n)))
    peaks = []
    traces = []
    for count in [n, n - 1, n - remove]:
        a, b = v[:, count - 1], z[:, count - 1]
        g = (a - b) / (a + b)
        if not np.isfinite(g).all():
            raise ValueError("Non-finite reflection")
        peaks.append(float(levels(g).max()))
        traces.append(g)

    with source.open(encoding="ascii", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if r["case"] == name]
    if len(rows) != len(FREQ) or not np.array_equal(
        [float(r["MHz"]) * 1e6 for r in rows], FREQ
    ):
        raise ValueError("Frequency mismatch")
    real, imag = (
        ("fullwave_re", "fullwave_im") if "fullwave_re" in rows[0] else ("real", "imag")
    )
    ref = np.array([complex(float(r[real]), float(r[imag])) for r in rows])
    err = float(np.max(abs(traces[0] - ref)))
    if not err < 1e-9:
        raise ValueError("Full record does not reproduce the reference")
    return dict(
        samples=n,
        removed_5pct=remove,
        last_ns=round(float(tu[-1]) * 1e9, 6),
        full_db=peaks[0],
        drop_1_db=peaks[1],
        drop_5pct_db=peaks[2],
        max_delta_abs_1_db=abs(peaks[1] - peaks[0]),
        max_delta_abs_5pct_db=abs(peaks[2] - peaks[0]),
        peak_pointwise_change_5pct_db=float(
            np.max(abs(levels(traces[2]) - levels(traces[0])))
        ),
        verdict_change=len({p <= -10 for p in peaks}) > 1,
        full_gamma_error=err,
    )


def check_windows(raw, study, out):
    rows = []
    for tag, batch, holdout in GROUPS:
        for case in ["direct", "series", "input", "output", "holdout"]:
            directory = raw / (holdout if case == "holdout" else batch) / case
            rows.append(
                dict(
                    group=tag,
                    case=case,
                    **window(directory, study / tag / "comparison.csv", case),
                )
            )
    for case in EXTRA:
        rows.append(
            dict(
                group=case,
                case="series",
                **window(
                    raw / "control" / case / "series",
                    study / "refine/refinement.csv",
                    case,
                ),
            )
        )
    if len(rows) != 22:
        raise ValueError("Unexpected control count")
    with out.open("x", encoding="ascii", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return dict(
        records=len(rows),
        verdict_changes=sum(r["verdict_change"] for r in rows),
        max_change_1_db=max(r["max_delta_abs_1_db"] for r in rows),
        max_change_5pct_db=max(r["max_delta_abs_5pct_db"] for r in rows),
        max_full_gamma_error=max(r["full_gamma_error"] for r in rows),
    )
