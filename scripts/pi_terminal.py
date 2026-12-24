"""Change only the P1 contact width on one common finite-difference grid."""

import argparse
import csv
from pathlib import Path

import numpy as np
from antenna import read, save
from outcome import outcome
from pi_extract import digest, run_job
from pi_network import FREQ, LIMIT_DB, PASSIVITY_LIMIT, db, fullwave_reflection
from pi_replay import probe_checks, valid_digest
from pi_review_em import copper_signature, evidence, read_version, verify_job

WIDTHS = {"line": 0.0, "w06": 0.6, "w08": 0.8}


def solve(root, mesh=24):
    if mesh not in (24, 30):
        raise ValueError("Use the base (24) or locally refined (30) grid")
    root.mkdir(parents=True)
    records = {}
    for case, width in WIDTHS.items():
        dest = root / case
        dest.mkdir()
        records[case] = run_job(
            dest, "input", mesh, width, "face", fine=mesh == 30, p1_only=True
        )
    save(root / "batch.json", dict(runs=records))


def check(root, out):
    import math

    roots = read(root / "batch.json")["runs"]
    if set(roots) != set(WIDTHS):
        raise ValueError("Missing or extra width")
    size = read(root / "line" / "input" / "input.json")["mesh"]
    if size not in (24, 30):
        raise ValueError("Unexpected mesh for contact study")
    signatures = set()
    rows = []
    scores = {}
    for case, width in WIDTHS.items():
        d = root / case / "input"
        evidence(d, roots[case])
        # The S1 copper bridge remains 0.80 mm in every case.
        sig = tuple(copper_signature(d, "input", 0.8))
        signatures.add((digest(d / "mesh.json"), read_version(d / "run.log"), sig))
        y = read(d / "mesh.json")[1]
        if any(
            not any(math.isclose(a, b, rel_tol=0, abs_tol=1e-7) for b in y)
            for a in [13.9, 14.0, 14.3, 14.6, 14.7]
        ):
            raise ValueError("Missing contact boundary")
        u, i, checks = verify_job(
            d, "input", size, width, "face", fine=size == 30, p1_only=True
        )
        g = fullwave_reflection(u, i)
        curve = db(g)
        peak = float(max(curve))
        scores[case] = dict(
            width_mm=width,
            worst_db=peak,
            worst_mhz=float(FREQ[curve.argmax()] / 1e6),
            band_pass=peak <= LIMIT_DB,
            checks=checks,
        )
        rows.extend(zip([case] * len(FREQ), FREQ / 1e6, curve, g.real, g.imag))
    if len(signatures) != 1:
        raise ValueError("Only P1 width may change")
    mesh, version, _ = signatures.pop()
    out.mkdir(parents=True)
    with (out / "widths.csv").open("x", encoding="ascii", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["case", "MHz", "fullwave_dB", "re", "im"])
        writer.writerows(rows)
    report = dict(
        kind="simulation",
        measured=False,
        openems=version,
        mesh=size,
        local_refine=size == 30,
        grid=[len(line) for line in read(root / "line" / "input" / "mesh.json")],
        mesh_sha256=mesh,
        assembly={"P1": 0.8, "S1": "link"},
        link_width_mm=0.8,
        cases=scores,
        all_same_verdict=len({v["band_pass"] for v in scores.values()}) == 1,
        sheet_delta_db=scores["w08"]["worst_db"] - scores["w06"]["worst_db"],
        batch_sha256=digest(root / "batch.json"),
        csv_sha256=digest(out / "widths.csv"),
    )
    save(out / "widths.json", report)
    return report


