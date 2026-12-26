"""Isolate global and near-terminal mesh effects with independent S1 full-wave runs."""

import argparse
import csv
from pathlib import Path

import numpy as np

from antenna import read, save
from outcome import outcome
from pi_extract import digest, run_job, LOCAL_DIVISIONS, VERTICAL
from pi_network import (
    FREQ,
    LIMIT_DB,
    PASSIVITY_LIMIT,
    db,
    fullwave_reflection,
    require_shape,
)
from pi_replay import check_numeric, load_traces, probe_checks, valid_digest
from pi_review_em import copper_signature, evidence, read_version, verify_job

# The main study supplies base and fine. Do not select a control by its S11 value.
CASES = {
    "base": (24, False, None),
    "global30": (30, False, None),
    "board24": (24, True, "board"),
    "launch24": (24, True, "launch"),
    "vertical24": (24, True, "vertical"),
    "local24": (24, True, None),
    "fine": (30, True, None),
    "global36": (36, True, None),
    "thirds36": (36, True, "thirds"),
    "quarters36": (36, True, "quarters"),
}
EXTRA = [key for key in CASES if key not in ("base", "fine")]
PAIRS = {
    "global_coarse": ("base", "global30"),
    "board_only": ("base", "board24"),
    "launch_only": ("base", "launch24"),
    "board_at_fine_launch": ("launch24", "vertical24"),
    "launch_at_fine_board": ("board24", "vertical24"),
    "vertical": ("base", "vertical24"),
    "lateral_after_vertical": ("vertical24", "local24"),
    "local_at_24": ("base", "local24"),
    "local_at_30": ("global30", "fine"),
    "global_refined": ("local24", "fine"),
    "global_finer": ("fine", "global36"),
    "thirds": ("global36", "thirds36"),
    "quarters": ("thirds36", "quarters36"),
    "initial_change": ("base", "fine"),
    "next_change": ("fine", "thirds36"),
}
HEADER = ["case", "MHz", "fullwave_dB", "real", "imag"]


def solve(root, name):
    mesh, fine, control = CASES[name]
    directory = root / name
    directory.mkdir(parents=True)
    sha = run_job(directory, "series", mesh, 0.8, "face", fine, control=control)
    save(directory / "batch.json", dict(runs={"series": sha}))


def intervals(lines, lo, hi):
    x = np.asarray(lines, float)
    if (
        x.ndim != 1
        or not np.isfinite(x).all()
        or np.any(np.diff(x) <= 0)
        or any(not np.isclose(x, t, atol=1e-7, rtol=0).any() for t in [lo, hi])
    ):
        raise ValueError("Grid does not preserve both endpoints")
    return int(((x > lo - 1e-7) & (x < hi + 1e-7)).sum()) - 1


def subdivisions(name):
    _, fine, control = CASES[name]
    n = LOCAL_DIVISIONS.get(control, 2 if fine else 1)
    lateral = 1 if control in VERTICAL else n
    board = 4 if control == "launch" else n * 4
    launch = 1 if control == "board" else n
    return lateral, board, launch


def grid_check(grid, name):
    mesh = CASES[name][0]
    lateral, board, launch = subdivisions(name)
    if (
        len(grid) != 3
        or intervals(grid[1], 11.5, 12.3) != lateral
        or intervals(grid[2], -1.8, -1) != launch
        or intervals(grid[2], -1, 0) != board
    ):
        raise ValueError("Wrong refinement planes at " + name)
    return dict(
        mesh=mesh,
        grid=list(map(len, grid)),
        s1_cells=lateral,
        board_cells=board,
        launch_cells=launch,
    )


