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


def solve(p, path):
    b, d = p["board_mm"]
    x, y = p["length_mm"], p["width_mm"]
    edge, h = p["ground_margin_mm"], p["height_mm"]
    feed = p["feed_x_mm"]
    er, loss = p["er"], p["tan_delta"]
    f0 = p["target_mhz"] * 1e6
    z0 = p["port_ohm"]
    delta = p["span_fraction"]
    if not (
        0 < x < b - 2 * edge
        and 0 < y < d - 2 * edge
        and edge >= 0
        and 0 < h < min(x, y)
        and abs(feed) + 0.5 <= x / 2
        and y >= 1
        and er >= 1
        and 0 <= loss < 1
        and z0 > 0
        and 0 < delta < 0.8
        and p["mesh"] >= 12
        and p["z_cells"] >= 2
    ):
        raise ValueError("Invalid patch, feed, substrate or mesh")
    fd = openEMS(NrTS=40000, EndCriteria=1e-4)
    fd.SetGaussExcite(f0, delta * f0)
    fd.SetBoundaryCond(["MUR"] * 6)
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
        metal = cs.AddMetal(label)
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


def finish(p, path, fd, cs, grid, step, port, geom, center):
    f0, delta = p["target_mhz"] * 1e6, p["span_fraction"]
    grid.SmoothMeshLines("all", step, 1.4)
    dims = [len(grid.GetLines(i)) for i in range(3)]
    if math.prod(dims) > 5000000:
        raise ValueError(f"Review grid before running: {dims}")
    if p.get("far_field"):
        nf = fd.CreateNF2FFBox()
    path = path.resolve()
    cs.Write2XML(str(path / "model.xml"))
    folder = str(path / "solver")
    fd.Run(folder, cleanup=False, numThreads=4)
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
    return r, geom
