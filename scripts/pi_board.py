"""23 mm U.FL MIFA with three replaceable imperial 0603 matching sites."""

import argparse
from pathlib import Path
from antenna import save
from coupons import board
from draw import write_new
from outcome import outcome

# Separate reference names for the fixture. Copper nets encode DC connectivity.
SITES = {"J1": [1, 2, 3], "P1": [4, 5], "S1": [6, 7], "P2": [8, 9]}


def layout():
    g = board("mifa")
    # Keep the V1.6 copper shape and feed via. Extend the bottom launch only.
    g.pop("port")
    g["pads"] = [
        [2, "RF", 7.5, 15.9, 1, 1.05],
        [2, "GND", 6.025, 17.425, 1.05, 2.2],
        [2, "GND", 8.975, 17.425, 1.05, 2.2],
        [2, "RF", 7.5, 14.3, 1, 1],
        [2, "GND", 9.3, 14.3, 1, 1],
        [2, "RF", 7.5, 12.8, 1, 1],
        [2, "GND", 7.5, 11, 1, 1],
        [2, "GND", 7.5, 9.5, 1, 1],
        [2, "GND", 9.3, 9.5, 1, 1],
    ]
    g["lines"] = [
        ["GND", 2, 7.5, 6.5, 7.5, 9.5, 0.9],
        ["GND", 2, 7.5, 9.5, 7.5, 11, 0.9],
        ["RF", 2, 7.5, 12.8, 7.5, 14.3, 0.9],
        ["RF", 2, 7.5, 14.3, 7.5, 15.9, 0.9],
        ["GND", 2, 9.3, 9.5, 10.4, 9.5, 0.8],
        ["GND", 2, 9.3, 14.3, 10.4, 14.3, 0.8],
        ["GND", 2, 6.025, 17.425, 4.9, 17.425, 1],
        ["GND", 2, 8.975, 17.425, 10.1, 17.425, 1],
    ]
    g["vias"] = [
        ["GND", x, y, 0.3, 0.65]
        for x, y in [
            (7.5, 6.5),
            (10.4, 9.5),
            (10.4, 14.3),
            (4.9, 17.425),
            (10.1, 17.425),
        ]
    ]
    # Bottom legend coordinates in the PCB's top-view reference frame.
    g["legend"] = [
        [4, 13.5, y, ref]
        for ref, y in [("P2", 9.5), ("S1", 11.9), ("P1", 14.3), ("J1", 17.425)]
    ]
    g["legend"].extend([[4, 11.5, 25, "MIFA  23  PI"], [4, 11.5, 28, "0603  V1.7"]])
    return g


def bench():
    # RF planes are functional labels, not net names in the DC-shorted IFA.
    return dict(
        sites=SITES,
        baseline={"P1": "DNP", "S1": "0 ohm", "P2": "DNP"},
        rf_paths=[
            dict(
                source="J1",
                pin="1",
                model="U.FL",
                package="U.FL-R-SMT-1",
                evidence="fixture layout",
                status="candidate",
                topology="pi",
                steps=[
                    dict(net="source plane", shunt=["P1"], series=["S1"], other=[]),
                    dict(net="antenna plane", shunt=["P2"], series=[], other=[]),
                ],
                terminal=dict(ref="MIFA", pin="feed"),
            )
        ],
    )


def build(out):
    g = layout()
    write_new(
        out.resolve(),
        dict(fixture="coupon", type="mifa", variant="pi0603", thickness_mm=1),
        g,
    )
    from pi_review import release

    release(out, g)
    save(out / "bench.json", bench())
    (out / "assembly.csv").write_text(
        "site,side,pad_numbers,package,baseline,role\n"
        "J1,bottom,1/2/3,U.FL-R-SMT-1,populate,coax input\n"
        "P1,bottom,4/5,0603,DNP,source shunt\n"
        "S1,bottom,6/7,0603,0 ohm,series link\n"
        "P2,bottom,8/9,0603,DNP,antenna shunt\n",
        encoding="utf8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with outcome(args.output):
        build(args.output)
