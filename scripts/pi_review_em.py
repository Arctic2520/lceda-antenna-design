"""Reconstruct four-port and one-port controls from independent raw probe records."""

import argparse
import csv
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from antenna import read, save
from outcome import outcome, notice
from pi_board import layout
from pi_extract import (
    ASSEMBLIES,
    HOLDOUT,
    LOCAL_DIVISIONS,
    JOBS,
    PORTS,
    STATES,
    Z0,
    digest,
    gaps,
    terminals,
)
from pi_model import bare_conductors, coords, one_box, substrate, verify_probes
from pi_network import (
    LIMIT_DB,
    MAX_ERROR_DB,
    FREQ,
    checked_load,
    compare,
    db,
    fullwave_reflection,
    ideal,
    scattering,
    quality,
)


def check_model(out, job, width, p1_only=False):
    model = ET.parse(out / "model.xml")
    multi = job in PORTS
    drive = job if multi else "J1"
    faces = read(out / "ports.json")
    expected = {
        "J1": ["z", [7.25, 17.25, -1.8], [7.75, 17.5, -1]],
        **{k: list(v) for k, v in terminals(width, p1_only).items()},
    }
    if faces != expected or read(out / "geometry.json") != layout():
        raise ValueError("Fixture geometry or port plane changed")

    def check_box(node, site):
        axis, a, b = faces[site]
        box = one_box(node)
        if box.get("Priority") != ("5" if site == "J1" else "20") or any(
            not np.allclose(
                [float(box.find(point).get(x)) for x in "XYZ"], v, rtol=0, atol=1e-7
            )
            for point, v in [("P1", a), ("P2", b)]
        ):
            raise ValueError("Incorrect terminal pair")
        return "xyz".index(axis)

    sources = model.findall(".//Excitation")
    i = PORTS.index(drive) + 1
    if (
        len(sources) != 1
        or sources[0].get("Name") != f"port_excite_{i}"
        or sources[0].get("Enabled") != "1"
    ):
        raise ValueError("Wrong active drive")
    axis = check_box(sources[0], drive)
    if not np.array_equal(
        np.fromstring(sources[0].get("Excite"), sep=","), -np.eye(3)[axis]
    ):
        raise ValueError("Wrong excitation direction")
    ports = PORTS if multi else ("J1",)
    values = {f"port_resist_{i}": (site, "R", Z0) for i, site in enumerate(ports, 1)}
    for site, value in ASSEMBLIES.get(job, {}).items():
        if value != "link":
            values[site] = (site, "C", value * 1e-12)
    for part in model.findall(".//LumpedElement"):
        entry = values.pop(part.get("Name"), None)
        if not entry:
            raise ValueError("Extra port or load")
        site, kind, value = entry
        if (
            not np.isclose(float(part.get(kind, "nan")), value, rtol=1e-9, atol=0)
            or part.get("Direction") != str(check_box(part, site))
            or part.get("Caps") != "1"
            or set(part.attrib).intersection({"R", "L", "C"}) != {kind}
        ):
            raise ValueError("Incorrect port or component")
    if values:
        raise ValueError("Missing port or load")
    return ports


def fourier(source):
    """Probe clocks are staggered by half a time step. Use each time column."""
    data = np.loadtxt(source, comments="%", ndmin=2)
    if data.shape[1] != 2 or len(data) < 3 or not np.isfinite(data).all():
        raise ValueError("Bad raw probe")
    t, v = data.T
    dt = t[1] - t[0]
    if not 0 < dt < 0.5 / FREQ[-1] or not np.allclose(
        np.diff(t), dt, atol=0, rtol=1e-6
    ):
        raise ValueError("Invalid probe timebase")
    return 2 * dt * (np.exp(-2j * np.pi * FREQ[:, None] * t) @ v)


def raw(out, ports):
    u, i = [], []
    residual = 0.0
    with np.load(out / "waves.npz", allow_pickle=False) as ref:
        if not np.array_equal(ref["hz"], FREQ):
            raise ValueError("Frequency mismatch")
        for n, site in enumerate(ports, 1):
            for letter, values in [("u", u), ("i", i)]:
                data = fourier(out / "solver" / f"port_{letter}t_{n}")
                expected = ref[f"{site}_{letter}"]
                size = float(abs(data).max())
                if (
                    not size > 0
                    or expected.shape != FREQ.shape
                    or not np.isfinite(expected).all()
                ):
                    raise ValueError("Invalid voltage or current")
                delta = float(max(abs(data - expected))) / size
                if not delta < 1e-7:
                    raise ValueError("Independent Fourier and solver waves differ")
                residual = max(residual, delta)
                values.append(data)
    return np.column_stack(u), np.column_stack(i), residual


