"""Independent approximations of two application-note radiators, not vendor PCB files."""

import math
import sys
import subprocess
from screening import converged
from pathlib import Path
import argparse
from antenna import save


def layout(name):
    if name == "AN043":
        # SWRA117D p4 Fig 3. W2=0.5, L2=2.7, L5=2.0.
        bars = [(0.5, 0.3, 5, 0.5), (0.5, 0.8, 0.9, 4.9), (2.8, 0.8, 0.5, 4.9)]
        for x in [5, 9.7]:
            bars.extend(
                [
                    (x, 0.8, 0.5, 2.64),
                    (x, 2.94, 2.5, 0.5),
                    (x + 2.5, 0.3, 0.5, 3.14),
                    (x + 3, 0.3, 2.2, 0.5),
                ]
            )
        bars.append((14.4, 0.8, 0.5, 3.94))
        return (15.2, 45, 5.2), bars, (0.95, 5.45), (2.8, 5.2, 0.5)
    if name != "DN007":
        raise ValueError(name)
    # SWRU120D p2 Fig 1-1. Approximate diagonal feed transition by two steps.
    bars = [
        (0, 0, 25.58, 1.21),
        (0, 1.21, 9.18, 1),
        (0, 2.21, 2.18, 3.96),
        (0, 4.88, 10.18, 1.29),
        (7.98, 2.21, 1.2, 0.8),
        (6.98, 3.01, 3.2, 1.21),
        (10.18, 3.8, 0.45, 0.46),
        (10.60, 4.02, 0.46, 3.39),
        (10.18, 4.12, 0.72, 0.35),
        (6.9, 6.17, 1.3, 0.74),
        (9, 6.17, 1.18, 0.74),
    ]
    return (
        (29, 45, 6.91),
        [(x + 1.7, y + 0.61, w, h) for x, y, w, h in bars],
        None,
        (12.30, 7.52, 0.46),
    )


def transition_layout():
    """SWRU120D Fig. 1-1. Keep L8 clear and extend W2 to the port plane."""
    _, bars, _, _ = layout("DN007")
    # H1 is measured from the underside of W1. The reference edge is
    # H9 + W1 + H1. H2 ends at this edge, not 0.61 mm before it.
    edge = 0.61 + 1.21 + 5.70
    x = 1.70 + 10.18 + 0.45
    # Replace the three transition rectangles, preserving the left return.
    transition = [
        (11.88, 4.21, 0.23, 0.62),
        (12.11, 4.44, 0.22, 0.62),
        (x, 4.67, 0.46, edge + 0.46 - 4.67),
    ]
    return (29, 45, edge), bars[:6] + transition + bars[-2:], None, (x, edge, 0.46)


def mesh_lines(values, anchors):
    # Protect both port faces even if adjacent artwork is closer than the grid limit.
    lines = []
    for val in sorted(set(values) | set(anchors)):
        if not lines or val - lines[-1] > 0.115:
            lines.append(val)
        elif val in anchors:
            if lines[-1] in anchors:
                raise ValueError("Port is narrower than the supported mesh")
            lines[-1] = val
    return lines


VARIANTS = ("DN007-feed", "DN007-wide", "DN007-stack", "DN007-ear")


CHECKS = {"baseline": (3.3, 50), "mesh": (2.8, 50), "air": (3.3, 60)}