def replay_widths(root):
    info = read(root / "widths.json")
    table = root / "widths.csv"
    if (
        info["kind"] != "simulation"
        or info["measured"] is not False
        or info["assembly"] != {"P1": 0.8, "S1": "link"}
        or info["link_width_mm"] != 0.8
        or info["mesh"] not in (24, 30)
        or info["local_refine"] is not (info["mesh"] == 30)
        or len(info["grid"]) != 3
        or any(type(n) is not int or n < 2 for n in info["grid"])
        or info["csv_sha256"] != digest(table)
        or not all(valid_digest(info[k]) for k in ("mesh_sha256", "batch_sha256"))
        or set(info["cases"]) != set(WIDTHS)
    ):
        raise ValueError("Wrong P1 sensitivity run")
    with table.open(encoding="ascii", newline="") as f:
        rows = list(csv.reader(f))
    n = len(FREQ)
    if len(rows) != n * len(WIDTHS) + 1 or rows[0] != [
        "case",
        "MHz",
        "fullwave_dB",
        "re",
        "im",
    ]:
        raise ValueError("Invalid width controls")
    values = []
    for idx, (key, width) in enumerate(WIDTHS.items()):
        block = rows[1 + idx * n : 1 + (idx + 1) * n]
        if any(len(row) != 5 or row[0] != key for row in block):
            raise ValueError("Wrong width order")
        mhz, level, re, im = np.array([v[1:] for v in block], float).T
        check = info["cases"][key]
        probe_checks(check["checks"])
        peak = float(level.max())
        if (
            check["width_mm"] != width
            or not np.isfinite([mhz, re, im, level]).all()
            or np.any(abs(re + 1j * im) > PASSIVITY_LIMIT)
            or not np.array_equal(mhz, FREQ / 1e6)
            or not np.allclose(level, db(re + 1j * im), atol=1e-8, rtol=0)
            or not np.isclose(peak, check["worst_db"], rtol=0, atol=1e-8)
            or mhz[level.argmax()] != check["worst_mhz"]
            or check["band_pass"] is not (peak <= LIMIT_DB)
        ):
            raise ValueError("Inconsistent width result")
        values.append(peak)
    if info["all_same_verdict"] is not (
        len({x <= LIMIT_DB for x in values}) == 1
    ) or not np.isclose(
        info["sheet_delta_db"], values[2] - values[1], rtol=0, atol=1e-8
    ):
        raise ValueError("Inconsistent width comparison")
    return info


def paired_widths(root):
    """Keep the short constant while comparing only P1 across two distinct meshes."""
    a, b = [replay_widths(root / name) for name in ("widths", "widths-fine")]
    if (
        a["mesh"] != 24
        or b["mesh"] != 30
        or a["openems"] != b["openems"]
        or any(u >= v for u, v in zip(a["grid"], b["grid"]))
        or any(a[k] == b[k] for k in ("batch_sha256", "mesh_sha256", "csv_sha256"))
    ):
        raise ValueError("Expected a paired contact comparison")
    lines = []
    for k, width in WIDTHS.items():
        x, y = a["cases"][k], b["cases"][k]
        lines.append(
            dict(
                width_mm=width,
                base_db=x["worst_db"],
                fine_db=y["worst_db"],
                delta_db=y["worst_db"] - x["worst_db"],
                same_verdict=x["band_pass"] == y["band_pass"],
            )
        )
    return dict(
        contacts=lines,
        width_sensitive=not (a["all_same_verdict"] and b["all_same_verdict"]),
        mesh_sensitive=any(not d["same_verdict"] for d in lines),
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("batch", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--review-only", action="store_true")
    ap.add_argument(
        "--mesh",
        type=int,
        choices=(24, 30),
        help="24 by default. Review reads the raw grid.",
    )
    args = ap.parse_args()
    if args.output.exists() or args.output.resolve().is_relative_to(
        args.batch.resolve()
    ):
        ap.error("Use a new output outside the batch")
    if args.review_only and args.mesh is not None:
        ap.error("The mesh comes from the original solve")
    if not args.review_only:
        with outcome(args.batch):
            solve(args.batch, args.mesh or 24)
    with outcome(args.output):
        check(args.batch, args.output)
        print(replay_widths(args.output)["cases"])
