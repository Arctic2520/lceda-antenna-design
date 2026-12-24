"""Rectangular probe-fed patch. Units mm and Hz. Idealized lumped feed."""

import csv
import math
import os
from pathlib import Path

if os.name == "nt":
    base = Path(os.environ["LOCALAPPDATA"]) / "CodexAntenna/ems/openEMS"
    if base.is_dir() or "OPENEMS_INSTALL_PATH" in os.environ:
        os.environ.setdefault("OPENEMS_INSTALL_PATH", str(base))
        dll = os.add_dll_directory(os.environ["OPENEMS_INSTALL_PATH"])
import numpy as np
from CSXCAD import ContinuousStructure
from openEMS import openEMS


def decay(p):
    value = p.get("end_criteria", 1e-4)
    if not 0 < value <= 1e-4:
        raise ValueError("Invalid end criterion")
    return value


def setup(fd, p):
    name = p.get("boundary", "MUR")
    if name not in ("MUR", "PML_8"):
        raise ValueError("Unsupported boundary")
    fd.SetBoundaryCond([name] * 6)


def material(cs, p, label):
    kind = p.get("copper_model", "pec")
    if kind == "sheet":
        return cs.AddConductingSheet(label, conductivity=5.8e7, thickness=35e-6)
    if kind != "pec":
        raise ValueError("Invalid copper model")
    return cs.AddMetal(label)


def solve(p, path):
    from screening import validate_patch

    validate_patch(p)
    b, d = p["board_mm"]
    x, y = p["length_mm"], p["width_mm"]
    edge, h = p["ground_margin_mm"], p["height_mm"]
    feed = p["feed_x_mm"]
    er, loss = p["er"], p["tan_delta"]
    f0 = p["target_mhz"] * 1e6
    z0 = p["port_ohm"]
    delta = p["span_fraction"]
    if not (
        er >= 1
        and 0 <= loss < 1
        and z0 > 0
        and 0 < delta < 0.8
        and p["mesh"] >= 12
        and p["z_cells"] >= 2
    ):
        raise ValueError("Invalid patch, feed, substrate or mesh")
    fd = openEMS(NrTS=40000, EndCriteria=decay(p))
    fd.SetGaussExcite(f0, delta * f0)
    setup(fd, p)
    cs = ContinuousStructure()
    fd.SetCSX(cs)
    grid = cs.GetGrid()
    grid.SetDeltaUnit(0.001)
    air = 299792458e3 / f0 * 0.55
    step = 299792458e3 / (f0 * (1 + delta)) / p["mesh"]
    for axis, size in [("x", b), ("y", d)]:
        grid.AddLine(axis, [-size / 2 - air, size / 2 + air])
    grid.AddLine("z", [-air, h + air])
    grid.AddLine("z", np.linspace(0, h, p["z_cells"] + 1))
    mat = cs.AddMaterial(
        "dielectric", epsilon=er, kappa=loss * 2 * math.pi * f0 * 8.8541878128e-12 * er
    )
    mat.AddBox(start=[-b / 2, -d / 2, 0], stop=[b / 2, d / 2, h], priority=0)
    for label, w, length_y, z in [
        ("patch", x, y, h),
        ("ground", b - 2 * edge, d - 2 * edge, 0),
    ]:
        metal = material(cs, p, label)
        metal.AddBox(
            start=[-w / 2, -length_y / 2, z], stop=[w / 2, length_y / 2, z], priority=10
        )
        if z:
            fd.AddEdges2Grid(dirs="xy", properties=metal, metal_edge_res=step / 2)
        else:
            fd.AddEdges2Grid(dirs="xy", properties=metal)
    port = fd.AddLumpedPort(
        1, z0, [feed, 0, 0], [feed, 0, h], "z", 1.0, priority=5, edges2grid="xy"
    )
    geom = dict(
        board_mm=[b, d],
        fills=[
            [1, "ANT", (b - x) / 2, (d - y) / 2, x, y],
            [2, "GND", edge, edge, b - 2 * edge, d - 2 * edge],
        ],
        port_mm=[b / 2 + feed, d / 2],
    )
    return finish(p, path, fd, cs, grid, step, port, geom, [0, 0, h * 0.0005])


