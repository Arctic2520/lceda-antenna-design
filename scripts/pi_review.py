"""Check the specific metric 4:5 plot format exported for the PI fixture."""

import re
from pathlib import Path
from zipfile import ZipFile
from hashlib import sha256
from antenna import save


def points(data, operation):
    return [
        (int(x), -int(y))
        for x, y in re.findall(r"X(-?\d+)Y(-?\d+)D0" + operation + r"\*", data)
    ]


def check_bottom_text(data, legend):
    """The Pro stroke font plots bottom words in descending Gerber X order.

    This check is specific to the six horizontal rows on the 23 mm fixture.
    A positive mirror flag in the editor would reverse them a second time.
    """
    expected = {
        "P2": 26,
        "S1": 24,
        "P1": 16,
        "J1": 14,
        "MIFA  23  PI": 65,
        "0603  V1.7": 89,
    }
    vertices = points(data, "[12]")
    if (
        len(legend) != len(expected)
        or {s[-1] for s in legend} != set(expected)
        or len(vertices) != sum(expected.values())
    ):
        raise ValueError("Incomplete bottom legend or unfamiliar stroke font")
    for layer, x, y, label in legend:
        row = [(a, b) for a, b in vertices if abs(b - y * 1e5) < 60000]
        if layer != 4 or len(row) != expected[label]:
            raise ValueError("Unexpected legend strokes at " + label)
        xs, ys = zip(*row)
        if (
            xs[0] - xs[-1] < 30000
            or abs((max(xs) + min(xs)) / 2 - x * 1e5) > 1000
            or not 53000 <= max(ys) - min(ys) <= 57000
        ):
            raise ValueError("Reversed or displaced bottom legend at " + label)
    return len(legend)


def check_gerber(archive, g):
    with ZipFile(archive) as z:
        if z.testzip():
            raise ValueError("Damaged Gerber")
        layers = {
            Path(name).suffix: z.read(name).decode("ascii", errors="replace")
            for name in z.namelist()
            if name.endswith((".GTL", ".GBL", ".GKO", ".GBS", ".GBP", ".GBO"))
        }
        drill = z.read("Drill_PTH_Through.DRL").decode("ascii")
    if len(layers) != 6 or any(
        "%FSLAX45Y45*%" not in s or "%MOMM*%" not in s for s in layers.values()
    ):
        raise ValueError("Check units, format or missing layers")

    def xy(x, y):
        return round(x * 1e5), round(y * 1e5)

    pads = [xy(x, y) for _, _, x, y, _, _ in g["pads"]]
    vias = [xy(x, y) for _, x, y, _, _ in g["vias"]]
    for layer, expected in [
        (".GBL", pads + vias),
        (".GBS", pads),
        (".GBP", pads),
        (".GTL", vias),
    ]:
        if sorted(points(layers[layer], "3")) != sorted(expected):
            raise ValueError(f"Unexpected pads or vias in {layer}")
    holes = [
        xy(float(x), -float(y))
        for x, y in re.findall(r"^X(-?[\d.]+)Y(-?[\d.]+)", drill, re.M)
    ]
    if (
        "METRIC" not in drill
        or "T01C0.30000" not in drill
        or sorted(holes) != sorted(vias)
    ):
        raise ValueError("Plated drill mismatch")
    if set(points(layers[".GKO"], "[12]")) != {
        xy(x, y) for x in (0, 23) for y in (0, 45)
    }:
        raise ValueError("Outline mismatch")
    labels = check_bottom_text(layers[".GBO"], g["legend"])
    top = []
    for region in re.findall(r"G36\*(.*?)G37\*", layers[".GTL"], re.S):
        corners = points(region, "[12]")
        xs, ys = zip(*corners)
        top.append((min(xs), min(ys), max(xs), max(ys)))
    if sorted(top) != sorted(
        [(*xy(x, y), *xy(x + w, y + h)) for _, _, x, y, w, h in g["fills"]]
    ):
        raise ValueError("Top radiator mismatch")
    track = layers[".GBL"].split("G04 Track Start*")[1].split("G04 Track End*")[0]
    widths = {
        code: float(width)
        for code, width in re.findall(r"%ADD(\d+)C,([\d.]+)\*%", layers[".GBL"])
    }
    edges = []
    prev = None
    for cmd in track.splitlines():
        match = re.fullmatch(r"G54D(\d+)\*", cmd)
        if match:
            width = widths[match[1]]
        current = points(cmd, "[12]")
        if current:
            if "D01*" in cmd:
                edges.append((sorted([prev, current[0]]), width))
            prev = current[0]
    expected = [
        (sorted([xy(x, y), xy(u, v)]), wid) for _, _, x, y, u, v, wid in g["lines"]
    ]
    if sorted(edges) != sorted(expected):
        raise ValueError("Bottom feed mismatch")
    return dict(
        pads=len(pads),
        plated_holes=len(vias),
        bottom_segments=len(edges),
        top_regions=len(top),
        bottom_labels=labels,
        sha256=sha256(archive.read_bytes()).hexdigest(),
    )


