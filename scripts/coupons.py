"""Independent 23 mm U.FL evaluation boards. All dimensions in mm."""

from pathlib import Path
import argparse
from draw import write_new
from planar import geometry


def board(kind):
    if kind == "load":
        g = dict(
            board_mm=[23, 20],
            fills=[[1, "GND", 1, 1, 21, 18]],
            lines=[],
            pads=[],
            vias=[],
        )
        net = "RF"
        x, y = 11.5, 14
        # 0603 load. Short launch; nominal resistor, not a calibration standard.
        g["pads"].extend([[2, net, x, 8.9, 1, 1], [2, "GND", x, 7.1, 1, 1]])
        g["fills"].append([2, net, x - 0.94, 9.2, 1.88, 2.4])
        g["lines"] += [[net, 2, x, y - 1.525, x, 8.9, 1.0], ["GND", 2, x, 7.1, x, 6, 1]]
        g["vias"] += [["GND", x, 6, 0.3, 0.65]]
    else:
        if kind not in ("mifa", "ifa", "meander"):
            raise ValueError("Unknown coupon")
        params = dict(
            type=kind,
            board_mm=[23, 45],
            margin_mm=1,
            feed_mm=7,
            short_mm=3,
            top_mm=2,
            clearance_mm=8,
            trace_mm=1,
            gap_mm=1,
            folds=2,
            depth_mm=3,
            pitch_mm=3,
            tail_mm=14 if kind == "ifa" else 2,
        )
        from planar import SCAN

        g = geometry(
            {
                k: v
                for k, v in params.items()
                if k == "top_mm"
                or k in SCAN[kind]
                or k in ("board_mm", "type", "margin_mm", "trace_mm", "gap_mm")
            }
        )
        x, y = 7.5, 9.4
        net = "ANT" if kind == "meander" else "GND"
        g.update(
            pads=[],
            vias=[[net, x, 6.5, 0.3, 0.65]],
            lines=[[net, 2, x, 6.5, x, y - 1.525, 0.65]],
        )
    # Bottom signal points toward the antenna. Ground vias outside paste openings.
    g["pads"].append([2, net, x, y - 1.525, 1, 1.05])
    for sign in [-1, 1]:
        g["pads"].append([2, "GND", x + sign * 1.475, y, 1.05, 2.2])
        g["lines"].append(["GND", 2, x + sign * 1.475, y, x + sign * 2.6, y, 1])
        g["vias"].append(["GND", x + sign * 2.6, y, 0.3, 0.65])
    return g


def build(root, kind):
    write_new(
        root.resolve(), dict(fixture="coupon", type=kind, thickness_mm=1), board(kind)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    from outcome import outcome

    with outcome(args.output):
        args.output.mkdir(parents=True)
        for kind in ["mifa", "meander", "ifa", "load"]:
            build(args.output / kind, kind)
