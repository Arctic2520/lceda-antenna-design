"""Confirm a screened capacitor at three values on three grids with independent FDTD."""

import argparse
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from antenna import read, save
from outcome import notice, outcome
from pi_convergence import GRIDS, canonical_copy, study
from pi_extract import CONFIRMATION, digest, run_job, reuse_cases
from pi_network import (
    FREQ,
    LIMIT_DB,
    MAX_ERROR_DB,
    PASSIVITY_LIMIT,
    db,
    fullwave_reflection,
    ideal,
    terminate,
)
from pi_replay import check_numeric, probe_checks, s4p, valid_digest
from pi_resolve import screen
from pi_review_em import copper_signature, evidence, read_version, verify_job
from pi_workflow import inventory, separate

CORNERS = ("low", "nominal", "high")
FALLBACK = "per_assembly_fullwave"


def protocol(root, *, independent):
    """Recompute the choice from the sealed study. Never trust a supplied screen.json."""
    data = study(root, circuit_check=independent)
    summary, rows = screen(root, data, validate=independent)
    if data["failed_checks"] or not rows:
        raise ValueError("Grid gate did not pass. Use the individual loaded results")
    from pi_resolve import rank

    status, candidate = rank(rows)
    if status != "screened" or not candidate:
        raise ValueError("No unique qualifying simulation candidate")
    if independent and not summary["proposed_simulation"]:
        raise ValueError("Independent network check required before solving")
    return make_plan(digest(root / "study.json"), data, candidate)


def make_plan(stamp, data, best):
    n = round(best["nominal_pf"] * 10)
    if not best["eligible"] or not 3 <= n <= 30:
        raise ValueError("Invalid screen winner")
    jobs = {
        corner: f"check-{best['site']}-{n + shift}"
        for shift, corner in enumerate(CORNERS, -1)
    }
    return dict(
        kind="independent_ideal_load_check",
        measured=False,
        assignment={},
        study_sha256=stamp,
        site=best["site"],
        nominal_pf=n / 10,
        assemblies={k: CONFIRMATION[job] for k, job in jobs.items()},
        jobs=jobs,
        grids={g: data["grids"][g]["mesh_sha256"] for g in GRIDS},
        count=len(jobs) * len(GRIDS),
        openems=data["openems"],
        limit_db=LIMIT_DB,
        tolerance_pf=0.1,
        error_budget_db=MAX_ERROR_DB,
        direct_db={g: data["runs"][g]["cases"]["direct"]["fullwave_db"] for g in GRIDS},
    )


def groups(plan):
    return {g: dict(cases=list(plan["jobs"].values())) for g in GRIDS}


def check_plan(path, expected):
    actual = read(path / "plan.json")
    check_numeric(actual, expected)
    return actual


def solve(source, out, jobs=1, resume=None):
    separate(source, out)
    separate(resume, out)
    if jobs not in (1, 2):
        raise ValueError("Use one or two parallel workers")
    plan = protocol(source, independent=True)
    layout = groups(plan)
    old = {}
    if resume:
        check_plan(resume, plan)
        old = inventory(resume, partial=True, groups=layout)
    out.mkdir(parents=True)
    save(out / "plan.json", plan)
    pending = []
    completed = {}
    for grid, group in layout.items():
        folder = out / grid
        cases = group["cases"]
        if any(grid + "/" + k in old for k in cases):
            recycled = reuse_cases(
                resume / grid, folder, cases, 36, 0.8, "face", True, grid
            )
        else:
            recycled = {}
            folder.mkdir()

        completed[grid] = dict(recycled)
        pending.extend((grid, j) for j in cases if j not in recycled)

    def compute(task):
        grid, job = task
        return run_job(out / grid, job, 36, 0.8, "face", True, False, grid)

    # Run finer jobs first. Keep the same worker limit across grid boundaries.
    pending.reverse()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for (grid, job), stamp in zip(pending, pool.map(compute, pending), strict=True):
            completed[grid][job] = stamp
    for grid, group in layout.items():
        save(
            out / grid / "batch.json",
            dict(
                mesh=36,
                width_mm=0.8,
                sampling="face",
                local_refine=True,
                mesh_control=grid,
                runs={k: completed[grid][k] for k in group["cases"]},
            ),
        )
    records = inventory(out, groups=layout)
    if any(records[k] != v for k, v in old.items()):
        raise ValueError("Previously checked field data changed")
    save(
        out / "inventory.json",
        dict(
            manifests=records,
            reused=list(old),
            solved=[k for k in records if k not in old],
        ),
    )
    return dict(solved=len(records) - len(old), reused=len(old))


