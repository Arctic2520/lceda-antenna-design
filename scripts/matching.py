"""Ideal lumped matching of simulated complex port impedance."""

import argparse
import csv
import itertools
import math
from pathlib import Path

from antenna import read, save, verified_case

# Explicit part library, not a vendor stock list. Order is from source to load.
PARTS = [
    ("C", x)
    for x in (
        0.3,
        0.4,
        0.5,
        0.6,
        0.7,
        0.8,
        0.9,
        1,
        1.1,
        1.2,
        1.3,
        1.5,
        1.6,
        1.8,
        2,
        2.2,
        2.4,
        2.7,
        3,
        3.3,
        3.9,
        4.7,
    )
] + [
    ("L", x)
    for x in (
        0.6,
        0.8,
        1,
        1.2,
        1.5,
        1.8,
        2,
        2.2,
        2.4,
        2.7,
        3,
        3.3,
        3.6,
        3.9,
        4.3,
        4.7,
        5.1,
        5.6,
        6.2,
        6.8,
        7.5,
        8.2,
        9.1,
        10,
    )
]


def networks(parts):
    yield ()
    for first in ("series", "shunt"):
        second = "shunt" if first == "series" else "series"
        for a in parts:
            yield ((first, *a),)
            for b in parts:
                yield ((first, *a), (second, *b))


def transform(mhz, load, network, factors):
    omega = math.tau * mhz * 1e6
    z = load
    for (branch, kind, value), factor in reversed(
        list(zip(network, factors, strict=True))
    ):
        x = (
            1j * omega * value * factor * 1e-9
            if kind == "L"
            else 1 / (1j * omega * value * factor * 1e-12)
        )
        z = z + x if branch == "series" else z * x / (z + x)
    return z


def db(z, z0):
    return 20 * math.log10(max(abs((z - z0) / (z + z0)), 1e-12))


def band(path):
    path, p, _, _ = verified_case(path)
    if p["type"] == "nfc":
        raise ValueError("匹配仅适用于射频端口。")
    lo, hi = p["band_mhz"]
    z0 = p["port_ohm"]
    rows = []
    with (path / "sweep.csv").open() as f:
        for v in csv.DictReader(f):
            freq = float(v["MHz"])
            if lo - 1e-7 <= freq <= hi + 1e-7:
                z = complex(float(v["R_ohm"]), float(v["X_ohm"]))
                if z.real <= 0 or not math.isclose(
                    db(z, z0), float(v["S11_dB"]), abs_tol=1e-5
                ):
                    raise ValueError("端口阻抗与 S11 不一致或非无源，停止匹配。")
                rows.append((freq, z))
    if len(rows) < 3 or abs(rows[0][0] - lo) > 1e-7 or abs(rows[-1][0] - hi) > 1e-7:
        raise ValueError("请完整覆盖频段及两个端点。")
    return p, rows


def corners(network, tol, absolute=None):
    yield (1.0,) * len(network)
    if network and (tol or absolute):
        ranges = []
        for _, k, v in network:
            error = tol
            if absolute:
                c1, c10, l3 = absolute
                if k == "C" and v <= 10:
                    error = (c1 if v <= 1 else c10) / v
                elif k == "L" and v < 3:
                    error = l3 / v
            if not 0 <= error < 1:
                raise ValueError("Invalid component tolerance")
            ranges.append((1 - error, 1 + error))
        yield from itertools.product(*ranges)


def assess(rows, z0, net, tol, absolute=None):
    result = []
    for f, z in rows:
        samples = [
            db(transform(f, z, net, scale), z0) for scale in corners(net, tol, absolute)
        ]
        result.append((f, db(z, z0), samples[0], max(samples)))
    return result


def select(rows, z0, tol=0.05, parts=PARTS, candidates=None, absolute=None):
    if not 0 <= tol < 1 or not rows or z0 <= 0:
        raise ValueError("检查容差、频段和参考阻抗。")
    best = math.inf
    # Check edges first. A candidate cannot improve once one point exceeds best.
    ordered = [rows[0], rows[-1], *rows[1:-1]]
    winner = ()
    for net in networks(parts) if candidates is None else candidates:
        worst = -math.inf
        for factors in corners(net, tol, absolute):
            for freq, z in ordered:
                worst = max(worst, db(transform(freq, z, net, factors), z0))
                if worst > best or (worst == best and len(net) >= len(winner)):
                    break
            if worst > best or (worst == best and len(net) >= len(winner)):
                break
        if (worst, len(net)) < (best, len(winner)):
            best, winner = worst, net
    return winner


def describe(net):
    if not net:
        return "直连"
    return "，再".join(
        ("串联" if branch == "series" else "并联到地")
        + f" {value:g} "
        + ("nH 电感" if kind == "L" else "pF 电容")
        for branch, kind, value in net
    )


def evaluate_network(path, net, tol):
    p, rows = band(path)
    samples = assess(rows, p["port_ohm"], net, tol)
    values = dict(
        zip(
            ("bare_db", "nominal_db", "corner_db"),
            [max(x[i] for x in samples) for i in (1, 2, 3)],
        )
    )
    return values, samples


