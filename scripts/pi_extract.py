"""Independent openEMS drives and loaded re-solves for the 23 mm pi fixture."""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from antenna import read, save
from outcome import outcome
from pi_solve import fixture

PORTS = ("J1", "P1", "S1", "P2")
# A missing site is open. C values are in pF.
STATES = {
    "direct": {"S1": "link"},
    "series": {"S1": 1.5},
    "input": {"P1": 0.8, "S1": "link"},
    "output": {"S1": "link", "P2": 0.8},
}
JOBS = (*PORTS, *STATES)
# Freeze this combination independently of any search or component fit.
HOLDOUT = {"P1": 0.4, "S1": 1.2, "P2": 0.5}


def capacitor(site, tenths):
    """One ideal capacitor on the calibrated fixture. Shunts retain the S1 link."""
    if site not in PORTS[1:] or type(tenths) is not int or not 2 <= tenths <= 31:
        raise ValueError("Use one matching capacitor between 0.2 and 3.1 pF")
    parts = {} if site == "S1" else {"S1": "link"}
    parts[site] = tenths / 10
    return parts


# Supplemental drives never enter the four controls or the holdout.
CONFIRMATION = {
    f"check-{site}-{n}": capacitor(site, n) for site in PORTS[1:] for n in range(2, 32)
}
ASSEMBLIES = {**STATES, "holdout": HOLDOUT, **CONFIRMATION}
Z0 = 50
VERTICAL = ("vertical", "board", "launch")
SERIES_CONTROLS = VERTICAL
LOCAL_DIVISIONS = {"thirds": 3, "quarters": 4, "fifths": 5}


def gaps(width):
    """Start and stop are opposite terminals of one floating differential port."""
    h = width / 2
    return {
        "P1": ("x", [8, 14.3 - h, -1], [8.8, 14.3 + h, -1]),
        "S1": ("y", [7.5 - h, 11.5, -1], [7.5 + h, 12.3, -1]),
        "P2": ("x", [8, 9.5 - h, -1], [8.8, 9.5 + h, -1]),
    }


def anchors(axes, grid, size, air, faces, refine=False, fine=False, control=None):
    """Preserve fixed reference planes, even on the one-port control runs."""
    for i, length in enumerate([*size, 0]):
        fixed = {round(c[i], 9) for _, a, b in faces.values() for c in (a, b)}
        if refine:
            # Protect both pad boundaries, the narrow control and the sheet.
            fixed.update(
                (
                    [7.0, 7.5, 8.0, 8.8, 9.8],
                    [9.0, 9.5, 10.0, 10.5, 11.5, 12.3, 13.3, 13.8, 14.3, 14.8],
                    [],
                )[i]
            )
        if i < 2:
            axes[i].update(v + 0.5 for v in range(2, 22 if i == 0 else 8))
        values = sorted({round(x, 9) for x in axes[i]} - fixed)
        lines = []
        for x in values:
            if min(abs(x - u) for u in fixed) >= 0.13999 and (
                not lines or x - lines[-1] >= 0.13999
            ):
                lines.append(x)
        lines = sorted(fixed.union(lines))
        if fine and (control not in VERTICAL or i == 2):
            parts = LOCAL_DIVISIONS.get(control, 2)
            # Keep every original copper edge. Add planes across the gaps and
            # subdivide the first air and substrate cells beside the terminals.
            lo, hi = [(7, 9.8), (9, 14.8), (-1.8, 0)][i]
            if control == "board":
                lo = -1
            if control == "launch":
                hi = -1
            lines = sorted(
                lines
                + [
                    ((parts - k) * x + k * y) / parts
                    for x, y in zip(lines, lines[1:])
                    if lo <= x < y <= hi and y - x > 0.24
                    for k in range(1, parts)
                ]
            )
        if any(y - x < 0.04999 for x, y in zip(lines, lines[1:])):
            raise ValueError("Nearly coincident mesh planes")
        grid.AddLine(i, [-air - (i == 2), *lines, length + air])


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def terminals(width, p1_only=False):
    if p1_only:
        return {**gaps(0.8), "P1": gaps(width)["P1"]}
    return gaps(width)


def valid_resolution(mesh, width, sampling, fine, control):
    return control is None or (
        control in LOCAL_DIVISIONS
        and mesh == 36
        and fine is True
        and width == 0.8
        and sampling == "face"
    )


