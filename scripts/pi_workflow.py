"""Plan, solve or independently review the complete 23 mm four-port experiment."""

import argparse
import csv
import json
import math
import re
import shutil
from pathlib import Path

import pi_extract
import pi_refine
import pi_terminal
from antenna import read, save
from outcome import outcome, notice
from pi_extract import JOBS, digest
from pi_review_em import evidence, verify_job, read_version

# Paths are shared with the individual solver commands. No implicit solver runs.
NETWORKS = {
    "a24": {},
    "h24": dict(holdout=True),
    "a30": dict(mesh=30, fine=True),
    "h30": dict(mesh=30, fine=True, holdout=True),
    "control/thirds36": dict(mesh=36, fine=True, control="thirds"),
    "h36": dict(mesh=36, fine=True, holdout=True, control="thirds"),
    "n24": dict(width=0.0),
    "n30": dict(width=0.0, mesh=30, fine=True),
    "center": dict(sampling="center"),
}
WIDTHS = {"p24": 24, "p30": 30}
EXTRA = [k for k in pi_refine.EXTRA if k != "thirds36"]


def plan():
    groups = {}
    for name, kw in NETWORKS.items():
        cases = ["holdout"] if kw.get("holdout") else list(JOBS)
        groups[name] = dict(
            mesh=kw.get("mesh", 24),
            width_mm=kw.get("width", 0.8),
            sampling=kw.get("sampling", "face"),
            local_refine=kw.get("fine", False),
            mesh_control=kw.get("control"),
            cases=cases,
        )
    for name, size in WIDTHS.items():
        groups[name] = dict(
            mesh=size,
            p1_widths_mm=list(pi_terminal.WIDTHS.values()),
            cases=[k + "/input" for k in pi_terminal.WIDTHS],
        )
    for key in EXTRA:
        size, fine, variant = pi_refine.CASES[key]
        groups["control/" + key] = dict(
            mesh=size, local_refine=fine, mesh_control=variant, cases=["series"]
        )
    return dict(
        kind="four_port_plan",
        measured=False,
        groups=groups,
        solver_runs=sum(len(v["cases"]) for v in groups.values()),
    )


def separate(root, out):
    if out.exists() or out.is_symlink():
        raise ValueError("Choose a new output directory")
    if root and (
        not root.is_dir()
        or out.resolve().is_relative_to(root.resolve())
        or root.resolve().is_relative_to(out.resolve())
    ):
        raise ValueError("Input and output must be separate directories")


def inventory(root, partial=False, *, groups=None):
    """Validate manifests before reserving time for any more field solves."""
    if not root.is_dir() or any(
        p.is_symlink() or getattr(p, "is_junction", lambda: False)()
        for p in (root, *root.rglob("*"))
    ):
        raise ValueError("Use a local field archive without filesystem links")
    result = {}
    versions = set()
    if groups is None:
        groups = plan()["groups"]
    for name, group in groups.items():
        index = root / name / "batch.json"
        batch = read(index) if index.is_file() else None
        if batch is None and not partial:
            raise ValueError("Missing batch: " + name)
        if batch is not None and set(batch["runs"]) != {
            v.split("/")[0] for v in group["cases"]
        }:
            raise ValueError("Unexpected batch contents: " + name)
        for case in group["cases"]:
            key = name + "/" + case
            folder = root / key
            m = folder / "manifest.json"
            if batch is None and not m.exists():
                continue
            expected = batch["runs"][case.split("/")[0]] if batch else digest(m)
            evidence(folder, expected)
            versions.add(read_version(folder / "run.log"))
            result[key] = expected
    actual = {
        p.parent.relative_to(root).as_posix() for p in root.rglob("manifest.json")
    }
    if (
        actual != set(result)
        or not result
        or len(versions) != 1
        or "unknown" in versions
    ):
        raise ValueError("Missing, unexpected or mixed-version field records")
    archive = root / "inventory.json"
    if archive.exists() and read(archive)["manifests"] != result:
        raise ValueError("Raw manifest list differs from the completed run")
    return result


def controls(root, name, source, prior):
    """Keep P1 at fixed S1 width. Extra mesh controls use independent S1 loads."""
    out = root / name
    out.mkdir(parents=True)
    runs = {}
    if name in WIDTHS:
        size = WIDTHS[name]
        settings = {
            key + "/input": ("input", size, width, "face", size == 30, True, None)
            for key, width in pi_terminal.WIDTHS.items()
        }
    else:
        size, fine, control = pi_refine.CASES[name.split("/")[1]]
        settings = {"series": ("series", size, 0.8, "face", fine, False, control)}
    for case, params in settings.items():
        key = name + "/" + case
        job = out / case
        job.parent.mkdir(parents=True, exist_ok=True)
        if key in prior:
            verify_job(source / key, *params)
            sha = prior[key]
            shutil.copytree(source / key, job, symlinks=True)
            evidence(job, sha)
        else:
            sha = pi_extract.run_job(job.parent, *params)
        runs[case.split("/")[0]] = sha
    save(out / "batch.json", dict(runs=runs))


