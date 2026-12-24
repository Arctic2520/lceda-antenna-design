"""Assembly simulation of the 23 mm pi fixture. Simplified U.FL return, PEC."""

import argparse
import math
import subprocess
import sys
from pathlib import Path
from antenna import save
from outcome import outcome
from pi_board import layout


def element(value):
    """C in pF, L in nH. None denotes the baseline state."""
    if value is None:
        return {}
    if not isinstance(value, str) or not value or value[0] not in ("C", "L"):
        raise ValueError("Use C1.6 for 1.6 pF or L2.7 for 2.7 nH")
    magnitude = float(value[1:])
    if not 0.1 <= magnitude <= 100:
        raise ValueError("Part outside 0.1 to 100 pF or nH")
    return {value[0]: magnitude * (1e-12 if value[0] == "C" else 1e-9)}


def fixture(out, mode, mesh, er, **options):
    """Build the same bare fixture and launch for all pi assembly solvers."""
    from patch import openEMS, ContinuousStructure, setup, decay

    if mode not in ("flat", "raised") or not 16 <= mesh <= 48 or not 1 <= er <= 10:
        raise ValueError("Unsupported feed, mesh or substrate")
    g = layout()
    p = dict(
        target_mhz=2441,
        span_fraction=0.42,
        port_ohm=50,
        er=er,
        tan_delta=0.018,
        height_mm=1,
        band_mhz=[2402, 2480],
        boundary="PML_8",
        mesh=mesh,
        air_wavelengths=0.40,
        feed_model=mode,
        **options,
    )
    save(out / "input.json", p)
    save(out / "geometry.json", g)
    f0 = p["target_mhz"] * 1e6
    fd = openEMS(NrTS=p.get("max_steps", 60000), EndCriteria=decay(p))
    fd.SetGaussExcite(f0, p["span_fraction"] * f0)
    setup(fd, p)
    cs = ContinuousStructure()
    fd.SetCSX(cs)
    grid = cs.GetGrid()
    grid.SetDeltaUnit(0.001)
    air = 299792458e3 / f0 * p["air_wavelengths"]
    step = 299792458e3 / f0 / (1 + p["span_fraction"]) / mesh
    w, h = g["board_mm"]
    mat = cs.AddMaterial(
        "board",
        epsilon=er,
        kappa=p["tan_delta"] * 2 * math.pi * f0 * 8.8541878128e-12 * er,
    )
    mat.AddBox(start=[0, 0, -1], stop=[w, h, 0], priority=0)
    cu = cs.AddMetal("copper")
    axes = [{0.0, float(w)}, {0.0, float(h)}, {-1.0, -0.75, -0.5, -0.25, 0.0}]

    def block(start, stop):
        cu.AddBox(start=start, stop=stop, priority=10)
        for i, (s, e) in enumerate(zip(start, stop)):
            axes[i].update([s, e])

    def flat(z, x1, y1, x2, y2):
        block([x1, y1, z], [x2, y2, z])

    for _, _, x, y, dx, dy in g["fills"]:
        flat(0, x, y, x + dx, y + dy)
    for _, _, x, y, dx, dy in g["pads"]:
        flat(-1, x - dx / 2, y - dy / 2, x + dx / 2, y + dy / 2)
    # Straight rectangular conductors. Keep via lands inside adjoining copper.
    for _, _, x, y, X, Y, d in g["lines"]:
        flat(
            -1,
            min(x, X) - d / 2,
            min(y, Y) - d / 2,
            max(x, X) + d / 2,
            max(y, Y) + d / 2,
        )
    for _, x, y, d, _ in g["vias"]:
        block([x - d / 2, y - d / 2, -1], [x + d / 2, y + d / 2, 0])
    if mode == "flat":
        flat(-1, 6.0, 17.8, 9.0, 18.1)
        flat(-1, 7.25, 16.0, 7.75, 17.0)
        direction, start, stop = "y", [7.25, 17.0, -1], [7.75, 17.8, -1]
    else:
        flat(-1.8, 6.0, 17.0, 9.0, 17.8)
        for x in [6.0, 9.0]:
            block([x - 0.25, 17.0, -1.8], [x + 0.25, 17.8, -1])
        flat(-1, 7.25, 16.0, 7.75, 17.5)
        direction, start, stop = "z", [7.25, 17.25, -1.8], [7.75, 17.5, -1]
    return p, g, fd, cs, grid, step, axes, air, flat, (direction, start, stop)