def simulate(out, job, mesh, width, sampling, fine=False, p1_only=False, control=None):
    import numpy as np
    from patch import run_fdtd

    series_only = control in SERIES_CONTROLS and (job, mesh, width, sampling, fine) == (
        "series",
        24,
        0.8,
        "face",
        True,
    )
    if not (valid_resolution(mesh, width, sampling, fine, control) or series_only) or (
        control and p1_only
    ):
        raise ValueError("Unsupported terminal subdivision for this assembly")
    if p1_only and (job != "input" or sampling != "face" or width not in (0, 0.6, 0.8)):
        raise ValueError("P1 study requires the input-shunt control")
    multi = job in PORTS
    p, g, fd, cs, grid, step, axes, air, flat, launch = fixture(
        out,
        "raised",
        mesh,
        4.3,
        assembly=ASSEMBLIES.get(job),
        drive=job if multi else "J1",
        width_mm=width,
        sampling=sampling,
        end_criteria=1e-6 if sampling == "center" else 1e-8,
        max_steps=100000,
        local_refine=fine,
        **({"p1_only": True} if p1_only else {}),
        **({"mesh_control": control} if control else {}),
    )
    faces = {"J1": launch, **terminals(width, p1_only)}
    protected = {"J1": launch, **gaps(0.8 if p1_only else width or 0.8)}
    if p1_only:
        # Pin the same narrow and both finite-width endpoints in all three solves.
        protected["P1_inner"] = gaps(0.6)["P1"]
    # Retain identical mesh lines for the narrow control and 0.8 mm sheet.
    anchors(
        axes,
        grid,
        g["board_mm"],
        air,
        protected,
        sampling == "face",
        fine,
        control,
    )
    if not multi:
        for site, value in ASSEMBLIES[job].items():
            axis, a, b = faces[site]
            if value == "link":
                if width == 0:
                    _, a, b = gaps(0.8)[site]
                flat(-1, a[0], a[1], b[0], b[1])
            else:
                lump = cs.AddLumpedElement(
                    site, ny="xyz".index(axis), caps=True, C=value * 1e-12
                )
                lump.AddBox(a, b, priority=20)
    ports = {}
    for i, (site, (axis, a, b)) in enumerate(faces.items(), 1):
        if multi or site == "J1":
            ports[site] = fd.AddLumpedPort(
                i,
                Z0,
                a,
                b,
                axis,
                float(p["drive"] == site),
                priority=5 if i == 1 else 20,
            )
    save(out / "ports.json", faces)

    def install_probes(cs, grid):
        if sampling == "face":
            from pi_faces import install

            meta = install(cs, grid, {site: faces[site] for site in ports})
            save(out / "quadrature.json", meta)

    folder, dims, _ = run_fdtd(p, out, fd, cs, grid, step, install_probes)
    save(out / "mesh.json", [grid.GetLines(i).tolist() for i in range(3)])
    f = np.linspace(2402e6, 2480e6, 81)
    records = {"hz": f}
    for name, port in ports.items():
        port.CalcPort(folder, f)
        records[name + "_u"] = port.uf_tot
        records[name + "_i"] = port.if_tot
    if not all(np.isfinite(a).all() for a in records.values()):
        raise ValueError("Nonfinite probe output")
    np.savez(out / "waves.npz", **records)
    save(
        out / "probe.json",
        dict(job=job, grid=dims, active_ports=list(ports), reference_ohm=Z0),
    )


def run_job(root, job, mesh, width, sampling, fine=False, p1_only=False, control=None):
    out = root / job
    out.mkdir()
    cmd = [
        sys.executable,
        "-B",
        str(Path(__file__).resolve()),
        str(out),
        "--worker",
        job,
        "--mesh",
        str(mesh),
        "--width",
        str(width),
        "--sampling",
        sampling,
    ]
    if fine:
        cmd.append("--local-refine")
    if p1_only:
        cmd.append("--p1-only")
    if control:
        cmd.extend(["--mesh-control", control])
    log = out / "run.log"
    with log.open("wb") as file:
        result = subprocess.run(
            cmd,
            stdout=file,
            stderr=subprocess.STDOUT,
            timeout=7200,
            creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
        )
    text = log.read_text(encoding="utf8", errors="replace")
    end = re.findall(
        r"RunFDTD:\s+end-criteria of\s+(-?[0-9.]+)\s*dB reached", text, re.I
    )
    if (
        result.returncode
        or "unused primitive" in text.lower()
        or not end
        or float(end[-1]) > (-80 if sampling == "face" else -60)
    ):
        raise RuntimeError(f"Check {log} for termination or geometry errors")
    files = {
        p.relative_to(out).as_posix(): digest(p)
        for p in sorted(out.rglob("*"))
        if p.is_file()
    }
    save(out / "manifest.json", files)
    print(job, "converged", flush=True)
    return digest(out / "manifest.json")


