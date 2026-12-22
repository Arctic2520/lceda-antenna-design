"""Build a self-contained RF review with data and actual copper shapes."""

import argparse
import csv
from html import escape
from pathlib import Path

from antenna import match_verdict, verified_case
from planar import NAMES


def layout(g):
    b, d = map(float, g["board_mm"])
    shapes = [
        f'<svg class="board" viewBox="-1 -1 {b + 2} {d + 2}" aria-label="PCB">',
        f'<rect width="{b}" height="{d}" rx=".4" fill="#103940"/>',
    ]
    for layer, net, x, y, w, h in sorted(g["fills"], key=lambda row: -row[0]):
        x, y, w, h = map(float, (x, y, w, h))
        color = "#568b87" if net == "GND" else "#ffc270"
        if g.get("topology") in ("ifa", "mifa") and y < g["port"][2][1]:
            color = "#ffc270"
        shapes.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}"/>'
        )
    pads = g.get("pads", [])
    if "port_mm" in g:
        pads = [[1, "", *g["port_mm"], 1]]
    for layer, net, x, y, w in pads:
        x, y, w = map(float, (x, y, w))
        shapes.append(
            f'<circle cx="{x}" cy="{y}" r="{w / 2}" fill="white" stroke="#f35b49" stroke-width=".24"/>'
        )
    return "".join(shapes) + "</svg>"


def graph(rows, band):
    lo, hi = band
    pad = max((hi - lo) * 1.5, hi * 0.035)
    vals = [
        (float(f), float(s)) for f, s, *_ in rows if lo - pad <= float(f) <= hi + pad
    ]
    x0, x1 = vals[0][0], vals[-1][0]

    def x(f):
        return 42 + 460 * (f - x0) / (x1 - x0)

    def y(s):
        return 14 - 4.4 * max(s, -35)

    art = [
        '<svg class="chart" viewBox="0 0 536 201" aria-label="S11 dB">',
        f'<rect x="{x(lo)}" y="14" width="{x(hi) - x(lo)}" height="154" fill="#d8f2eb"/>',
    ]
    for v in (0, -10, -20, -30):
        art.append(
            f'<text x="34" y="{y(v) + 4}" text-anchor="end">{v}</text><path d="M42 {y(v)}H502" stroke="#a9c4c4"/>'
        )
    labels = [x0, x1]
    for v in (lo, hi):
        if all(abs(x(v) - x(other)) > 76 for other in labels):
            labels.append(v)
    for v in labels:
        art.append(f'<text x="{x(v)}" y="190" text-anchor="middle">{v:.1f}</text>')
    points = " ".join(f"{x(f):.1f},{y(s):.1f}" for f, s in vals)
    return (
        "".join(art)
        + f'<polyline points="{points}" fill="none" stroke="#006c72" stroke-width="2.7"/></svg>'
    )


def render(paths, dest, overview=""):
    blocks = []
    for path in paths:
        path, p, g, r = verified_case(path)
        if p["type"] == "nfc":
            raise ValueError("Use NFC report.md for LC sensitivity")
        with (path / "sweep.csv").open() as f:
            rows = list(csv.reader(f))[1:]
        band = p.get("band_mhz", [p["target_mhz"]] * 2)
        if band[0] >= band[1]:
            raise ValueError("Choose a non-zero review band")
        label = NAMES.get(p["type"], "贴片")
        b, d = map(float, g["board_mm"])
        specs = " · ".join(
            f"{k[:-3]} {v:g}"
            for k, v in p.items()
            if k.endswith("_mm") and isinstance(v, (int, float))
        )
        from metrics import loss

        blocks.append(f"""<article><p>Mismatch loss {round(loss(r["score"]),3) if r["score"]<0 else "n/a"} dB</p><div class="row"><h2>{label}</h2><b>{r["score"]:.2f} dB</b></div>
        <small>{b:g} × {d:g} mm　/　{band[0]:g}–{band[1]:g} MHz　/　{p["port_ohm"]:g} Ω</small>
        <section>{layout(g)}{graph(rows, band)}</section>
        <p style="font-weight:600;color:{"#ae420e" if r["score"] > (p.get("s11_limit_db") or 0) else "#006c72"}">{match_verdict(p, r["score"])}</p>
        <p><strong>{p["target_mhz"]:g} MHz</strong>　{r["target_db"]:.2f} dB　·　{r["target_R"]:.1f} {r["target_X"]:+.1f}j Ω</p>
        <p>全扫频最低点　{r["min_mhz"]:.1f} MHz　·　{r["min_db"]:.2f} dB</p>
        <details><summary>几何参数与网格</summary><p>{escape(specs)} mm</p>
        <p>εr {p["er"]:g}　tan δ {p["tan_delta"]:g}　网格 {" × ".join(map(str, r["grid"]))}</p></details></article>""")
    doc = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>PCB 天线 · 仿真对比</title><style>
    body{background:#edf3f3;color:#103940;font:15px/1.55 system-ui,'Microsoft YaHei',sans-serif;margin:auto;max-width:1270px;padding:4vw}
    header{border-top:4px solid #006c72;padding:20px 0}h1{font-size:clamp(24px,4vw,42px);margin:8px 0}
    h2{margin:0;font-size:21px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(490px,100%),1fr));gap:18px}
    article{background:white;border:1px solid #dbe5e6;padding:22px;border-radius:12px;break-inside:avoid}
    small,details{color:#526d73}b{font-size:22px;color:#006c72;font-variant-numeric:tabular-nums}
    .row,section{display:flex;align-items:center;justify-content:space-between;gap:3%}section{padding:20px 0}
    .board{width:25%;max-height:150px}.chart{width:72%;font:15px monospace;fill:#45636a}
    summary{cursor:pointer;color:#006c72}p{margin:6px 0}details{border-top:1px solid #e8efef;padding-top:10px;margin-top:12px}
    @media(max-width:560px){section{display:block}.board{width:100%;height:118px}.chart{width:100%}}
    </style><header><strong>OPENEMS　/　PCB ANTENNAS</strong><h1>板载天线仿真对比</h1>
    <p>右上角为目标频段内最差采样点的 S11。曲线横轴为 MHz，纵轴为 dB，浅绿区域为目标频段，低于 −35 dB 的部分截断显示。</p>
    <p>橙色为辐射臂，绿色为参考地，白点标出馈电位置。各图独立缩放。倒 F 的短路臂与地相连，偶极子使用平衡端口。</p>
    <small>理想导体与集总馈电模型，未计连接器、外壳或附近电池。各样板地平面和尺寸可能不同，匹配结果不能代替整机效率或通信距离测试。</small></header><main>"""
    if dest.exists():
        raise FileExistsError(dest)
    dest.write_text(
        doc.replace("</header><main>", "</header>" + overview + "<main>")
        + "".join(blocks)
        + "</main></html>",
        encoding="utf8",
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("output", type=Path)
    ap.add_argument("simulations", nargs="+", type=Path)
    args = ap.parse_args()
    render(args.simulations, args.output)