def solve(out, mode, mesh, er, p1=None, s1=None, p2=None):
    from patch import finish

    parts = {"P1": element(p1), "S1": element(s1), "P2": element(p2)}
    p, g, fd, cs, grid, step, axes, air, flat, launch = fixture(
        out,
        mode,
        mesh,
        er,
        assembly=dict(P1=p1 or "DNP", S1=s1 or "link", P2=p2 or "DNP"),
    )
    w, h = g["board_mm"]
    direction, start, stop = launch
    if not s1:
        flat(-1, 7.2, 11.35, 7.8, 12.45)
    # Retain the same meshing constraints when substituting an S1 element.
    axes[0].update([7.2, 7.8])
    axes[1].update([11.35, 12.45])
    for label, axis, a, b in [
        ("S1", 1, [7.5, 11.5, -1], [7.5, 12.3, -1]),
        ("P1", 0, [8, 14.3, -1], [8.8, 14.3, -1]),
        ("P2", 0, [8, 9.5, -1], [8.8, 9.5, -1]),
    ]:
        if parts[label]:
            component = cs.AddLumpedElement(label, ny=axis, caps=True, **parts[label])
            component.AddBox(a, b, priority=20)
            for i in range(3):
                axes[i].update([a[i], b[i]])
    for i, size in enumerate([w, h, 0]):
        anchors = {start[i], stop[i]}
        axes[i].update(anchors)
        if i < 2:
            axes[i].update(v + 0.5 for v in range(2, 22 if i == 0 else 8))
        lines = []
        for v in sorted(axes[i]):
            if lines and v - lines[-1] < 0.13999:
                if v in anchors:
                    lines[-1] = v
            else:
                lines.append(v)
        grid.AddLine(i, [-air - (1 if i == 2 else 0), *lines, size + air])
    port = fd.AddLumpedPort(1, 50, start, stop, direction, 1.0, priority=5)
    result, _ = finish(
        p, out, fd, cs, grid, step, port, g, [w / 2000, h / 2000, -0.0005]
    )
    from metrics import loss

    result["mismatch_loss_db"] = loss(result["score"])
    save(out / "candidate.json", result)
    return result


def run(args):
    from screening import converged
    from antenna import read

    out = args.output
    out.mkdir(parents=True)
    cmd = [
        sys.executable,
        "-B",
        str(Path(__file__).resolve()),
        str(out),
        "--worker",
        "--mode",
        args.mode,
        "--mesh",
        str(args.mesh),
        "--er",
        str(args.er),
    ]
    for slot in ("p1", "s1", "p2"):
        value = getattr(args, slot)
        if value is not None:
            element(value)
            cmd.extend(["--" + slot, value])
    with (out / "run.log").open("wb") as log:
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
    trace = (out / "run.log").read_text(encoding="utf8", errors="replace")
    if result.returncode or not converged(trace) or "Unused primitive" in trace:
        raise RuntimeError("Check run.log for geometry, solver or termination errors")
    data = read(out / "candidate.json")
    (out / "candidate.json").rename(out / "result.json")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=["flat", "raised"], default="raised")
    parser.add_argument("--mesh", type=int, default=24)
    parser.add_argument("--er", type=float, default=4.3)
    for slot in ("p1", "s1", "p2"):
        parser.add_argument("--" + slot, help="Ideal capacitor C<pF> or inductor L<nH>")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if not args.output.is_dir() or any(
            p.name != "run.log" for p in args.output.iterdir()
        ):
            parser.error("Expected a fresh solver workspace")
        solve(args.output, args.mode, args.mesh, args.er, args.p1, args.s1, args.p2)
    else:
        with outcome(args.output):
            print(run(args))
