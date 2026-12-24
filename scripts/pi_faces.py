"""Distributed voltage and current probes on a rectilinear openEMS lumped port."""

from itertools import product
from math import prod

import numpy as np


def probes(lines, site, face):
    """Integrate parallel voltage paths by dual area, serial current planes by length."""
    direction, a, b = face
    n = "xyz".index(direction)
    axes = [np.asarray(v, dtype=float) for v in lines]
    indices = []
    for j, x in enumerate(axes):
        if not np.isfinite(x).all() or not (np.diff(x) > 0).all():
            raise ValueError("Nonmonotonic grid")
        lo, hi = [int(np.argmin(abs(x - v))) for v in (a[j], b[j])]
        if not (
            0 < lo <= hi < len(x) - 1
            and abs(x[lo] - a[j]) < 1e-7
            and abs(x[hi] - b[j]) < 1e-7
        ):
            raise ValueError("Terminal not aligned to grid")
        indices.append(range(lo, hi + 1))
    if len(indices[n]) < 2:
        raise ValueError("Port has no length")
    other = [j for j in range(3) if j != n]
    groups = {"u": [], "i": []}
    for t, pair in enumerate(product(*(indices[j] for j in other))):
        p, q = list(a), list(b)
        for j, k in zip(other, pair):
            p[j] = q[j] = float(axes[j][k])
        area = prod(
            float(axes[j][k + 1] - axes[j][k - 1]) * 0.5 for j, k in zip(other, pair)
        )
        groups["u"].append(dict(file=f"face_{site}_u_{t}", a=p, b=q, weight=area))
    for t, k in enumerate(indices[n][:-1]):
        p, q = list(a), list(b)
        p[n] = q[n] = float(axes[n][k] + axes[n][k + 1]) / 2
        for j in other:
            lo, hi = indices[j][0], indices[j][-1]
            p[j] = float(axes[j][lo - 1] + axes[j][lo]) / 2
            q[j] = float(axes[j][hi] + axes[j][hi + 1]) / 2
        length = float(axes[n][k + 1] - axes[n][k])
        groups["i"].append(dict(file=f"face_{site}_i_{t}", a=p, b=q, weight=length))
    for group in groups.values():
        scale = sum(v["weight"] for v in group)
        for v in group:
            v["weight"] /= scale
    return groups


def install(cs, grid, faces):
    lines = [grid.GetLines(i) for i in range(3)]
    result = {}
    for site, face in faces.items():
        groups = probes(lines, site, face)
        for kind, rows in groups.items():
            options = (
                dict(p_type=0, weight=-1)
                if kind == "u"
                else dict(p_type=1, weight=1, norm_dir="xyz".index(face[0]))
            )
            for row in rows:
                cs.AddProbe(row["file"], **options).AddBox(row["a"], row["b"])
        result[site] = groups
    return result


def dielectric(face, plan, er=4.3, tan_delta=0.018):
    """Parallel-plate part of the Yee edges inside one integration contour.

    Do not add fringe terms. They are already in the full-wave model.
    """
    direction, a, b = face
    n = "xyz".index(direction)
    span = b[n] - a[n]
    lo, hi = plan["i"][0]["a"], plan["i"][0]["b"]
    if n == 2:  # J1 is beneath the substrate and surrounded by air.
        air = (hi[0] - lo[0]) * (hi[1] - lo[1])
        board = 0
    else:
        width = hi[1 - n] - lo[1 - n]
        air = width * (-1 - lo[2])
        board = width * (hi[2] + 1)
    if air <= 0 or board < 0 or span <= 0:
        raise ValueError("Expected bottom-layer terminals")
    epsilon = 8.8541878128e-12
    cap = epsilon * (air + er * board) / span * 1e-3
    conductance = 2 * np.pi * 2441e6 * epsilon * er * tan_delta * board / span * 1e-3
    return dict(cell_fF=cap * 1e15, cell_uS=conductance * 1e6)


def check_termination(frequency, voltage, current, faces, plan, drive, dt, z0):
    """Independent closure of non-driven port currents at their Yee time offsets."""
    if not 0 < dt < 1e-12:
        raise ValueError("Invalid staggered probe times")
    phase = np.pi * frequency * dt
    errors = []
    for j, (site, face) in enumerate(faces.items()):
        if site == drive:
            continue
        cap = dielectric(face, plan[site])["cell_fF"] * 1e-15
        admittance = np.cos(phase) / z0 + 2j * np.sin(phase) * cap / dt
        v = voltage[:, j]
        errors.append(max(abs(current[:, j] + admittance * v)) / max(abs(v)))
    error = float(max(errors))
    if not error < 1e-6:
        raise ValueError(
            "Probe quadrature disagrees with the known passive termination"
        )
    return error