def reuse_cases(source, root, cases, mesh, width, sampling, fine, control=None):
    """Copy only complete, matching jobs into a new run. Never write to the earlier batch."""
    from pi_review_em import copper_signature, evidence, read_version, verify_job

    if (
        not source.is_dir()
        or source.is_symlink()
        or source.resolve().is_relative_to(root.resolve())
        or root.resolve().is_relative_to(source.resolve())
    ):
        raise ValueError("The previous and new batch directories must be separate")
    summary = source / "batch.json"
    prior = read(summary) if summary.is_file() else None
    if prior is not None and (
        prior.get("mesh") != mesh
        or prior.get("width_mm") != width
        or prior.get("sampling", "center") != sampling
        or prior.get("local_refine", False) != fine
        or prior.get("mesh_control") != control
        or set(prior.get("runs", {})) != set(cases)
    ):
        raise ValueError("Batch parameters differ from requested run")
    old = {}
    signatures = set()
    for case in cases:
        here = source / case
        index = here / "manifest.json"
        if not index.is_file():
            if prior is not None:
                raise ValueError("Incomplete supposedly finished batch at " + case)
            continue
        if (
            here.is_symlink()
            or not here.resolve().is_relative_to(source.resolve())
            or any(
                p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                for p in here.rglob("*")
            )
        ):
            raise ValueError("Only local regular solver files can be reused")
        sha = prior["runs"][case] if prior is not None else digest(index)
        evidence(here, sha)
        verify_job(here, case, mesh, width, sampling, fine, control=control)
        signatures.add(
            (
                digest(here / "mesh.json"),
                read_version(here / "run.log"),
                tuple(copper_signature(here, case, width)),
            )
        )
        old[case] = sha
    if not old or len(signatures) != 1:
        raise ValueError("No completed matching jobs or inconsistent meshes")
    root.mkdir(parents=True)
    for case, sha in old.items():
        shutil.copytree(source / case, root / case, symlinks=True)
        evidence(root / case, sha)
    save(
        root / "resume.json",
        dict(reused=old, recomputed=[c for c in cases if c not in old]),
    )
    print(f"Rechecked and reused {len(old)} of {len(cases)} jobs", flush=True)
    return old


def run(
    root,
    mesh=24,
    width=0.8,
    jobs=1,
    sampling="face",
    fine=False,
    holdout=False,
    resume=None,
    control=None,
):
    if not valid_resolution(mesh, width, sampling, fine, control):
        raise ValueError(
            "Thirds, quarters and fifths require mesh 36, 0.8 mm face ports and local refinement"
        )
    if not 16 <= mesh <= 48 or width not in (0.0, 0.6, 0.7, 0.8) or jobs not in (1, 2):
        raise ValueError("Unsupported mesh, gap width or concurrency")
    if sampling not in ("center", "face") or (
        sampling == "center" and (fine or holdout)
    ):
        raise ValueError("Use face sampling for refinement and holdout")
    cases = ("holdout",) if holdout else JOBS
    if resume is None:
        root.mkdir(parents=True)
        prior = {}
    else:
        prior = reuse_cases(resume, root, cases, mesh, width, sampling, fine, control)

    def solve_or_reuse(job):
        if job in prior:
            return prior[job]
        return run_job(root, job, mesh, width, sampling, fine, False, control)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        manifests = list(pool.map(solve_or_reuse, cases))
    if prior:
        from pi_review_em import read_version

        if len({read_version(root / j / "run.log") for j in cases}) != 1:
            raise ValueError("Mixed solver versions")
    if len({digest(root / j / "mesh.json") for j in cases}) != 1:
        raise ValueError("Control and drive meshes do not match")
    save(
        root / "batch.json",
        dict(
            mesh=mesh,
            width_mm=width,
            sampling=sampling,
            local_refine=fine,
            runs=dict(zip(cases, manifests)),
            **({"mesh_control": control} if control else {}),
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mesh", type=int, default=24)
    parser.add_argument(
        "--resume-from",
        type=Path,
        help="Recheck completed jobs in an earlier batch and copy them to a new output",
    )
    parser.add_argument(
        "--width", type=float, default=0.8, choices=(0.0, 0.6, 0.7, 0.8)
    )
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=1)
    parser.add_argument(
        "--local-refine",
        action="store_true",
        help="Subdivide the gaps and vertical cells",
    )
    parser.add_argument(
        "--holdout-only",
        action="store_true",
        help="Solve only the independent three-capacitor control",
    )
    parser.add_argument("--p1-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--mesh-control",
        choices=(*SERIES_CONTROLS, *LOCAL_DIVISIONS),
        help="Use thirds, quarters or fifths with --mesh 36 --local-refine. Vertical controls apply to the S1 experiment only.",
    )
    parser.add_argument(
        "--worker", choices=(*PORTS, *ASSEMBLIES), help=argparse.SUPPRESS
    )
    parser.add_argument(
        "--sampling",
        choices=("center", "face"),
        help="face uses area and length quadrature (default)",
    )
    args = parser.parse_args()
    if args.resume_from and (
        args.worker
        or args.output.resolve().is_relative_to(args.resume_from.resolve())
        or args.resume_from.resolve().is_relative_to(args.output.resolve())
    ):
        parser.error("Keep the previous batch separate from the new run")
    if args.worker:
        if not args.output.is_dir() or any(
            p.name != "run.log" for p in args.output.iterdir()
        ):
            parser.error("Expected a fresh solver directory")
        simulate(
            args.output,
            args.worker,
            args.mesh,
            args.width,
            args.sampling or "face",
            args.local_refine,
            args.p1_only,
            args.mesh_control,
        )
    elif args.mesh_control in SERIES_CONTROLS:
        parser.error("Use pi_refine.py for the S1 mesh controls")
    elif args.p1_only:
        parser.error("Use pi_terminal.py for the fixed-grid width comparison")
    else:
        with outcome(args.output):
            run(
                args.output,
                args.mesh,
                args.width,
                args.jobs,
                args.sampling or "face",
                args.local_refine,
                args.holdout_only,
                args.resume_from,
                args.mesh_control,
            )
