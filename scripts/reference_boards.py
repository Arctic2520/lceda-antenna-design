"""Independent approximations of two application-note radiators, not vendor PCB files."""

import math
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


def run(name, out):
    from patch import openEMS, ContinuousStructure, np, finish, setup

    out.mkdir(parents=True)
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
    (w, d, edge), bars, via, (x, y, a) = layout(name)
    fd = openEMS(NrTS=90000, EndCriteria=1e-4)
    fd.SetGaussExcite(2441e6, 2441e6 * 0.42)
    setup(fd, p)
    cs = ContinuousStructure()
    fd.SetCSX(cs)
    grid = cs.GetGrid()
    grid.SetDeltaUnit(0.001)
    axes = [{0, w}, {0, d, edge}]
    board = cs.AddMaterial(
        "board",
        epsilon=p["er"],
        kappa=0.018 * 2 * math.pi * 2441e6 * 8.8541878128e-12 * 4.3,
    )
    board.AddBox(start=[0, 0, -1], stop=[w, d, 0])
    cu = cs.AddMetal("copper")
    cu.AddBox(start=[0, edge, -1], stop=[w, d, -1], priority=10)
    axes[0].update([x, x + a])
    axes[1].update([y, y + 0.4])
    if via:
        axes[0].update((0.75, 1.15))
        axes[1].add(5.45)
        u, v = via
        cu.AddBox(start=[u - 0.2, v - 0.2, -1], stop=[u + 0.2, v + 0.2, 0], priority=10)
    else:
        axes[0].update([11.88, 12.95, 13.5])
        axes[1].add(edge + 0.61)
        cu.AddBox(start=[0, edge + 0.61, 0], stop=[11.88, d, 0], priority=10)
        cu.AddBox(start=[12.95, edge + 0.61, 0], stop=[w, d, 0], priority=10)
        cu.AddBox(start=[9, edge + 0.61, -1], stop=[11.88, edge + 1, 0], priority=10)
        cu.AddBox(start=[12.95, edge + 0.61, -1], stop=[13.5, edge + 1, 0], priority=10)
    for u, v, b, c in bars:
        cu.AddBox(start=[u, v, 0], stop=[u + b, v + c, 0], priority=10)
        axes[0].update([u, u + b])
        axes[1].update([v, v + c])
    for i, dim in enumerate((w, d)):
        lines = []
        for val in sorted(axes[i]):
            if not lines or val - lines[-1] > 0.115:
                lines.append(val)
        grid.AddLine(i, [-50, *lines, dim + 50])
    grid.AddLine(2, [-51, *np.linspace(-1, 0, 5), 50])
    port = fd.AddLumpedPort(
        1, 50, [x, y, -1], [x + a, y + 0.4, 0], "z", 1.0, priority=5
    )
    save(out / "input.json", dict(p, board_mm=[w, d], bars=bars))
    r, _ = finish(p, out, fd, cs, grid, 3.3, port, {}, [w / 2000, d / 2000, -0.0005])
    save(out / "result.json", r)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("design", choices=["AN043", "DN007"])
    ap.add_argument("out", type=Path)
    a = ap.parse_args()
    from outcome import outcome

    with outcome(a.out):
        run(a.design, a.out)