def release(out, g):
    save(out / "fabrication.json", check_gerber(out / "geometry-only.zip", g))
    (out / "assembly.svg").write_text(assembly(g), encoding="utf8")


def assembly(g):
    # Front view at left, physical underside after flipping the board left to right.
    ink = "#193748"
    board = "#104e4b"
    cu = "#9dbeb0"
    gold = "#fac965"

    def rect(x, y, w, h, c, r=0):
        return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r}" fill="{c}"/>'

    def text(x, y, msg, size=18, fill=ink, weight=400):
        return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}">{msg}</text>'

    s = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1060 632" font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif">',
        rect(0, 0, 1060, 632, "#f1f6f5", 15),
        text(38, 50, "23 mm 蛇形倒 F   /   π 型匹配测试板", 29, ink, 700),
        text(38, 87, "顶层铜形", 18),
        text(300, 87, "底面焊接视图  ·  天线端朝上", 18),
        text(714, 87, "首次装配", 18),
        rect(38, 108, 230, 450, board, 5),
        rect(300, 108, 376, 450, board, 5),
    ]
    for _, _, x, y, w, h in g["fills"]:
        s.append(rect(38 + x * 10, 108 + y * 10, w * 10, h * 10, cu))

    def pos(x, y):
        return 658 - 24 * x, 108 + (y - 4) * 24

    for _, _, x, y, u, v, width in g["lines"]:
        a, b = pos(x, y)
        c, d = pos(u, v)
        s.append(
            f'<path d="M{a} {b} L{c} {d}" stroke="{cu}" stroke-width="{24 * width}" stroke-linecap="round"/>'
        )
    for _, _, x, y, w, h in g["pads"]:
        a, b = pos(x, y)
        s.append(rect(a - w * 12, b - h * 12, w * 24, h * 24, gold, 2))
    for _, x, y, d, od in g["vias"]:
        a, b = pos(x, y)
        s.append(
            f'<circle cx="{a}" cy="{b}" r="5" fill="#10302d"/><circle cx="{38 + x * 10}" cy="{108 + y * 10}" r="2" fill="{board}"/>'
        )
    for _, x, y, label in g["legend"][:4]:
        s.append(text(325, pos(x, y)[1] + 6, label, 17, "white", 600))
    for y, title, desc in [
        (9.5, "P2  ·  天线侧并联", "空贴"),
        (11.9, "S1  ·  串联", "先焊 0 Ω"),
        (14.3, "P1  ·  接口侧并联", "空贴"),
        (17.425, "J1  ·  一代 U.FL", "信号脚朝上"),
    ]:
        yy = pos(0, y)[1]
        s.append(f'<path d="M530 {yy} H701" stroke="#87b7af" stroke-width="1.5"/>')
        s.extend(
            [
                text(714, yy - 4, title, 18, ink, 600),
                text(714, yy + 19, desc, 16, "#08736c"),
            ]
        )
    s.extend(
        [
            text(714, 524, "英制 0603  /  公制 1608", 17),
            text(
                38,
                602,
                "底面已左右翻转。先测直连基线，再拆除 S1 的 0 Ω，换件后保持同一校准面复测。",
                18,
            ),
            "</svg>",
        ]
    )
    return "\n".join(s) + "\n"