def collect(source, raw, out):
    separate(source, out)
    separate(raw, out)
    plan = check_plan(raw, protocol(source, independent=True))
    records = inventory(raw, groups=groups(plan))
    traces = []
    meta = {}
    for grid in GRIDS:
        for key, job in plan["jobs"].items():
            case = raw / grid / job
            ident = grid + "/" + job
            evidence(case, records[ident])
            if (
                read_version(case / "run.log") != plan["openems"]
                or digest(case / "mesh.json") != plan["grids"][grid]
            ):
                raise ValueError(
                    "Solver or actual mesh differs from the screened network"
                )
            copper_signature(case, job, 0.8)
            u, i, info = verify_job(case, job, 36, 0.8, "face", True, control=grid)
            values = fullwave_reflection(u, i)
            meta[ident] = dict(manifest=records[ident], checks=info)
            traces.extend(
                [grid, key, hz, gamma.real, gamma.imag]
                for hz, gamma in zip(FREQ, values, strict=True)
            )
            evidence(case, records[ident])
    out.mkdir(parents=True)
    with (out / "loaded.csv").open("x", encoding="ascii", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["grid", "corner", "Hz", "s11_re", "s11_im"])
        w.writerows(traces)
    save(out / "plan.json", plan)
    save(out / "probes.json", meta)
    for name in ("plan.json", "probes.json"):
        canonical_copy(out / name, out / name)
    result = replay(source, out, sealed=False)
    save(out / "confirmation.json", result)
    canonical_copy(out / "confirmation.json", out / "confirmation.json")
    return result


def assess(plan, cases):
    if set(cases) != set(GRIDS) or any(set(v) != set(CORNERS) for v in cases.values()):
        raise ValueError("Require every grid and tolerance corner")
    failed = []
    spreads = {}
    for corner in CORNERS:
        worst = []
        for g in GRIDS:
            r = cases[g][corner]
            a, b = r["fullwave_db"], r["circuit_db"]
            if not np.isfinite([a, b, plan["direct_db"][g]]).all():
                raise ValueError("Expected finite results")
            worst.append(a)
            if abs(a - b) > MAX_ERROR_DB:
                failed.append(f"{g}.{corner}.error")
            if max(a, b) > LIMIT_DB:
                failed.append(f"{g}.{corner}.limit")
            if max(a, b) >= plan["direct_db"][g]:
                failed.append(f"{g}.{corner}.baseline")
        spreads[corner] = max(worst) - min(worst)
        if spreads[corner] > MAX_ERROR_DB:
            failed.append(corner + ".spread")
    return dict(
        status=FALLBACK if failed else "ideal_load_confirmed",
        kind="fullwave_simulation",
        measured=False,
        component_verified=False,
        assignment={},
        failed_checks=failed,
        cases=cases,
        spread_db=spreads,
        worst_db=max(t["fullwave_db"] for row in cases.values() for t in row.values()),
        max_error_db=max(
            abs(t["fullwave_db"] - t["circuit_db"])
            for row in cases.values()
            for t in row.values()
        ),
    )