def integrate(out, ports):
    from pi_faces import probes

    faces = read(out / "ports.json")
    lines = read(out / "mesh.json")
    plan = {site: probes(lines, site, faces[site]) for site in ports}
    verify_probes(out / "model.xml", plan, faces)
    if read(out / "quadrature.json") != plan:
        raise ValueError("Changed port quadrature")
    return tuple(
        np.column_stack(
            [
                sum(
                    row["weight"] * fourier(out / "solver" / row["file"])
                    for row in plan[site][kind]
                )
                for site in ports
            ]
        )
        for kind in ("u", "i")
    )


def verify_job(
    out, job, mesh, width, sampling="center", fine=False, p1_only=False, control=None
):
    config = read(out / "input.json")
    if (
        sampling not in ("center", "face")
        or config.get("sampling", "center") != sampling
        or config.get("mesh_control") != control
        or config.get("p1_only", False) != p1_only
        or config.get("local_refine", False) != fine
        or config.get("mesh") != mesh
        or config.get("target_mhz") != 2441
        or config.get("span_fraction") != 0.42
        or config.get("air_wavelengths") != 0.4
        or config.get("max_steps") != 100000
        or config.get("end_criteria") != (1e-8 if sampling == "face" else 1e-6)
        or config.get("width_mm") != width
        or config.get("assembly") != ASSEMBLIES.get(job)
        or config.get("drive") != (job if job in PORTS else "J1")
        or config.get("port_ohm") != Z0
        or config.get("band_mhz") != [2402, 2480]
        or config.get("feed_model") != "raised"
        or config.get("boundary") != "PML_8"
        or config.get("er") != 4.3
        or config.get("height_mm") != 1
        or config.get("tan_delta") != 0.018
    ):
        raise ValueError("Incorrect extraction or assembly settings")
    text = (out / "run.log").read_text(encoding="utf8", errors="replace")
    match = re.findall(
        r"RunFDTD:\s+end-criteria of\s+(-?[0-9.]+)\s*dB reached after (\d+) timesteps \((-?[0-9.]+)dB\)",
        text,
        re.I,
    )
    if (
        len(match) != 1
        or "unused primitive" in text.lower()
        or max(float(match[0][0]), float(match[0][2]))
        > (-80 if sampling == "face" else -60)
    ):
        raise ValueError("Missing solver convergence")
    ports = check_model(out, job, width, p1_only)
    if control in LOCAL_DIVISIONS:
        from pi_refine import terminal_grid

        terminal_grid(read(out / "mesh.json"), control)
    dimensions = list(map(len, read(out / "mesh.json")))
    if read(out / "probe.json") != dict(
        job=job, grid=dimensions, active_ports=list(ports), reference_ohm=Z0
    ):
        raise ValueError("Invalid solver metadata")
    u, i, residual = raw(out, ports)
    if sampling == "face":
        u, i = integrate(out, ports)
    info = dict(
        end_db=float(match[0][2]),
        steps=int(match[0][1]),
        relative_fourier_error=residual,
    )
    if sampling == "face" and job in PORTS:
        from pi_faces import check_termination

        t0 = np.loadtxt(out / "solver/port_it_1", comments="%", ndmin=2)[0, 0]
        info["max_termination_error_S"] = check_termination(
            FREQ,
            u,
            i,
            read(out / "ports.json"),
            read(out / "quadrature.json"),
            job,
            2 * t0,
            Z0,
        )
    return u, i, info


def copper_signature(out, job, width):
    model = ET.parse(out / "model.xml")
    grid = model.find(".//RectilinearGrid")
    if grid is None or float(grid.get("DeltaUnit", "nan")) != 0.001:
        raise ValueError("Mesh unit mismatch")
    lines = read(out / "mesh.json")
    if len(lines) != 3:
        raise ValueError("Invalid grid")
    for name, expected in zip("XYZ", lines):
        xml = np.fromstring(grid.find(name + "Lines").text, sep=",")
        if xml.shape != (len(expected),) or not np.allclose(
            xml, expected, atol=1e-8, rtol=0
        ):
            raise ValueError("Solver mesh differs from archive")
    copper = model.findall(".//Metal")
    if len(copper) != 1 or copper[0].get("Name") != "copper":
        raise ValueError("Unexpected metal stack")
    substrate(model)
    shapes = copper[0].find("Primitives")
    if any(box.get("Priority") != "10" for box in shapes):
        raise ValueError("Wrong conductor priority")
    boxes = [coords(box) for box in shapes]
    if ASSEMBLIES.get(job, {}).get("S1") == "link":
        _, a, b = gaps(width or 0.8)["S1"]
        if not boxes or not np.allclose(boxes[-1], a + b, atol=1e-7, rtol=0):
            raise ValueError("Missing S1 link")
        boxes.pop()
    expected = bare_conductors()
    if len(boxes) != len(expected) or not np.allclose(
        boxes, expected, atol=1e-7, rtol=0
    ):
        raise ValueError("Copper does not match the reference geometry")
    return boxes