def terminal_grid(grid, control):
    """Count the actual cells across the fixed 0.8 mm terminal gaps and J1."""
    n = LOCAL_DIVISIONS[control]
    if len(grid) != 3:
        raise ValueError("Expected three coordinate axes")
    spans = [
        (0, 8, 8.45, n),
        (0, 8.45, 8.8, n),
        (1, 11.5, 12.3, n),
        (2, -1.8, -1, n),
        *((2, z, z + 0.25, n) for z in (-1, -0.75, -0.5, -0.25)),
    ]
    for index, a, b, count in spans:
        lines = np.asarray(grid[index], float)
        if intervals(lines, a, b) != count or not np.allclose(
            lines[(lines >= a - 1e-7) & (lines <= b + 1e-7)],
            np.linspace(a, b, count + 1),
            atol=1e-7,
            rtol=0,
        ):
            raise ValueError("Incorrect terminal mesh for " + control)
    return dict(
        mesh=36,
        grid=list(map(len, grid)),
        s1_cells=n,
        p1_cells=2 * n,
        p2_cells=2 * n,
        board_cells=4 * n,
        launch_cells=n,
    )


def check_vertical_grids(grids):
    """Hold the entire opposite half-space fixed, including smoothing and PML."""
    a, b, c, d = [grids[key] for key in ("base", "board24", "launch24", "vertical24")]
    if any(grid[:2] != a[:2] for grid in (b, c, d)):
        raise ValueError("Unexpected change to the horizontal mesh")

    def above(g):
        return [x for x in g[2] if x >= -1]

    def below(g):
        return [x for x in g[2] if x <= -1]

    if (
        above(a) != above(c)
        or above(b) != above(d)
        or below(a) != below(b)
        or below(c) != below(d)
    ):
        raise ValueError(
            "Expected the same mesh on the fixed side of the bottom copper"
        )


def analyze(traces):
    if set(traces) != set(CASES):
        raise ValueError("Missing S1 control")
    scores = {}
    for key, g in traces.items():
        require_shape(g, FREQ.shape)
        if abs(g).max() > PASSIVITY_LIMIT:
            raise ValueError("Unexpected passive response")
        levels = db(g)
        peak = float(levels.max())
        scores[key] = dict(
            worst_db=peak,
            worst_mhz=float(FREQ[levels.argmax()] / 1e6),
            band_pass=peak <= LIMIT_DB,
        )

    def change(a, b):
        return dict(
            first=a,
            second=b,
            delta_db=scores[b]["worst_db"] - scores[a]["worst_db"],
            max_delta_gamma=float(abs(traces[b] - traces[a]).max()),
        )

    return dict(cases=scores, changes={key: change(*v) for key, v in PAIRS.items()})


def review(root, base, fine, out):
    if out.exists() or any(
        out.resolve().is_relative_to(p.resolve()) for p in (root, base, fine)
    ):
        raise ValueError("Select an empty output outside the input folders")
    traces = {}
    audit = {}
    signatures = set()
    grids = {}
    for name, (size, local, control) in CASES.items():
        folder = {"base": base, "fine": fine}.get(name, root / name)
        case = folder / "series"
        manifest = read(folder / "batch.json")["runs"]["series"]
        evidence(case, manifest)
        signature = tuple(copper_signature(case, "series", 0.8))
        signatures.add((signature, read_version(case / "run.log")))
        grid = read(case / "mesh.json")
        descriptor = grid_check(grid, name)
        grids[name] = grid
        u, i, checks = verify_job(
            case, "series", size, 0.8, "face", local, control=control
        )
        traces[name] = fullwave_reflection(u, i)
        audit[name] = dict(
            **descriptor,
            checks=checks,
            manifest_sha256=manifest,
            mesh_sha256=digest(case / "mesh.json"),
        )
    check_vertical_grids(grids)
    if (
        len(signatures) != 1
        or len({r["mesh_sha256"] for r in audit.values()}) != len(CASES)
        or grids["vertical24"][2] != grids["local24"][2]
    ):
        raise ValueError("Changed copper, version or unintended mesh axis")
    out.mkdir(parents=True)
    with (out / "refinement.csv").open("x", newline="", encoding="ascii") as fp:
        writer = csv.writer(fp, lineterminator="\n")
        writer.writerow(HEADER)
        for name, g in traces.items():
            writer.writerows(zip([name] * len(FREQ), FREQ / 1e6, db(g), g.real, g.imag))
    _, version = signatures.pop()
    result = dict(
        kind="series_mesh_control",
        site="S1",
        capacitance_pf=1.5,
        measured=False,
        openems=version,
        runs=audit,
        **analyze(traces),
        csv_sha256=digest(out / "refinement.csv"),
    )
    save(out / "refinement.json", result)
    return result