def replay(source, folder, *, sealed=True, traces=None):
    plan = check_plan(folder, protocol(source, independent=False))
    meta = read(folder / "probes.json")
    expected = {g + "/" + j for g in GRIDS for j in plan["jobs"].values()}
    if set(meta) != expected or len({t["manifest"] for t in meta.values()}) != len(
        expected
    ):
        raise ValueError("Repeated or missing loaded run")
    for rec in meta.values():
        if not valid_digest(rec["manifest"]):
            raise ValueError("Invalid solver digest")
        probe_checks(rec["checks"])
    with (folder / "loaded.csv").open(encoding="ascii", newline="") as f:
        rows = list(csv.reader(f))
    if (
        not rows
        or rows.pop(0) != ["grid", "corner", "Hz", "s11_re", "s11_im"]
        or len(rows) != plan["count"] * len(FREQ)
    ):
        raise ValueError("Missing loaded spectra")
    result = {}
    curves = {}
    for grid in GRIDS:
        result[grid] = {}
        curves[grid] = {}
        matrix = s4p(source / grid / "fixture.s4p")
        cell = read(source / grid / "review.json")["cell"]
        for key in CORNERS:
            sample = rows[: len(FREQ)]
            del rows[: len(FREQ)]
            if any(len(r) != 5 or r[:2] != [grid, key] for r in sample):
                raise ValueError("Unexpected grid or value")
            values = np.array([r[2:] for r in sample], float)
            if not np.isfinite(values).all() or not np.array_equal(values[:, 0], FREQ):
                raise ValueError("Invalid frequency or sample")
            fw = values[:, 1] + 1j * values[:, 2]
            if max(abs(fw)) > PASSIVITY_LIMIT:
                raise ValueError("Nonpassive control")
            fast, _ = terminate(matrix, ideal(plan["assemblies"][key], cell))
            curves[grid][key] = (fw, fast)
            result[grid][key] = dict(
                fullwave_db=float(max(db(fw))),
                circuit_db=float(max(db(fast))),
                max_delta_gamma=float(max(abs(fw - fast))),
                max_pointwise_db=float(max(abs(db(fw) - db(fast)))),
            )
    decision = assess(plan, result)
    decision["sources"] = {
        k: digest(folder / k) for k in ("loaded.csv", "probes.json", "plan.json")
    }
    if sealed:
        check_numeric(read(folder / "confirmation.json"), decision)
    if traces is not None:
        traces.update(curves)
    return decision


def summary(source, folder, *, traces=None):
    """Replay the loaded archive separately from the screening decision."""
    result = replay(source, folder, traces=traces)
    plan = read(folder / "plan.json")
    if digest(folder / "plan.json") != result["sources"]["plan.json"]:
        raise ValueError("Confirmation plan changed during replay")
    return result | {
        key: plan[key]
        for key in ("site", "nominal_pf", "tolerance_pf", "count", "assemblies")
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_subparsers(dest="action", required=True)
    for name in ("plan", "solve", "review", "replay"):
        sub = group.add_parser(name)
        sub.add_argument("study", type=Path)
        if name == "solve":
            sub.add_argument("--jobs", type=int, choices=(1, 2), default=1)
            sub.add_argument("--resume-from", type=Path)
        if name == "review":
            sub.add_argument("raw", type=Path)
        if name == "replay":
            sub.add_argument("records", type=Path)
        if name in ("solve", "review"):
            sub.add_argument("output", type=Path)
    args = cli.parse_args()
    with outcome(getattr(args, "output", None)):
        try:
            if args.action == "plan":
                output = protocol(args.study, independent=True)
            elif args.action == "solve":
                output = solve(args.study, args.output, args.jobs, args.resume_from)
            elif args.action == "review":
                output = collect(args.study, args.raw, args.output)
            else:
                output = replay(args.study, args.records)
            if output.get("status") == FALLBACK:
                notice("Use individual loaded runs only")
            print(json.dumps(output, indent=2, allow_nan=False))
        except (
            ValueError,
            KeyError,
            TypeError,
            OSError,
            ImportError,
            IndexError,
        ) as exc:
            cli.error(str(exc))


if __name__ == "__main__":
    main()