def evidence(out, expected):
    files = {
        p.relative_to(out).as_posix(): digest(p)
        for p in sorted(out.rglob("*"))
        if p.is_file() and p != out / "manifest.json"
    }
    if (
        digest(out / "manifest.json") != expected
        or read(out / "manifest.json") != files
    ):
        raise ValueError(f"Changed raw evidence for {out.name}")


def holdout(root, base, info, s, cell, traces=None):
    batch = read(root / "batch.json")
    folder = root / "holdout"
    width = info["width_mm"]
    if (
        batch["sampling"] != "face"
        or batch["mesh"] != info["mesh"]
        or batch["width_mm"] != width
        or batch.get("local_refine", False) != info["local_refine"]
        or batch.get("mesh_control") != info.get("mesh_control")
        or set(batch["runs"]) != {"holdout"}
        or read_version(folder / "run.log") != read_version(base / "J1" / "run.log")
        or digest(folder / "mesh.json") != digest(base / "J1/mesh.json")
        or copper_signature(folder, "holdout", width)
        != copper_signature(base / "J1", "J1", width)
    ):
        raise ValueError("Independent assembly must match the base model")
    evidence(folder, batch["runs"]["holdout"])
    u, i, meta = verify_job(
        folder,
        "holdout",
        batch["mesh"],
        width,
        "face",
        info["local_refine"],
        control=info.get("mesh_control"),
    )
    direct = fullwave_reflection(u, i)
    fast, agreement = checked_load(s, ideal(HOLDOUT, cell))
    if traces is not None:
        traces["holdout"] = (fast, direct)
    a, b = float(max(db(fast))), float(max(db(direct)))
    return dict(
        assembly=HOLDOUT,
        fullwave_db=b,
        circuit_db=a,
        error_db=abs(a - b),
        max_pointwise_db=float(max(abs(db(fast) - db(direct)))),
        verdict_agrees=(a <= LIMIT_DB) == (b <= LIMIT_DB),
        passed=abs(a - b) <= MAX_ERROR_DB and (a <= LIMIT_DB) == (b <= LIMIT_DB),
        batch_sha256=digest(root / "batch.json"),
        circuit_check=agreement,
        checks=meta,
    )


def load_batch(root):
    from pi_extract import valid_resolution

    batch = read(root / "batch.json")
    control = batch.get("mesh_control")
    if not valid_resolution(
        batch["mesh"],
        batch["width_mm"],
        batch.get("sampling", "center"),
        batch.get("local_refine", False),
        control,
    ):
        raise ValueError("Unsupported mesh-control batch")
    if set(batch["runs"]) != set(JOBS):
        raise ValueError("Missing drive or independent assembly")
    voltage, current, controls, checks = [], [], {}, {}
    common_copper = copper_signature(root / "J1", "J1", batch["width_mm"])
    for job in JOBS:
        out = root / job
        evidence(out, batch["runs"][job])
        if copper_signature(out, job, batch["width_mm"]) != common_copper:
            raise ValueError("Drive and independent assembly have different copper")
        u, i, checks[job] = verify_job(
            out,
            job,
            batch["mesh"],
            batch["width_mm"],
            batch.get("sampling", "center"),
            batch.get("local_refine", False),
            control=control,
        )
        if job in PORTS:
            voltage.append(u)
            current.append(i)
        else:
            controls[job] = fullwave_reflection(u, i)
    if len({read_version(root / j / "run.log") for j in JOBS}) != 1:
        raise ValueError("Mixed solver versions")
    if len({digest(root / j / "mesh.json") for j in JOBS}) != 1:
        raise ValueError("Mesh mismatch")
    s, cond = scattering(np.stack(voltage, axis=2), np.stack(current, axis=2))
    return (
        s,
        controls,
        dict(
            sampling=batch.get("sampling", "center"),
            local_refine=batch.get("local_refine", False),
            mesh=batch["mesh"],
            width_mm=batch["width_mm"],
            grid=list(map(len, read(root / "J1/mesh.json"))),
            max_condition=cond,
            batch_sha256=digest(root / "batch.json"),
            mesh_sha256=digest(root / "J1/mesh.json"),
            checks=checks,
            **({"mesh_control": control} if control else {}),
        ),
    )


