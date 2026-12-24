"""Locate variation in complex J1 or SMA reflections without changing S11 decisions."""

import csv
from itertools import combinations, product

import numpy as np

from bench_session import digest
from tune import touchstone

STATES = ("A", "B", "A2")
LABELS = {"A": "直连 A", "B": "换件 B", "A2": "恢复 A2", "recovery": "A 与 A2"}
COLORS = ("#135f9e", "#057862", "#9b5218", "#7739a1")


def sweeps(ledger, meta):
    for i, entry in enumerate(meta["evidence"], 1):
        manifest = entry["manifest"]
        state = manifest["assembly_id"]
        if state not in STATES:
            raise ValueError("Unexpected bench state")
        file = ledger / "sweeps" / f"{i:02d}-{state}.s1p"
        ref, rows = touchstone(file)
        if ref != 50 or manifest["sha256"] != digest(file):
            raise ValueError("Reference or raw sweep changed")
        yield (
            state,
            file.stem,
            np.array([p[0] for p in rows]),
            np.array([p[1] for p in rows]),
            entry["worst_db"],
        )


def compare(ledger, meta):
    """Per-frequency envelope of |Γi−Γj|. Do not compare wrapped phase angles."""
    grid = np.asarray(meta["grid_mhz"], dtype=float)
    groups = {k: [] for k in STATES}
    for state, name, hz, g, _ in sweeps(ledger, meta):
        if (
            len(grid) < 3
            or hz[0] > grid[0]
            or hz[-1] < grid[-1]
            or not np.array_equal(grid[1:-1], hz[(hz > grid[0]) & (hz < grid[-1])])
        ):
            raise ValueError("Use the original shared sweep grid including band edges")
        groups[state].append((name, np.interp(grid, hz, g)))
    if any(len(v) < 2 for v in groups.values()):
        raise ValueError("Each assembly needs at least two sweeps")
    pairs = {k: combinations(v, 2) for k, v in groups.items()}
    pairs["recovery"] = product(groups["A"], groups["A2"])
    rows = {}
    for key, values in pairs.items():
        peak = -1.0
        count = 0
        distance = np.zeros(len(grid))
        for (first, x), (second, y) in values:
            delta = np.abs(x - y)
            if not np.isfinite(delta).all():
                raise ValueError("Invalid complex difference")
            np.maximum(distance, delta, out=distance)
            count += 1
            i = int(delta.argmax())
            if delta[i] > peak:
                peak = float(delta[i])
                pair = [first, second]
                freq = float(grid[i])
                mag = float(abs(abs(x[i]) - abs(y[i])))
        rows[key] = dict(
            pairs=count,
            worst_pair=pair,
            frequency_mhz=freq,
            maximum=peak,
            magnitude_difference_at_peak=mag,
            delta_gamma=distance.tolist(),
        )
    return dict(grid_mhz=grid.tolist(), groups=rows)


def save_csv(path, result):
    rows = result["groups"]
    with path.open("x", newline="", encoding="ascii") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["MHz", *("max_abs_delta_gamma_" + k for k in LABELS)])
        w.writerows(
            zip(
                result["grid_mhz"],
                *(rows[k]["delta_gamma"] for k in LABELS),
                strict=True,
            )
        )


def chart(result):
    from html import escape

    grid = result["grid_mhz"]
    series = result["groups"]
    scale = max(1e-9, max(v["maximum"] for v in series.values())) * 1.1
    shape = (
        '<svg viewBox="0 0 800 250" role="img" aria-label="各频点的复反射系数最大差值">'
    )
    table, legend = "", ""
    for i in range(5):
        y = 202 - 44 * i
        x = 90 + 164 * i
        f = grid[0] + i * (grid[-1] - grid[0]) / 4
        shape += f'<path d="M90 {y}H746" stroke="#d4dfe2" stroke-dasharray="5 3"/><text x="78" y="{y + 5}" text-anchor="end">{i * scale / 4:.3g}</text><text x="{x}" y="226" text-anchor="middle">{f:g}</text>'
    for (k, label), color in zip(LABELS.items(), COLORS, strict=True):
        row = series[k]
        pts = " ".join(
            f"{90 + 656 * (f - grid[0]) / (grid[-1] - grid[0]):.3f},{202 - 176 * v / scale:.3f}"
            for f, v in zip(grid, row["delta_gamma"], strict=True)
        )
        shape += f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.4"><title>{label}</title></polyline>'
        legend += f'<b style="color:{color}">● {label}　</b>'
        names = escape(" / ".join(row["worst_pair"]))
        table += f"<tr><td>{label}</td><td>{names}</td><td>{row['frequency_mhz']:.3f}</td><td>{row['maximum']:.5g}</td><td>{row['magnitude_difference_at_peak']:.5g}</td></tr>"
    overlap = {
        (LABELS[a], LABELS[b])
        for a, b in combinations(LABELS, 2)
        if np.allclose(
            series[a]["delta_gamma"], series[b]["delta_gamma"], atol=1e-12, rtol=1e-9
        )
    }
    note = ""
    if overlap:
        names = "、".join(
            label for label in LABELS.values() if any(label in pair for pair in overlap)
        )
        note = f"<p>{names} 存在重合的曲线，各组数值见下表。</p>"
    return f"""<h2>同频点的复反射差异</h2>
<p>在各次扫频的共同频点逐对比较，曲线取每个频点最大的 |Γ₁ − Γ₂|。前面三组分别比较同一装配的重复测量，最后一组比较换件前与恢复直连后的所有组合。横轴为频率，单位 MHz。纵轴为无量纲差值。</p>
{legend}<div>{shape}</svg></div>{note}
<div><table><tr><th>比较</th><th>差值最大的两次扫频</th><th>频率 MHz</th><th>复数差</th><th>模长差</th></tr>{table}</table></div>
<p>模长差只比较上述两次扫频在同一频点的 |Γ|。若模长相近而复数差较大，先复查校准面、线缆和插拔记录。原始扫频没有正好落在带边时，带边取复数插值。本项不改变前面的重复性判定。</p>"""
