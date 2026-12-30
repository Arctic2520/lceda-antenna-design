"""Build small, paired JLCEDA record streams for offline review, never fabrication."""

from collections import defaultdict
import argparse
import io
import json
from pathlib import Path
import tempfile
import zipfile

CHIPS = {
    "ws63": "WS63V100",
    "ws63e": "WS63EV100",
    "esp32-c3": "ESP32-C3",
    "bmh63": "BMH63",
}
CASES = (
    "clear",
    "gap",
    "slot",
    "split",
    "overlap",
    "keepout",
    "no-return",
    "swap",
    "shunts",
    "reversed",
    "floating-chip",
    "label",
    "missing-sheet",
    "via",
    "no-stitch",
    "unfilled",
)


def record(kind, identifier, **kw):
    return (
        json.dumps(dict(type=kind, id=identifier))
        + "||"
        + json.dumps(kw, ensure_ascii=False)
        + "|\n"
    )


def head(kind, key):
    return record("DOCHEAD", "", docType=kind, uuid=key, editVersion="4.1.128")


def streams(chip="ws63", case="clear"):
    if chip not in CHIPS or case not in CASES:
        raise ValueError("Unknown demonstration")
    model = CHIPS[chip]
    pins = 32 if chip == "esp32-c3" else 40
    a, b, c = "RFIO", "RF_FILTERED", "ANT_FEED"
    label = "LNA_IN" if chip == "esp32-c3" else "RFIO"
    # Independent placements. Coordinates below are positive down in mil on PCB.
    parts = []

    def part(ref, x, y, typ, package, contacts):
        parts.append((ref, x, y, typ, package, contacts))

    def terminal(num, dx, dy, net, name=""):
        return (str(num), dx, dy, net, name or str(num))

    pads = []
    side = pins // 4
    radius = 100
    offset = 8 * (side - 1)
    for j in range(pins):
        t = -offset + (j % side) * 16
        dx, dy = [(radius, t), (-t, radius), (-radius, -t), (t, -radius)][j // side]
        name, net = "GPIO" + str(j + 1), None
        if not j:
            name, net = label, a
        if j == 39:
            name, net = (
                ("RFI", "RADAR_RX")
                if chip == "ws63e"
                else ("GND", None if case == "floating-chip" else "GND")
            )
        pads.append(terminal(j + 1, dx, dy, net, name))
    pads.append(
        terminal(pins + 1, 0, 0, None if case == "floating-chip" else "GND", "GND")
    )
    center = 570 + offset
    package = "BMH63" if chip == "bmh63" else "QFN" + str(pins)
    part("U1", 130, center, model, package, pads)
    for ref, x, net in [("C1", 320, a), ("C2", 520, b), ("C3", 640, b), ("C4", 860, c)]:
        if case == "reversed" and ref in ("C2", "C3"):
            x = 1160 - x
        size = (
            "0201"
            if ref in ("C1", "C2") or (case == "shunts" and ref == "C3")
            else "0603"
        )
        part(
            ref,
            x,
            570,
            "Capacitor",
            size,
            [terminal(1, 0, 0, net), terminal(2, 0, 40, "GND")],
        )
    part(
        "L1",
        430,
        570,
        "Inductor",
        "0201",
        [terminal(1, -20, 0, a), terminal(2, 20, 0, b)],
    )
    part(
        "L2",
        750,
        570,
        "Inductor",
        "0603",
        [terminal(1, -20, 0, b), terminal(2, 20, 0, c)],
    )
    part(
        "ANT1",
        960,
        420,
        "MIFA",
        "ANT-TWO-PIN",
        [terminal(1, 0, 0, c), terminal(2, 60, 0, "GND")],
    )
    if chip == "ws63e":
        part("ANT2", 202, 430, "RX", "ANT-RX", [terminal(1, 0, 0, "RADAR_RX")])
    lib = []
    sheet = [
        head("SCH_PAGE", "page"),
        record("META", "meta", title="Radio", schematic="sch"),
    ]
    board = [
        head("PCB", "pcb"),
        record(
            "META", "meta", title="合成检查板 · " + model, board="pair", synthetic=True
        ),
    ]
    for layer, z in [(1, 1000), (15, 2000), (16, 3000), (2, 9000)]:
        board.append(
            record("LAYER", json.dumps(["LAYER", layer]), layerId=layer, use=True)
        )
        board.append(
            record(
                "LAYER_PHYS",
                json.dumps(["LAYER_PHYS", layer]),
                zIndex=z,
                thickness=1.378,
            )
        )
    board.append(
        record(
            "POLY",
            "outline",
            layerId=11,
            polyType="BOARD_OUTLINE",
            width=1,
            path=[
                0,
                0,
                "L",
                1200,
                0,
                1200,
                -1500,
                0,
                -1500,
                0,
                -1100,
                160,
                -1100,
                160,
                -900,
                0,
                -900,
                0,
                0,
            ],
        )
    )
    board.append(
        record(
            "POLY",
            "notch-hole",
            layerId=11,
            polyType="BOARD_OUTLINE",
            width=1,
            path=["R", 1080, -110, 34, 160, 0, 0],
        )
    )
    if case == "slot":
        board.append(
            record(
                "POLY",
                "slot",
                layerId=11,
                width=1,
                path=["R", 665, -508, 18, 128, 0, 0],
            )
        )
    endpoints = defaultdict(list)

    def attr(stream, parent, key, value):
        stream.append(
            record("ATTR", parent + "-" + key, parentId=parent, key=key, value=value)
        )

    for pos, (ref, x, y, typ, pkg, contacts) in enumerate(parts):
        sym = "sym-" + ref
        foot = "fp-" + ref
        lib.extend([head("FOOTPRINT", foot), record("META", "meta", title=pkg)])
        for n, dx, dy, net, name in contacts:
            width = 54 if (ref == "U1" and n == str(pins + 1)) else 10
            lib.append(
                record(
                    "PAD",
                    "p" + n,
                    num=n,
                    centerX=dx,
                    centerY=-dy,
                    layerId=1,
                    padAngle=0,
                    defaultPad=dict(padType="RECT", width=width, height=width),
                )
            )
        lib.extend(
            [
                head("SYMBOL", sym),
                record("META", "meta", title=typ),
                record("PART", sym + ".1", title=sym + ".1"),
            ]
        )
        sx = 120 + pos * 100
        sy = 950
        board.append(
            record(
                "COMPONENT",
                ref,
                x=x,
                y=-y,
                angle=0,
                layerId=1,
                attrs={"Unique ID": "part-" + ref},
            )
        )
        sheet.append(
            record(
                "COMPONENT",
                "s" + ref,
                partId=sym + ".1",
                x=sx,
                y=sy,
                rotation=0,
                isMirror=False,
                yAxisDirection="up",
            )
        )
        for data, key in ((sheet, "s" + ref), (board, ref)):
            attr(data, key, "Designator", ref)
            attr(data, key, "Manufacturer Part", typ)
            attr(data, key, "Footprint", foot)
        attr(sheet, "s" + ref, "Unique ID", "part-" + ref)
        attr(sheet, "s" + ref, "Symbol", sym)
        for j, (n, dx, dy, net, name) in enumerate(contacts):
            pid = "e" + n
            lib.append(
                record(
                    "PIN", pid, partId=sym + ".1", x=0, y=-20 * j, yAxisDirection="up"
                )
            )
            attr(lib, pid, "Pin Number", n)
            attr(lib, pid, "Pin Name", name)
            if not net:
                continue
            actual = net
            if case == "swap" and ref == "L2":
                actual = c if n == "1" else b
            board.append(
                record(
                    "PAD_NET", json.dumps(["PAD_NET", ref, n, "p" + n]), padNet=actual
                )
            )
            endpoints[net].append((sx, sy - 20 * j))
    # Each pin has a short, independently named branch. GND and RF are never
    # inferred from the net attached to a PCB pad.
    for net, points in endpoints.items():
        for j, (x, y) in enumerate(points):
            key = net + "-" + str(j)
            sheet.append(record("WIRE", key))
            sheet.append(
                record(
                    "LINE",
                    "wire-" + key,
                    lineGroup=key,
                    startX=x,
                    startY=y,
                    endX=x + 25,
                    endY=y,
                )
            )
            attr(sheet, key, "NET", net)
            if case == "label" and net == a and not j:
                sheet.append(
                    record("ATTR", "ambiguous", parentId=key, key="NET", value="OTHER")
                )

    def line(key, n, x, y, x2, y2, layer=1):
        board.append(
            record(
                "LINE",
                key,
                layerId=layer,
                netName=n,
                width=8,
                startX=x,
                startY=-y,
                endX=x2,
                endY=-y2,
            )
        )

    def via(key, x, y, n="GND"):
        board.append(
            record(
                "VIA",
                key,
                layerId=12,
                viaType="NORMAL",
                netName=n,
                viaDiameter=16,
                holeDiameter=6,
                centerX=x,
                centerY=-y,
            )
        )

    line("RF-1", a, 230, 570, 410, 570)
    line("RF-2", b, 450, 570, 560, 570)
    line("RF-3", b, 600 if case == "gap" else 560, 570, 730, 570)
    if case in ("via", "no-stitch"):
        line("RF-4", c, 770, 570, 895, 570)
        line("RF-bottom", c, 895, 570, 940, 570, 2)
        line("RF-end", c, 940, 570, 960, 570)
        via("v1", 895, 570, c)
        via("v2", 940, 570, c)
        if case == "via":
            via("return-stitch", 918, 601)
    else:
        line("RF-4", c, 770, 570, 960, 570)
    line("RF-5", c, 960, 570, 960, 420)
    if chip == "ws63e":
        line("radar", "RADAR_RX", 202, 542, 202, 430)
    elif pins == 40 and case != "floating-chip":
        line("pin40", "GND", 202, 542, 202, 510)
        via("u40", 202, 510)
    if case != "floating-chip":
        via("exposed", 130, center)
    for x in (320, 520, 640, 860):
        if x != 640 or case != "no-return":
            via("g" + str(x), x, 610)
    via("ant-ground", 1020, 420)
    if case == "overlap":
        line("short", "OTHER", 595, 500, 595, 650)
    if case == "keepout":
        line("inner-blocker", "PWR", 560, 30, 560, 352, 16)
    for layer in (15, 16):
        path = [["R", 12, -360, 1176, 1128, 0, 0]]
        if case == "split" and layer == 15:
            path = [["R", 12, -360, 650, 1128, 0, 0], ["R", 680, -360, 508, 1128, 0, 0]]
        if case in ("via", "no-stitch"):
            path += [["CIRCLE", x, -570, 12] for x in (895, 940)]
        if case == "unfilled" and layer == 15:
            board.append(
                record("POUR", "GND-plan", netName="GND", layerId=layer, path=path)
            )
        else:
            board.append(
                record(
                    "FILL",
                    "GND-" + str(layer),
                    netName="GND",
                    layerId=layer,
                    fillStyle="SOLID",
                    path=path,
                )
            )
    profile = dict(
        boards=dict(pair=dict(uuid="pair")),
        schematics=dict(sch=dict(uuid="sch", board="pair")),
        pcbs=dict(pcb=dict(uuid="pcb", board="pair")),
        sheets=dict(page=dict(uuid="page", schematic_uuid="sch")),
    )
    header = [
        head("BOARD", "pair"),
        record("META", "meta", title="Example"),
        head("SCH", "sch"),
        record("META", "meta", board="pair"),
    ]
    if case == "missing-sheet":
        sheet = []
    return profile, "".join(header), "".join(lib), "".join(sheet), "".join(board)


def fixture(chip="ws63", case="clear", *, folder=False):
    profile, header, lib, sheet, board = streams(chip, case)
    if folder:
        files = {
            "radio.eprj3": json.dumps(
                dict(format="folder", name="Synthetic", profile=profile)
            ).encode(),
            "pcb/PCB1.epcb2": (lib + board).encode(),
        }
        if sheet:
            files["sch/main/P1.esch2"] = (lib + sheet).encode()
        return files
    return {"radio.epro2": pack(header + lib + sheet + board)}


def pack(content):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("synthetic.epru"), content)
    return buf.getvalue()


def create(path, chip, case, *, folder=False):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError("Use a new example directory")
    files = fixture(chip, case, folder=folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        new = Path(temp) / "example"
        for name, raw in files.items():
            f = new / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(raw)
        if path.exists() or path.is_symlink():
            raise FileExistsError("Existing target")
        new.rename(path)
    return path / next(iter(files))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chip", choices=CHIPS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--case", choices=CASES, default="clear")
    parser.add_argument("--folder", action="store_true")
    args = parser.parse_args()
    print(create(args.output, args.chip, args.case, folder=args.folder))