def replay_refinement(root, study=None):
    record = read(root / "refinement.json")
    source = root / "refinement.csv"
    if (
        record["kind"] != "series_mesh_control"
        or record["measured"] is not False
        or record["site"] != "S1"
        or record["capacitance_pf"] != 1.5
        or record["csv_sha256"] != digest(source)
        or set(record["runs"]) != set(CASES)
        or any(
            len({v[k] for v in record["runs"].values()}) != len(CASES)
            for k in ("mesh_sha256", "manifest_sha256")
        )
    ):
        raise ValueError("Wrong S1 control")
    with source.open(newline="", encoding="ascii") as fp:
        rows = list(csv.reader(fp))
    n = len(FREQ)
    if len(rows) != 1 + len(CASES) * n or rows[0] != HEADER:
        raise ValueError("Missing refinement samples")
    traces = {}
    for j, (name, (mesh, _, _)) in enumerate(CASES.items()):
        block = rows[1 + j * n : 1 + (j + 1) * n]
        if any(len(r) != 5 or r[0] != name for r in block):
            raise ValueError("Wrong refinement order")
        freq, level, x, y = np.array([row[1:] for row in block], float).T
        g = traces[name] = x + 1j * y
        meta = record["runs"][name]
        probe_checks(meta["checks"])
        lateral, board, launch = subdivisions(name)
        if (
            not np.array_equal(freq, FREQ / 1e6)
            or not np.allclose(level, db(g), atol=1e-8, rtol=0)
            or len(meta["grid"]) != 3
            or any(type(x) is not int or x < 2 for x in meta["grid"])
            or not all(
                valid_digest(meta[k]) for k in ("mesh_sha256", "manifest_sha256")
            )
            or meta["mesh"] != mesh
            or meta["s1_cells"] != lateral
            or meta["launch_cells"] != launch
            or meta["board_cells"] != board
        ):
            raise ValueError("Inconsistent refinement at " + name)
    if study:
        from pi_extract import STATES

        matched = {"base": "sheet-base", "fine": "sheet-fine"}
        if (study / "sheet-confirm").exists():
            matched["thirds36"] = "sheet-confirm"
        for key, directory in matched.items():
            folder = study / directory
            expected = load_traces(folder, [*STATES, "holdout"])["series"][1]
            primary = read(folder / "review.json")
            if (
                not np.allclose(expected, traces[key], rtol=0, atol=1e-9)
                or primary["openems"] != record["openems"]
                or primary["grid"] != record["runs"][key]["grid"]
                or primary["mesh_sha256"] != record["runs"][key]["mesh_sha256"]
            ):
                raise ValueError("S1 control differs from primary study")
    check_numeric({k: record[k] for k in ("cases", "changes")}, analyze(traces))
    return record


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="op", required=True)
    run = sub.add_parser("run")
    run.add_argument("controls", type=Path)
    run.add_argument("cases", choices=EXTRA, nargs="+")
    test = sub.add_parser("review")
    for key in ("controls", "base", "fine", "report"):
        test.add_argument(key, type=Path)
    args = ap.parse_args()
    if args.op == "run":
        if len(set(args.cases)) != len(args.cases) or any(
            (args.controls / c).exists() for c in args.cases
        ):
            ap.error("Each control needs a distinct fresh directory")
        for name in args.cases:
            with outcome(args.controls / name):
                solve(args.controls, name)
    else:
        with outcome(args.report):
            review(args.controls, args.base, args.fine, args.report)
            print(replay_refinement(args.report)["changes"])