def write_csv(path, samples):
    with path.open("x", encoding="utf8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["MHz", "bare_dB", "nominal_dB", "worst_corner_dB"])
        w.writerows(samples)


def review(root, tol=0.05):
    from compare import render

    opt = read(root / "optimization.json")
    history = read(root / "history.json")
    groups = {}
    for label, keys in [
        ("original", ["baseline", "baseline_fine"]),
        (
            "optimized",
            ["search", "fine", "boundary"] + (["pml"] if "pml" in opt else []),
        ),
    ]:
        src = root / opt[keys[0]]
        p, rows = band(src)
        net = select(rows, p["port_ohm"], tol)
        tests = {}
        for key in keys:
            folder = root / opt[key]
            other = verified_case(folder)[1]
            if any(
                p.get(k) != other.get(k)
                for k in set(p) | set(other)
                if k
                not in (
                    "mesh",
                    "z_cells",
                    "subdivisions",
                    "air_wavelengths",
                    "far_field",
                    "boundary",
                )
            ):
                raise ValueError("复核算例与匹配设计的几何或端口不符。")
            tests[key], samples = evaluate_network(folder, net, tol)
            write_csv(root / (key + ".csv"), samples)
        groups[label] = dict(source_to_load=net, checks=tests)
    save(root / "matching.json", dict(tolerance=tol, **groups))
    from summary_plot import plot

    svg = plot(root)
    (root / "summary.svg").write_text(svg, encoding="utf8")
    overview = (
        '<div style="margin-bottom:24px">'
        + svg.replace('width="1080" height="500"', 'style="width:100%;height:auto"')
        + f"<p>各次复核中，优化铜形直连时最差 S11 为 {opt['worst_db']:.2f} dB。"
        + ("达到门限。" if opt["passed"] else "未达到门限。")
        + "</p>"
    )
    for label, title in [("original", "原始铜形"), ("optimized", "优化铜形")]:
        group = groups[label]
        worst = max(x["corner_db"] for x in group["checks"].values())
        overview += f"<p>{title}从信号源到天线采用{describe(group['source_to_load'])}。计入 ±{tol:.0%} 元件容差端点后，复算最差值为 {worst:.2f} dB。</p>"
    overview += "<small>匹配网络按理想元件计算，未画入样板。下方依次为原始铜形和优化铜形的加密网格仿真。</small></div>"
    render(
        [root / opt["baseline_fine"], root / opt["fine"]],
        root / "review.html",
        overview,
    )
    lines = [
        "# 天线优化记录",
        "",
        f"以带内最差采样点判断，门限为 {opt['limit_db']:g} dB。共搜索 {opt['trials']} 组铜形，含复核共求解 {opt['solves']} 次。选中方案在启用的复核中的最差值为 {opt['worst_db']:.2f} dB，"
        + ("达到门限。" if opt["passed"] else "未达到门限。"),
        "",
        "![加密网格下的铜形和带内反射系数](summary.svg)",
        "",
        "## 全波仿真",
        "",
        "下表记录每次求解的参数。folds 为折返组数，其余尺寸单位为 mm。search 表示初筛，baseline_fine 与 fine 分别指原始和选中铜形的加密复算，boundary 表示扩大空气域后的复算。",
        "",
        "| 算例 | 阶段 | 参考算例 | 参数 | 最差 S11（dB） |",
        "|---|---|---|---|---:|",
    ]
    for row in history:
        params = ", ".join(f"{k}={v:g}" for k, v in row["parameters"].items())
        lines.append(
            f"| {row['case']} | {row['phase']} | {row['parent'] or '起点'} | {params} | {row['score']:.2f} |"
        )
    lines += [
        "",
        "## 理想匹配网络",
        "",
        f"按信号源到天线的顺序列出元件。用初筛阻抗选值，复核时保持元件不变。每个元件按 ±{tol:.0%} 检查取值端点，同时保留标称结果。",
    ]
    for label, title in [("original", "原始铜形"), ("optimized", "优化铜形")]:
        group = groups[label]
        lines += [
            "",
            f"{title}采用{describe(group['source_to_load'])}。下表各列均取频段内最差 S11，单位为 dB。",
            "",
            "| 设置 | 直连 | 标称匹配 | 含容差端点 |",
            "|---|---:|---:|---:|",
        ]
        for key, v in group["checks"].items():
            lines.append(
                f"| [{key}]({key}.csv) | {v['bare_db']:.2f} | {v['nominal_db']:.2f} | {v['corner_db']:.2f} |"
            )
    lines += [
        "",
        "匹配值由端口复阻抗计算，未建模封装、焊盘、电感损耗或自谐振。样板仅包含天线铜形。容差端点检查不能覆盖全部实物偏差。",
    ]
    (root / "report.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("simulation", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--tolerance", type=float, default=0.05)
    args = ap.parse_args()
    try:
        p, rows = band(args.simulation)
        net = select(rows, p["port_ohm"], args.tolerance)
        values, samples = evaluate_network(args.simulation, net, args.tolerance)
        args.output.mkdir(parents=True)
        write_csv(args.output / "matching.csv", samples)
        save(
            args.output / "matching.json",
            dict(source_to_load=net, tolerance=args.tolerance, **values),
        )
        print(describe(net), values)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        ap.error(str(exc))