def touchstone(path, s):
    import skrf as rf

    with path.open("x", encoding="ascii", newline="\n") as fh:
        print("! 23 mm pi fixture. Floating P1, S1 and P2. Ports: J1 P1 S1 P2", file=fh)
        print("# Hz S RI R 50", file=fh)
        for hz, block in zip(FREQ, s):
            for j, row in enumerate(block):
                print(
                    int(hz) if j == 0 else " " * 10,
                    *(v for z in row for v in (z.real, z.imag)),
                    file=fh,
                )
    data = rf.Network()
    data.read_touchstone(str(path))
    if (
        not np.array_equal(data.f, FREQ)
        or not np.all(data.z0 == Z0)
        or not np.allclose(data.s, s, atol=1e-12, rtol=0)
    ):
        raise ValueError("Touchstone round trip failed")


def media(root):
    from pi_faces import dielectric

    faces = read(root / "J1/ports.json")
    plan = read(root / "J1/quadrature.json")
    return {name: dielectric(faces[name], plan[name]) for name in PORTS}


def center_check(root):
    """Hold grid, excitation and termination constant. Change only probe integration."""
    voltage, current, _ = zip(*(raw(root / k, PORTS) for k in PORTS))
    s, condition = scattering(np.stack(voltage, axis=2), np.stack(current, axis=2))
    return dict(quality=quality(s), max_condition=condition)


def read_version(log):
    m = re.search(
        r"openEMS .*?-- version v([.\d]+)",
        log.read_text(encoding="utf8", errors="replace"),
    )
    return m[1] if m else "unknown"


def review(root, out, part=None, independent=None):
    import skrf as rf

    out.mkdir(parents=True)
    s, controls, info = load_batch(root)
    cell = media(root) if info["sampling"] == "face" else None
    fast, checks = {}, {}
    for name, state in STATES.items():
        fast[name], checks[name] = checked_load(s, ideal(state, cell))
    report = compare(s, fast, controls)
    if cell:
        report["same_grid_center"] = center_check(root)
        # Preserve the ideal-open result as an explicit sensitivity control.
        raw_open = {k: checked_load(s, ideal(v))[0] for k, v in STATES.items()}
        report["ideal_open_control"] = compare(s, raw_open, controls)
    report["cell"] = cell
    report["gates"]["sheet"] = (
        info["sampling"] == "face" and 0.6 <= info["width_mm"] <= 0.8
    )
    traces = {k: (fast[k], controls[k]) for k in STATES}
    if independent is not None:
        report["holdout"] = holdout(independent, root, info, s, cell, traces)
        report["gates"]["holdout"] = report["holdout"]["passed"]
    if not all(report["gates"].values()):
        report["method"] = "per_assembly_fullwave"
    report.update(
        info,
        kind="simulation",
        scikit_rf=rf.__version__,
        circuit_check=checks,
        ports=PORTS,
        reference_ohm=Z0,
        points=len(FREQ),
        band_mhz=[2402, 2480],
        measured=False,
        assembly_states=STATES,
        openems=read_version(root / "J1" / "run.log"),
    )
    with (out / "comparison.csv").open("x", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(
            [
                "case",
                "MHz",
                "circuit_dB",
                "fullwave_dB",
                "circuit_re",
                "circuit_im",
                "fullwave_re",
                "fullwave_im",
            ]
        )
        for job, (x, y) in traces.items():
            writer.writerows(
                zip(
                    [job] * len(x),
                    FREQ / 1e6,
                    db(x),
                    db(y),
                    x.real,
                    x.imag,
                    y.real,
                    y.imag,
                )
            )
    with (out / "quality.csv").open("x", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["MHz", "max_reciprocity_error", "max_singular_value"])
        writer.writerows(
            zip(
                FREQ / 1e6,
                abs(s - s.swapaxes(1, 2)).max((1, 2)),
                np.linalg.svd(s, compute_uv=False)[:, 0],
            )
        )
    touchstone(out / "fixture.s4p", s)
    report["s4p_sha256"] = digest(out / "fixture.s4p")
    report["comparison_sha256"] = digest(out / "comparison.csv")
    report["quality_sha256"] = digest(out / "quality.csv")
    if part is not None:
        if report["method"] == "circuit" and independent is not None:
            from pi_part import predict

            report["component"] = predict(part, s, report)
        else:
            report["component"] = dict(
                kind="blocked",
                reason="provide four passing comparisons and the independent holdout",
            )
            notice(
                "No component prediction. Verify the four assemblies and independent holdout."
            )
    save(out / "review.json", report)
    if report["method"] != "circuit":
        notice("Circuit screening rejected. Use the independent fullwave results.")
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("batch", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--s2p", type=Path, help="Reviewed local Murata S1 model")
    ap.add_argument(
        "--holdout", type=Path, help="Extra independent three-capacitor batch"
    )
    args = ap.parse_args()
    with outcome(args.output):
        print(review(args.batch, args.output, args.s2p, args.holdout)["method"])
