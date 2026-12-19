"""Single open series winding, mm and MHz. No capacitance extraction."""

import csv
import math
import os
import shutil
import subprocess
from pathlib import Path


def spiral(p):
    x, y = p["board_mm"]
    w, g, n = p["trace_mm"], p["gap_mm"], p["turns"]
    m = p["margin_mm"] + w / 2
    t = w + g
    if not (
        min(w, g) > 0
        and m >= w / 2
        and type(n) is int
        and 1 <= n <= 40
        and min(x, y) > 2 * (m + n * t)
    ):
        raise ValueError("Winding does not fit or invalid dimensions")
    points = [[m, m, 0]]
    for i in range(n):
        a = m + i * t
        points.extend([[x - a, a, 0], [x - a, y - a, 0], [a, y - a, 0], [a, a + t, 0]])
    return points, [w] * (len(points) - 1)


def solve(p, path):
    if "path_mm" in p:
        pts, widths = p["path_mm"], p["widths_mm"]
    else:
        pts, widths = spiral(p)
    if (
        len(pts) != len(widths) + 1
        or len(pts) < 3
        or len(set(map(tuple, pts))) != len(pts)
    ):
        raise ValueError("Need unique series nodes and one width per segment")
    freq = p["target_mhz"] * 1e6
    copper = p["copper_um"] * 0.001
    cap = p["chip_pf"] + p.get("added_pf", 0)
    stray = p["stray_pf"]
    if (
        min(freq, copper, cap, min(widths), p["height_mm"]) <= 0
        or min(stray) < 0
        or p.get("added_pf", 0) < 0
    ):
        raise ValueError("Invalid winding/material/capacitance")
    exe = (
        os.getenv("FASTHENRY")
        or shutil.which("fasthenry")
        or str(Path(os.getenv("LOCALAPPDATA", "")) / "CodexAntenna/fasthenry.exe")
    )
    lines = []
    vias = []
    for a, b, w in zip(pts, pts[1:], widths):
        if any(z not in (0, -p["height_mm"]) for z in (a[2], b[2])):
            raise ValueError("Bad z")
        if a[2] == b[2]:
            lines.append(["ANT", 1 if a[2] == 0 else 2, *a[:2], *b[:2], w])
        else:
            if a[:2] != b[:2]:
                raise ValueError("Slanted via")
            vias.append(["ANT", *a[:2], p["hole_mm"], p["via_mm"]])
    hist = []
    for nw, nh in p["meshes"]:
        if not (
            type(nw) is int
            and type(nh) is int
            and min(nw, nh) > 0
            and (len(pts) - 1) * nw * nh <= 2500
        ):
            raise ValueError("Review filament count before dense LU")
        work = path / f"mesh-{nw}-{nh}"
        work.mkdir()
        s = ["* Single antenna path", ".units mm", ".default sigma=58000"]
        for i, (x, y, z) in enumerate(pts):
            s.append(f"N{i} x={x:.8f} y={y:.8f} z={z:.8f}")
            if i:
                w = widths[i - 1]
                wh = (
                    f"w={w} h={w} wx=1 wy=0 wz=0 nwinc=3 nhinc=3"
                    if z != pts[i - 1][2]
                    else f"w={w} h={copper} nwinc={nw} nhinc={nh} rw=1.5 rh=1.5"
                )
                s.append(f"E{i} N{i - 1} N{i} " + wh)
        s.extend(
            [f".external N0 N{i}", f".freq fmin={freq} fmax={freq} ndec=1", ".end"]
        )
        (work / "coil.inp").write_text("\n".join(s) + "\n", encoding="ascii")
        with (work / "solver.log").open("wb") as log:
            subprocess.run(
                [exe, "coil.inp", "-s", "ludecomp", "-m", "direct"],
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=work,
                timeout=480,
                check=True,
            )
        mat = (work / "Zc.mat").read_text()
        r, x = mat.strip().splitlines()[-1].split()
        L = float(x.rstrip("j")) / (2 * math.pi * freq)
        if not (0 < L < 1 and 0 < float(r) < 1e8):
            raise ValueError("Bad impedance")
        hist.append(dict(mesh=[nw, nh], uH=L * 1e6, ohm=float(r)))

    def drift(k):
        return abs(hist[-1][k] / hist[-2][k] - 1) * 100 if len(hist) > 1 else None

    def f(c):
        return 1 / (2 * math.pi * math.sqrt(L * (cap + c) * 1e-12)) * 1e-6

    with (path / "sweep.csv").open("w", newline="") as file:
        out = csv.writer(file)
        out.writerow(["stray_pF", "total_pF", "resonance_MHz"])
        for c in stray:
            out.writerow([c, cap + c, f(c)])
    return dict(
        history=hist,
        L_change_pct=drift("uH"),
        R_change_pct=drift("ohm"),
        needed_total_pf=1e12 / L / (2 * math.pi * freq) ** 2,
        frequencies_mhz=list(map(f, stray)),
        score=max(abs(f(c) - freq * 1e-6) for c in stray),
    ), dict(board_mm=p["board_mm"], lines=lines, vias=vias)