def solve(out, jobs=1, source=None):
    separate(source, out)
    prior = inventory(source, partial=True) if source else {}
    todo = plan()
    out.mkdir(parents=True)
    save(out / "plan.json", todo)
    for name, group in todo["groups"].items():
        print("Checking", name, flush=True)
        with outcome(out / name):
            if name in NETWORKS:
                resume = (
                    source / name
                    if any(name + "/" + case in prior for case in group["cases"])
                    else None
                )
                pi_extract.run(out / name, jobs=jobs, resume=resume, **NETWORKS[name])
            else:
                controls(out, name, source, prior)
    current = inventory(out)
    if any(current[k] != v for k, v in prior.items()):
        raise ValueError("A previously verified field record changed")
    save(
        out / "inventory.json",
        dict(
            manifests=current,
            reused=list(prior),
            solved=[k for k in current if k not in prior],
        ),
    )
    return dict(reused=len(prior), solved=len(current) - len(prior))


def run_table(root, manifests, output):
    """Report solver time separately from elapsed time for a parallel workflow."""
    rows = []
    for name, sha in manifests.items():
        directory = root / name
        probe = read(directory / "probe.json")
        log = (directory / "run.log").read_text(encoding="utf8", errors="replace")
        matches = re.findall(
            r"RunFDTD:\s+end-criteria of\s+(-?[\d.]+)\s*dB reached after (\d+) timesteps \((-?[\d.]+)dB\)",
            log,
            re.I,
        )
        if len(matches) != 1:
            raise ValueError("Missing end criterion for " + name)
        target, count, energy = matches[0]
        cells = math.prod(probe["grid"])
        elapsed = None
        # Timing text may be absent in other solver builds.
        times = re.findall(
            r"Time for (\d+) iterations with ([\d.]+) cells\s*:\s*([\d.]+) sec", log
        )
        if len(times) == 1:
            n, size, duration = times[0]
            if int(n) != int(count) or float(size) != cells:
                raise ValueError("Solver log disagrees with probe at " + name)
            elapsed = float(duration)
        rows.append(
            dict(
                case=name,
                grid_cells=cells,
                steps=int(count),
                target_db=float(target),
                end_db=float(energy),
                solver_seconds=elapsed,
                manifest_sha256=sha,
            )
        )
    with output.open("x", encoding="ascii", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    timings = [r["solver_seconds"] for r in rows if r["solver_seconds"] is not None]
    return dict(
        recorded=len(timings),
        sum_run_seconds=round(sum(timings), 3) if timings else None,
        maximum_cells=max(r["grid_cells"] for r in rows),
        table_sha256=digest(output),
    )


def review(root, out, part=None):
    """Rebuild the comparisons from field data without invoking openEMS."""
    from pi_dashboard import build
    from pi_review_em import review as review_case
    from pi_screen import write_table
    from pi_stability import study
    from pi_time import check_windows

    separate(root, out)
    manifests = inventory(root)
    data = out / "networks"
    summary = study(
        [root / "a24", root / "a30"],
        [root / "n24", root / "n30"],
        [root / "h24", root / "h30"],
        data,
        part,
        confirm=[root / "control/thirds36", root / "h36"],
    )
    review_case(root / "center", data / "center-24")
    for src, dst in [("p24", "widths"), ("p30", "widths-fine")]:
        pi_terminal.check(root / src, data / dst)
    pi_refine.review(root / "control", root / "a24", root / "a30", data / "refine")
    checked = summary["sheet_controls_pass"] and part is not None
    if part is not None and not checked:
        notice("Skipped part prediction because the sheet controls did not pass")
    build(data, out / "report", circuit_check=True, model=part if checked else None)
    screen = write_table(data, out / "screen", True)
    windows = check_windows(root, data, out / "time-window.csv")
    timings = run_table(root, manifests, out / "fields.csv")
    if inventory(root) != manifests:
        raise ValueError("Field records changed during review")
    audit = dict(
        kind="raw_replay",
        field_solver_run=False,
        measured=False,
        field_records=len(manifests),
        use=summary["use"],
        assignment={},
        screened=screen["candidates"],
        component_checked=checked,
        time_windows=windows,
        field_timings=timings,
        summary_sha256=digest(data / "study.json"),
        verification_sha256=digest(out / "report/verification.json"),
        time_window_sha256=digest(out / "time-window.csv"),
    )
    save(out / "audit.json", audit)
    return audit


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("plan", help="Print the fixed cases without writing or solving")
    run = sub.add_parser("solve", help="Run openEMS for missing cases only")
    run.add_argument("output", type=Path)
    run.add_argument("--jobs", choices=(1, 2), type=int, default=1)
    run.add_argument("--resume-from", type=Path)
    check = sub.add_parser(
        "review", help="Rebuild the numerical controls without launching openEMS"
    )
    check.add_argument("raw", type=Path)
    check.add_argument("output", type=Path)
    check.add_argument("--s2p", type=Path)
    args = cli.parse_args()
    if args.action == "plan":
        print(json.dumps(plan(), indent=2))
        return
    with outcome(args.output):
        if args.action == "solve":
            result = solve(args.output, args.jobs, args.resume_from)
        else:
            result = review(args.raw, args.output, args.s2p)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
