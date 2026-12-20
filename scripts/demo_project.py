"""Create an antenna-free, routed JLCEDA Pro test board in a fresh directory."""

import argparse
from pathlib import Path
from draw import write_new


def routed(blocked=False):
    y = 4 if blocked else 30
    return dict(
        board_mm=[23, 45],
        fills=[[1, "GND", 1, 8, 21, 36]],
        lines=[["TEST", 2, 4.5, y, 18.5, y, 1]],
        pads=[
            [2, "TEST", 4.5, y, 1],
            [2, "TEST", 18.5, y, 1],
            [1, "GND", 10.5, 35.5, 1],
        ],
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--blocked", action="store_true")
    args = cli.parse_args()
    write_new(
        args.output.resolve(),
        {"fixture": "routed", "blocked": args.blocked},
        routed(args.blocked),
    )