def run_fdtd(p, path, fd, cs, grid, step, before_run=None):
    """Smooth, extend the exterior PML, save and run one independent model."""
    nf = None
    grid.SmoothMeshLines("all", step, 1.4)
    if p.get("boundary") == "PML_8":
        # Extend the smoothed domain outwards. Preserve all interior mesh lines.
        for axis in range(3):
            lines = grid.GetLines(axis)
            for edge, dx in (
                (lines[0], lines[0] - lines[1]),
                (lines[-1], lines[-1] - lines[-2]),
            ):
                grid.AddLine(axis, edge + dx * np.arange(1, 9))
    dims = [len(grid.GetLines(i)) for i in range(3)]
    if math.prod(dims) > 5000000:
        raise ValueError(f"Review grid before running: {dims}")
    if before_run is not None:
        before_run(cs, grid)
    if p.get("far_field"):
        nf = fd.CreateNF2FFBox()
    path = path.resolve()
    cs.Write2XML(str(path / "model.xml"))
    folder = str(path / "solver")
    # Some Windows openEMS builds change the process working directory.
    original = Path.cwd()
    try:
        fd.Run(folder, cleanup=False, numThreads=4)
    finally:
        os.chdir(original)
    return folder, dims, nf


def finish(p, path, fd, cs, grid, step, port, geom, center):
    f0, delta = p["target_mhz"] * 1e6, p["span_fraction"]
    folder, dims, nf = run_fdtd(p, path, fd, cs, grid, step)
    band = p.get("band_mhz", [p["target_mhz"]] * 2)
    if not f0 * (1 - delta) <= band[0] * 1e6 <= band[1] * 1e6 <= f0 * (1 + delta):
        raise ValueError("Band outside sweep")
    fm = np.unique(
        np.round(
            np.r_[
                np.linspace(f0 * (1 - delta) / 1e6, f0 * (1 + delta) / 1e6, 401),
                np.linspace(*band, 81),
                f0 / 1e6,
            ],
            8,
        )
    )
    f = fm * 1e6
    j = int(np.argmin(abs(f - f0)))
    port.CalcPort(folder, f)
    gamma = port.uf_ref / port.uf_inc
    s = 20 * np.log10(np.maximum(np.abs(gamma), 1e-12))
    zin = port.uf_tot / port.if_tot
    if not (np.isfinite(s).all() and np.isfinite(zin).all()):
        raise ValueError("Non-finite results")
    with (path / "sweep.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["MHz", "S11_dB", "R_ohm", "X_ohm"])
        writer.writerows(zip(f / 1e6, s, zin.real, zin.imag))
    with (path / "antenna.s1p").open("w") as ts:
        print("# MHz S RI R", p["port_ohm"], file=ts)
        for v, c in zip(fm, gamma):
            print(v, c.real, c.imag, file=ts)
    k = int(np.argmin(s))
    mask = (fm >= band[0] - 1e-7) & (fm <= band[1] + 1e-7)
    if not mask.any():
        raise ValueError("Insufficient sweep resolution")
    r = dict(
        min_mhz=f[k] / 1e6,
        min_db=s[k],
        edge_min=k in [0, len(f) - 1],
        target_db=s[j],
        target_R=zin[j].real,
        target_X=zin[j].imag,
        grid=dims,
        band_edges_db=[float(s[mask][0]), float(s[mask][-1])],
        score=float(max(s[mask])),
    )
    if p.get("far_field"):
        theta = np.arange(-180.0, 181.0, 2.0)
        ff = nf.CalcNF2FF(folder, f0, theta, [0.0, 90.0], center=center)
        E = np.abs(ff.E_norm[0])
        np.savetxt(
            path / "pattern.csv",
            np.column_stack([theta, 20 * np.log10(np.maximum(E / E.max(), 1e-10))]),
            delimiter=",",
            header="theta_deg,phi0_relative_dB,phi90_relative_dB",
        )
        r["directivity_dBi"] = float(10 * np.log10(ff.Dmax[0]))
        if p.get("copper_model") == "sheet":
            accepted = float(0.5 * np.real(port.uf_tot[j] * np.conj(port.if_tot[j])))
            radiated = float(ff.Prad[0])
            if not 0 < radiated <= accepted:
                raise ValueError("Inconsistent far-field power")
            r.update(
                radiation_efficiency=radiated / accepted,
                total_efficiency=float(radiated / accepted * (1 - abs(gamma[j]) ** 2)),
                efficiency_mhz=p["target_mhz"],
                accepted_W=accepted,
                radiated_W=radiated,
            )
    if "total_efficiency" not in r:
        r.update(
            radiation_efficiency=None,
            total_efficiency=None,
            efficiency_note="Requires sheet copper and far_field",
        )
    return r, geom