def solve(name, out, check="baseline"):
    out = out.resolve()
    step, air = CHECKS[check]
    if check != "baseline" and name != "DN007-ear":
        raise ValueError("Sensitivity checks are defined only for DN007-ear")
    from patch import openEMS, ContinuousStructure, np, finish, setup

    if not out.is_dir() or any(p.name != "run.log" for p in out.iterdir()):
        raise ValueError("Expected an unused worker directory")
    p = dict(
        target_mhz=2441,
        span_fraction=0.42,
        band_mhz=[2402, 2480],
        port_ohm=50,
        boundary="PML_8",
        er=4.3,
        height_mm=1,
        tan_delta=0.018,
    )
    revised = name in VARIANTS
    (w, d, edge), bars, via, (x, y, a) = (
        transition_layout() if revised else layout(name)
    )
    if revised:
        p.update(
            model=name, transition="stepped", ground_start=edge, feed_origin=[x, y]
        )
    stacked = name in VARIANTS[2:]
    if name in VARIANTS[1:]:
        w, d = 46.2, 90.6
    if stacked:
        p.update(
            er=4.5,
            height_mm=0.982,
            dielectric_mm=[0.321, 0.340, 0.321],
            planes="Ideal L2 ground, isolated L3 sheet and L4 ground",
            notch_mm=[28.5, 7.6] if name == "DN007-ear" else None,
        )
    h = p["height_mm"]
    ref = -p["dielectric_mm"][0] if stacked else -h
    p.update(
        check=check,
        max_step_mm=step,
        air_mm=air,
        max_steps=90000 if check == "baseline" else 130000,
    )
    fd = openEMS(NrTS=p["max_steps"], EndCriteria=1e-4)
    fd.SetGaussExcite(p["target_mhz"] * 1e6, p["target_mhz"] * 1e6 * p["span_fraction"])
    setup(fd, p)
    cs = ContinuousStructure()
    fd.SetCSX(cs)
    grid = cs.GetGrid()
    grid.SetDeltaUnit(0.001)
    axes = [{0, w}, {0, d, edge}]
    board = cs.AddMaterial(
        "board",
        epsilon=p["er"],
        kappa=p["tan_delta"]
        * 2
        * math.pi
        * p["target_mhz"]
        * 1e6
        * 8.8541878128e-12
        * p["er"],
    )
    if name == "DN007-ear":
        cut, depth = p["notch_mm"]
        axes[0].add(cut)
        axes[1].add(depth)
        board.AddBox(start=[0, 0, -h], stop=[cut, d, 0])
        board.AddBox(start=[cut, depth, -h], stop=[w, d, 0])
    else:
        board.AddBox(start=[0, 0, -h], stop=[w, d, 0])
    cu = cs.AddMetal("copper")
    # Use the same plane boundary in both stack variants to isolate dielectric removal.
    ground_edge = 7.75 if stacked else edge
    axes[1].add(ground_edge)
    for z in [-h, ref - p["dielectric_mm"][1], ref] if stacked else [-h]:
        cu.AddBox(start=[0, ground_edge, z], stop=[w, d, z], priority=10)
    if stacked:
        y = ground_edge
        p["feed_origin"] = [x, y]
        p["ground_start"] = ground_edge
        # Extend the feed across the complete port face.
        bars[8] = (x, bars[8][1], a, y + 0.46 - bars[8][1])
    axes[0].update([x, x + a])
    port_depth = 0.46 if revised else 0.4
    axes[1].update([y, y + port_depth])
    if via:
        axes[0].update((0.75, 1.15))
        axes[1].add(5.45)
        u, v = via
        cu.AddBox(
            start=[u - 0.2, v - 0.2, ref], stop=[u + 0.2, v + 0.2, 0], priority=10
        )
    elif revised:
        right = x + a + 0.90
        axes[0].update([11.88, right, right + 0.60])
        axes[1].add(ground_edge + 1.0)
        for start, end in ((0, 11.88), (right, w)):
            cu.AddBox(
                start=[start, edge if start == 0 else ground_edge, 0],
                stop=[end, d, 0],
                priority=10,
            )
        for start, end in ((9, 11.88), (right, right + 0.6)):
            cu.AddBox(
                start=[start, ground_edge, ref],
                stop=[end, ground_edge + 1, 0],
                priority=10,
            )
    else:
        axes[0].update([11.88, 12.95, 13.5])
        axes[1].add(edge + 0.61)
        cu.AddBox(start=[0, edge + 0.61, 0], stop=[11.88, d, 0], priority=10)
        cu.AddBox(start=[12.95, edge + 0.61, 0], stop=[w, d, 0], priority=10)
        cu.AddBox(
            start=[9, edge + 0.61, ref], stop=[11.88, ground_edge + 1, 0], priority=10
        )
        cu.AddBox(
            start=[12.95, edge + 0.61, ref],
            stop=[13.5, ground_edge + 1, 0],
            priority=10,
        )
    for u, v, b, c in bars:
        cu.AddBox(start=[u, v, 0], stop=[u + b, v + c, 0], priority=10)
        axes[0].update([u, u + b])
        axes[1].update([v, v + c])
    for i, dim in enumerate((w, d)):
        anchors = ({x, x + a}, {y, y + port_depth})[i]
        lines = mesh_lines(axes[i], anchors)
        grid.AddLine(i, [-air, *lines, dim + air])
    zs = (
        np.linspace(-h, 0, 5)
        if not stacked
        else [-h, ref - 0.340, ref - 0.170, ref, ref / 2, 0]
    )
    grid.AddLine(2, [-air - h, *zs, air])
    port = fd.AddLumpedPort(
        1, 50, [x, y, ref], [x + a, y + port_depth, 0], "z", 1.0, priority=5
    )
    save(out / "input.json", dict(p, board_mm=[w, d], bars=bars))
    r, _ = finish(p, out, fd, cs, grid, step, port, {}, [w / 2000, d / 2000, -h / 2000])
    save(out / "candidate.json", r)


def run(name, out, check="baseline"):
    out = out.absolute()
    out.mkdir(parents=True)
    with (out / "run.log").open("wb") as log:
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(Path(__file__).resolve()),
                name,
                str(out),
                "--worker",
                "--check",
                check,
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=2400,
        )
    trace = (out / "run.log").read_text(encoding="utf8", errors="replace")
    if proc.returncode or not converged(trace) or "Unused primitive" in trace:
        raise RuntimeError("Unverified reference run. Inspect run.log before use.")
    (out / "candidate.json").rename(out / "result.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("design", choices=["AN043", "DN007", *VARIANTS])
    ap.add_argument("out", type=Path)
    ap.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--check", choices=list(CHECKS), default="baseline")
    a = ap.parse_args()
    if a.worker:
        solve(a.design, a.out, a.check)
        raise SystemExit(0)
    from outcome import outcome

    with outcome(a.out):
        run(a.design, a.out, a.check)
