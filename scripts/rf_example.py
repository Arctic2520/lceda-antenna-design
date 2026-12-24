"""Generate minimal synthetic record streams for parser tests, not fabrication."""

import argparse
from pathlib import Path
import json
import zipfile
from antenna import read, save
from product import audit

ROOT = Path(__file__).resolve().parents[1]


def example(model, out, mode="clear"):
    profile = read(ROOT / "assets" / "rf" / (model + "-example.json"))
    a, b, c = profile["nets"]
    parts = [
        ("U1", profile["model"], profile["package"], [a, "GND"]),
        ("C1", "C", "0201", [a, "GND"]),
        ("L1", "L", "0201", [a, b]),
        ("C2", "C", "0201", [b, "GND"]),
        ("C3", "C", "0603", [b, "GND"]),
        ("L2", "L", "0603", [b, c]),
        ("C4", "C", "0603", [c, "GND"]),
        ("ANT1", "MIFA", "Antenna", [c, "GND"]),
    ]
    if mode == "branch":
        parts.append(("R9", "R", "0603", [b, "ALT"]))
    if mode == "tie":
        parts[-1] = ("ANT1", "MIFA", "Antenna", [c])
        parts.append(("NT1", "Net Tie", "NT-2", [c, "GND"]))
        profile.update(tie_ref="NT1", return_path="net_tie", tie_review="synthetic-1")
    if mode == "collapsed":
        parts = [(r, m, f, ["GND" if n == c else n for n in p]) for r, m, f, p in parts]
    records = []

    def row(kind, k, **v):
        records.append(json.dumps(dict(type=kind, id=k)) + "||" + json.dumps(v) + "|")

    for name in sorted({p[2] for p in parts}):
        row("DOCHEAD", "", docType="FOOTPRINT", uuid=name)
        row("META", "meta", title=name)
        for i in [-1] if mode == "tie" and name == "Antenna" else [-1, 1]:
            row(
                "PAD",
                str(i),
                centerX=i * 7,
                centerY=0,
                layerId=1,
                num="1" if i == -1 else "2",
                defaultPad=dict(padType="RECT", width=8, height=8),
            )
    row("DOCHEAD", "", docType="PCB", uuid="RF")
    row("META", "meta", title="Synthetic RF parser fixture")
    row("POLY", "frame", layerId=11, path=["R", 0, 0, 900, 1800, 0, 0])
    for i, (ref, name, pkg, pins) in enumerate(parts):
        # Keep each shunt's signal pad on the route and its ground pad off it.
        x = 80 + 90 * i
        y, angle = -400, 0
        if ref == "U1":
            angle = 180
        if ref.startswith("C"):
            y, angle = -393, 90
        if ref == "ANT1":
            y = -160
        if ref == "NT1":
            x, y = 710, -320
        row("COMPONENT", ref, layerId=1, x=x, y=y, angle=angle)
        for key, value in [("Footprint", pkg), ("Designator", ref), ("Model", name)]:
            row("ATTR", ref + key, parentId=ref, key=key, value=value)
        for j, net in enumerate(pins, 1):
            row("PAD_NET", json.dumps(["PAD_NET", ref, j]), padNet=net)

    def line(key, net, start, stop):
        row(
            "LINE",
            key,
            netName=net,
            layerId=1,
            startX=start[0],
            startY=-start[1],
            endX=stop[0],
            endY=-stop[1],
            width=6,
        )

    line("chip_1", a, (87, 400), (170, 400))
    line("chip_2", a, (170, 400), (253, 400))
    line("filter_1", b, (267, 400), (350, 400))
    line("filter_2", b, (370 if mode == "filter-gap" else 350, 400), (440, 400))
    line("filter_3", b, (440, 400), (523, 400))
    line("out_1", c, (537, 400), (620, 400))
    line("out_2", c, (620, 400), (683 if mode == "gap" else 703, 400))
    elbow = (703, 400)
    if mode == "tie":
        line("out_3", c, elbow, (703, 320))
        elbow = (703, 320)
    line("ant_feed_1", c, elbow, (640 if mode == "disconnected" else 703, 160))
    if mode == "keepout":
        row(
            "VIA",
            "gnd-via",
            centerX=96,
            centerY=-90,
            viaDiameter=16,
            netName="GND",
            layerId=12,
        )
    out.mkdir(parents=True)
    source = out / "synthetic.epro2"
    with zipfile.ZipFile(source, "x") as f:
        f.writestr(zipfile.ZipInfo("rf.epcb2"), "\n".join(records))
    save(out / "profile.json", profile)
    audit(source, out / "review", feed=profile["source"], profile=profile)
    return read(out / "review/board1.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("chip", choices=["ws63", "esp32-c3"])
    ap.add_argument("out", type=Path)
    ap.add_argument(
        "--mode",
        choices=[
            "clear",
            "branch",
            "tie",
            "collapsed",
            "keepout",
            "disconnected",
            "gap",
            "filter-gap",
        ],
        default="clear",
    )
    args = ap.parse_args()
    status = example(args.chip, args.out, args.mode)["interface_check"]
    print(json.dumps(status, ensure_ascii=False))
    if not status["ok"]:
        raise SystemExit(3)
