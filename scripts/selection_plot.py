"""Draw the selected radiator and every tested position from the replayed demo."""

from argparse import ArgumentParser
from html import escape
from pathlib import Path
from antenna import read
from joint_record import EXAMPLE, CONFIG, fixture_model, replay
from planar import geometry


def figure(folder=EXAMPLE):
    outcome = replay(folder)
    cfg = read(CONFIG)
    viable = read(folder / "record.json")["viable"]
    models = {v["id"]: fixture_model(v, cfg) for v in viable}
    winner = outcome["selected"]
    copper = geometry(models[winner])
    rows = sorted(outcome["ranking"], key=lambda r: r["id"])
    limit = cfg["common"]["s11_limit_db"]
    fmin, fmax = cfg["common"]["band_mhz"]
    if len(rows) != 6 or any(not -14 <= r["worst_db"] <= -5 for r in rows):
        raise ValueError("This drawing is sized for the six 23 mm fixture results")
    ink, muted, teal, orange = "#122c3c", "#506678", "#006b59", "#934b0c"
    elements = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 398" width="1100" height="398" role="img" aria-labelledby="title description">',
        '<title id="title">23 mm 板的天线铜形和稳健选型</title>',
        f'<desc id="description">左侧是 {winner} 顶层模型，右侧是六组位置和结构的带内最差 S11 仿真值。数值越靠左，反射越小。</desc>',
        '<rect width="1100" height="398" rx="16" fill="#f3f6f8"/>',
        '<path fill="#102d3c" d="M16 0H388V398H16Q0 398 0 382V16Q0 0 16 0Z"/>',
        '<g font-family="Segoe UI,Microsoft YaHei,Noto Sans CJK SC,sans-serif" font-size="16">',
    ]

    def text(x, y, msg, size=16, color=ink, weight=400, anchor="start"):
        elements.append(
            f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{escape(str(msg))}</text>'
        )

    text(30, 43, "上边  /  蛇形倒 F", 24, "#fff", 700)
    text(30, 73, "23 × 45 mm    ·    顶层局部", 17, "#c8dae3")
    elements.append(
        '<g transform="translate(28 100) scale(14.4)">'
        '<rect width="23" height="11" rx=".13" fill="#174c4c" stroke="#8cc5b5" stroke-width=".08"/>'
    )
    for _, _, x, y, w, h in copper["fills"]:
        color = "#35897c" if y >= 8 else "#f4bd6a"
        elements.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{min(10.5 - y, h)}" fill="{color}" shape-rendering="crispEdges"/>'
        )
    for _, _, x, y, w in copper["pads"]:
        elements.append(
            f'<rect x="{x - w / 2}" y="{y - w / 2}" width="{w}" height="{w}" rx=".13" stroke="#0c2332" stroke-width=".08" fill="#fff2cf"/>'
        )
    elements.append("</g>")
    text(287, 241, "GND", 15, "#fff", 600)
    text(
        30,
        295,
        f"{winner}   ·   测试焊盘中心 x = {copper['pads'][0][2]:g} mm",
        17,
        "#fff",
        600,
    )
    text(
        30,
        332,
        f"{outcome['verified_cases']} 次全波仿真    /    原走线保留",
        17,
        "#bad3df",
    )
    text(30, 362, "副本重开回读与 DRC 均通过", 17, "#bad3df")
    text(415, 43, "带内最差 S11", 24, ink, 700)
    text(1072, 42, f"{fmin}–{fmax} MHz    ·    仿真", 17, muted, 500, "end")
    text(415, 81, "编号", 15, muted)
    text(474, 81, "结构 / 尾段", 15, muted)
    text(601, 81, "馈点参数", 15, muted)
    text(973, 81, "S11 (dB)", 15, muted, 400, "end")
    text(993, 81, "结论", 15, muted)

    def scale(x):
        return round(693 + (x + 14) * 22.2, 2)

    text(scale(limit), 81, f"门限 {limit:g} dB", 15, teal, 600, "middle")
    text(693, 81, "−14", 14, muted, 400, "middle")
    text(893, 81, "−5", 14, muted, 400, "middle")
    elements.append(
        f'<path d="M{scale(limit)} 90V328" stroke="{teal}" stroke-width="1.4" stroke-dasharray="4 4"/>'
    )
    for i, row in enumerate(rows):
        key = row["id"]
        entry = models[key]
        y = 114 + i * 40
        tag = "MIFA" if entry["type"] == "mifa" else "IFA"
        picked = key == winner
        color = teal if picked else orange if row["passed"] else muted
        reason = (
            "选中"
            if picked
            else ("不稳定" if not row["stability"]["converged"] else "备选")
            if row["passed"]
            else "未达标"
        )
        if picked:
            elements.append(
                f'<rect x="405" y="{y - 24}" width="680" height="38" rx="6" fill="#d8eee8" fill-opacity=".83"/>'
            )
        text(415, y, key, 16, ink, 600)
        text(474, y, f"{tag} / {entry['tail_mm']:g}", 16)
        text(634, y, f"{row['feed_mm']:g}", 16, ink, 400, "middle")
        elements.append(f'<path d="M693 {y - 6}H893" stroke="#c4d3dd"/>')
        value = row["worst_db"]
        elements.append(
            f'<circle cx="{scale(value)}" cy="{y - 6}" r="6" fill="{color}"/>'
        )
        text(973, y, f"−{abs(value):.3f}", 17, color, 600, "end")
        text(993, y, reason, 16, color, 600)
    text(
        415,
        367,
        "尺寸单位为 mm。盖板单列，初筛未通过的两组 IFA 只计算基准值。",
        16,
        muted,
    )
    elements.extend(["</g>", "</svg>", ""])
    return "\n".join(elements)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    svg = figure()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf8", newline="\n") as f:
        f.write(svg)
