"""Cross-check a DN007 port sweep from time-domain voltage/current samples."""

import argparse
import hashlib
from pathlib import Path

from antenna import read, save
from screening import converged
from outcome import outcome


def audit(folder):
    import numpy as np

    data = read(folder / "input.json")
    log_path = folder / "run.log"
    if not log_path.exists():
        log_path = folder / "termination.txt"
    log = log_path.read_text(encoding="utf8", errors="replace")
    if not converged(log) or "Unused primitive" in log:
        raise ValueError("Missing energy decay or unused geometry")
    if (
        data["model"] != "DN007-ear"
        or data["boundary"] != "PML_8"
        or data["port_ohm"] != 50
        or data["band_mhz"] != [2402, 2480]
    ):
        raise ValueError("Expected a 50 ohm DN007-ear PML check")
    with (folder / "antenna.s1p").open(encoding="utf8") as sweep:
        if sweep.readline().upper().split() != ["#", "MHZ", "S", "RI", "R", "50"]:
            raise ValueError("Expected exported MHz S RI R 50 data")
    with (folder / "sweep.csv").open(encoding="utf8") as csv:
        if csv.readline().strip() != "MHz,S11_dB,R_ohm,X_ohm":
            raise ValueError("Invalid exported CSV columns")
    rows = np.loadtxt(folder / "sweep.csv", skiprows=1, delimiter=",", ndmin=2)
    ts = np.loadtxt(folder / "antenna.s1p", comments="#", ndmin=2)
    if (
        rows.shape != (481, 4)
        or ts.shape != (481, 3)
        or not np.isfinite(rows).all()
        or not np.isfinite(ts).all()
    ):
        raise ValueError("Review the complete sweep")
    freq = rows[:, 0]
    expected = np.unique(
        np.round(
            np.r_[
                np.linspace(2441 * 0.58, 2441 * 1.42, 401),
                np.linspace(2402, 2480, 81),
                2441,
            ],
            8,
        )
    )
    if not np.allclose(ts[:, 0], expected, atol=1e-7, rtol=0) or not np.allclose(
        freq, expected, atol=1e-7, rtol=0
    ):
        raise ValueError("Frequency grid mismatch")

    def fourier(letter):
        t, signal = np.loadtxt(
            folder / "solver" / ("port_" + letter + "t_1"), comments="%"
        ).T
        if (
            len(t) < 3
            or not np.isfinite(signal).all()
            or not np.isfinite(t).all()
            or not np.all(np.diff(t) > 0)
            or not np.allclose(np.diff(t), t[1] - t[0], rtol=1e-6, atol=0)
        ):
            raise ValueError("Port samples must be uniform in time")
        return np.exp(-2j * np.pi * freq[:, None] * 1e6 * t) @ signal * (t[1] - t[0])

    with np.errstate(all="raise"):
        z = fourier("u") / fourier("i")
        g = (z - 50) / (z + 50)
        db = 20 * np.log10(np.maximum(abs(g), 1e-12))
    differences = dict(
        ohm=float(max(abs(z - rows[:, 2] - 1j * rows[:, 3]))),
        gamma=float(max(abs(g - ts[:, 1] - 1j * ts[:, 2]))),
        db=float(max(abs(db - rows[:, 1]))),
    )
    if not all(np.isfinite(x) and x < 1e-6 for x in differences.values()):
        raise ValueError("Voltage/current and exported traces disagree")
    mask = (freq >= 2402 - 1e-7) & (freq <= 2480 + 1e-7)
    score = float(max(db[mask]))
    minimum = float(freq[np.argmin(db)])
    reported = read(folder / "result.json")
    if not (
        abs(reported["min_mhz"] - minimum) < 1e-7
        and abs(reported["min_db"] - float(min(db))) < 1e-6
        and abs(reported["score"] - score) < 1e-6
    ):
        raise ValueError("Summary does not match the raw port data")
    return dict(
        kind="independent_port_review",
        model=data["model"],
        check=data.get("check", "baseline"),
        samples=len(freq),
        band_points=int(sum(mask)),
        min_mhz=minimum,
        worst_db=score,
        max_difference=differences,
        files={
            n: hashlib.sha256((folder / n).read_bytes()).hexdigest()
            for n in (
                "solver/port_ut_1",
                "solver/port_it_1",
                "sweep.csv",
                "antenna.s1p",
                "input.json",
                "result.json",
                log_path.name,
            )
        },
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("out", type=Path)
    a = ap.parse_args()
    with outcome(a.out):
        result = audit(a.input)
        a.out.mkdir(parents=True)
        save(a.out / "port-review.json", result)
        print(result["min_mhz"], result["worst_db"])
