"""Offline SVG comparison of fine-grid results, including ideal circuit estimates."""

import csv
import math
from html import escape

from antenna import read, verified_case
from compare import layout


def plot(root):
    opt = read(root / "optimization.json")
    _, p, original, _ = verified_case(root / opt["baseline_fine"])
    _, _, winner, _ = verified_case(root / opt["fine"])
    lo, hi = p["band_mhz"]
    b, d = p["board_mm"]
    colors = ["#bb4925", "#007965", "#4d56bc"]
    ink = "#142e3b"
    muted = "#50687b"
    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 500" width="1080" height="500" role="img" aria-label="加密网格下的天线铜形与反射系数">',
        '<rect width="1080" height="500" rx="14" fill="#f5f8fa"/>',
        '<g font-family="Microsoft YaHei, Noto Sans CJK SC, system-ui, sans-serif">',
    ]

    def label(x, y, s, size=16, color=ink, weight=400, align="start"):
        lines.append(
            f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" text-anchor="{align}">{escape(str(s))}</text>'
        )

    def line(x, y, u, v, color, width=1, dash="none"):
        lines.append(
            f'<path d="M{x} {y} L{u} {v}" stroke="{color}" stroke-width="{width}" stroke-dasharray="{dash}"/>'
        )

    label(35, 46, f"{b:g} × {d:g} mm   /   天线优化前后", 26, ink, 700)
    label(
        1044,
        45,
        f"{lo:g}–{hi:g} MHz    ·    {p['port_ohm']:g} Ω    ·    加密网格",
        17,
        muted,
        500,
        "end",
    )
    line(35, 69, 1044, 69, "#cedbe0")
    for i, g in enumerate([original, winner]):
        cx = 113 + i * 172
        label(cx, 110, ["原始铜形", "优化铜形"][i], 18, colors[i], 650, "middle")
        lines.append(
            layout(g).replace(
                'class="board"', f'x="{cx - 79}" y="125" width="158" height="295"'
            )
        )
    label(199, 458, "白点标出馈电端子", 15, muted, 400, "middle")

    def series(name, col):
        with (root / (name + ".csv")).open(encoding="utf8") as f:
            return [(float(r["MHz"]), float(r[col])) for r in csv.DictReader(f)]

    traces = [
        series("baseline_fine", "bare_dB"),
        series("fine", "bare_dB"),
        series("fine", "nominal_dB"),
    ]
    limit = opt["limit_db"]
    bottom = math.floor(min(limit, *(v for curve in traces for _, v in curve)) / 5) * 5
    step = max(5, 5 * math.ceil(-bottom / 35))
    bottom = step * math.floor(bottom / step)

    def px(v):
        return 448 + (v - lo) * 584 / (hi - lo)

    def py(v):
        return 133 + v * 237 / bottom

    label(390, 107, "S11（dB）", 16, muted, 600)
    label(1034, 106, "数值越低，端口反射越小", 15, muted, 400, "end")
    for val in range(bottom, 1, step):
        line(448, py(val), 1032, py(val), "#d1dfe5")
        label(434, py(val) + 5, val, 14, muted, 400, "end")
    for i in range(5):
        freq = lo + (hi - lo) * i / 4
        label(px(freq), 396, f"{freq:g}", 14, muted, 400, "middle")
    line(448, py(limit), 1032, py(limit), muted, 1.6, "6 5")
    for i, curve in enumerate(traces):
        points = " ".join(f"{px(x):.2f},{py(y):.2f}" for x, y in curve)
        lines.append(
            f'<polyline fill="none" stroke="{colors[i]}" stroke-width="3.5" stroke-linejoin="round" points="{points}"/>'
        )
        left = 391 + i * 217
        line(left, 430, left + 25, 430, colors[i], 4)
        label(
            left + 34, 435, ["原始直连", "优化直连", "优化后理想匹配"][i], 16, ink, 600
        )
        label(
            left + 34,
            463,
            f"最差 {max(v for _, v in curve):.2f} dB",
            15,
            colors[i],
            550,
        )
    label(
        1043,
        488,
        f"横轴为频率（MHz），虚线为 {limit:g} dB 门限。",
        13,
        muted,
        400,
        "end",
    )
    return "".join(lines) + "</g></svg>"


if __name__ == "__main__":
    import sys
    from pathlib import Path

    path = Path(sys.argv[1])
    with (path / "summary.svg").open("x", encoding="utf8") as dest:
        dest.write(plot(path))
