"""Planar RF solver. Runs one case per process."""

from patch import material, setup, decay
from patch import ContinuousStructure, finish, math, np, openEMS
from planar import geometry, cover


def solve(p, path):
    g = geometry(p)
    b, d = g["board_mm"]
    h = p["height_mm"]
    er = p["er"]
    loss = p["tan_delta"]
    f0 = p["target_mhz"] * 1e6
    span = p["span_fraction"]
    detail = p.get("subdivisions", 1)
    if not (
        0 < h < min(b, d)
        and er >= 1
        and 0 <= loss < 1
        and f0 > 0
        and p["port_ohm"] > 0
        and 0 < span < 0.8
        and 12 <= p["mesh"] <= 160
        and type(p["z_cells"]) is int
        and 2 <= p["z_cells"] <= 20
        and type(detail) is int
        and 0.25 <= p.get("air_wavelengths", 0.45) <= 2
        and detail in (1, 2, 3, 4)
    ):
        raise ValueError("Invalid material, frequency, mesh or port")
    fd = openEMS(NrTS=60000, EndCriteria=decay(p))
    fd.SetGaussExcite(f0, span * f0)
    setup(fd, p)
    cs = ContinuousStructure()
    fd.SetCSX(cs)
    grid = cs.GetGrid()
    grid.SetDeltaUnit(0.001)
    air = 299792458e3 / f0 * p.get("air_wavelengths", 0.45)
    step = 299792458e3 / f0 / (1 + span) / p["mesh"]
    slab = cs.AddMaterial(
        "board", epsilon=er, kappa=loss * 2 * math.pi * f0 * 8.8541878128e-12 * er
    )
    slab.AddBox(start=[0, 0, -h], stop=[b, d, 0], priority=0)
    metal = material(cs, p, "copper")
    axes = [{0.0, b}, {0.0, d}]
    for layer, _, x, y, w, length_y in g["fills"] + p.get("existing_copper", []):
        if layer not in (1, 2) or not (
            0 <= x < x + w <= b + 1e-6 and 0 <= y < y + length_y <= d + 1e-6
        ):
            raise ValueError("Invalid simulated copper")
        z = 0 if layer == 1 else -h
        metal.AddBox(start=[x, y, z], stop=[x + w, y + length_y, z], priority=10)
        for k, (pos, length) in enumerate(((x, w), (y, length_y))):
            divisions = detail if length <= p["trace_mm"] + 1e-6 else 1
            axes[k].update(
                round(v, 7) for v in np.linspace(pos, pos + length, divisions + 1)
            )
    direction, start, stop = g["port"]
    i = "xy".index(direction)
    axes[i].update(round(v, 7) for v in np.linspace(start[i], stop[i], detail + 1))
    for k, size in enumerate((b, d)):
        points = sorted(axes[k])
        if min(np.diff(points)) < 0.075 - 1e-8:
            raise ValueError("Tiny grid interval, align geometry")
        grid.AddLine(k, [-air, *points, size + air])
    zlines = [-h - air, *np.linspace(-h, 0, p["z_cells"] + 1)]
    top = 0
    if "cover" in p:
        gap, thickness, dk = cover(p)
        top = gap + thickness
        shell = cs.AddMaterial("cover", epsilon=dk)
        shell.AddBox(start=[0, 0, gap], stop=[b, d, top], priority=0)
        zlines.extend(np.linspace(gap, top, 3))
    grid.AddLine(2, [*zlines, top + air])
    port = fd.AddLumpedPort(1, p["port_ohm"], start, stop, direction, 1.0, priority=5)
    return finish(p, path, fd, cs, grid, step, port, g, [b / 2000, d / 2000, -h / 2000])
