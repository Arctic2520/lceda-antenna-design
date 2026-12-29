"""Check exported 50-ohm sweeps on the bench before changing a component."""

import argparse
from html import escape
from pathlib import Path

from antenna import save
from bench_session import _example_traces, _signature, digest, distinguish
from matching import db
from outcome import outcome, notice
from tune import window, touchstone

LABELS = ("A", "A", "B", "B", "A2", "A2")


def inspect(files, plane):
    if plane not in ("SMA", "J1") or len(files) not in (2, 4, 6):
        raise ValueError(
            "Supply the calibration plane and 2, 4 or 6 sweeps in acquisition order"
        )
    records = []
    known = _example_traces(2402, 2480)
    seen = set()
    samples = []
    grid = None
    for phase, path in zip(LABELS, files):
        if path.suffix.lower() != ".s1p":
            raise ValueError("Supply raw complex S1P files")
        before = digest(path)
        ref, full = touchstone(path)
        if ref != 50:
            raise ValueError("Use 50 ohm exports")
        _, rows = window(path, 2402, 2480)
        if digest(path) != before:
            raise ValueError("Sweep changed while reading")
        signature = _signature(rows)
        if signature in known or signature in seen:
            raise ValueError("Acquire independent sweeps, do not reuse samples")
        seen.add(signature)
        frequencies = [f for f, _ in full]
        if grid is not None and grid != frequencies:
            raise ValueError("Use identical start, stop and frequency grid")
        grid = frequencies
        worst, where = max((db(z, 50), f) for f, z in rows)
        records.append(
            dict(
                file=path.name,
                state=phase,
                sha256=before,
                worst_db=worst,
                worst_mhz=where,
                passes=worst <= -10,
            )
        )
        samples.append([(z - 50) / (z + 50) for _, z in rows])
    gap = max(b - a for a, b in zip(grid, grid[1:]) if b > 2402 and a < 2480)
    groups = [records[i : i + 2] for i in range(0, len(records), 2)]
    repeats = [
        dict(
            state=a["state"],
            spread_db=abs(a["worst_db"] - b["worst_db"]),
            max_delta_gamma=max(
                abs(x - y)
                for x, y in zip(samples[i * 2], samples[i * 2 + 1], strict=True)
            ),
            split_verdict=a["passes"] != b["passes"],
        )
        for i, (a, b) in enumerate(groups)
    ]
    warnings = []
    if gap > 0.975 + 1e-9:
        warnings.append("带内最大间距超过 0.975 MHz，建议增加点数后重测。")
    if any(pair["split_verdict"] for pair in repeats):
        warnings.append(
            "同一装配的两次扫频跨过 −10 dB 门槛，请固定线缆并重新检查校准。"
        )
    comparison = None
    if len(records) == 6:
        comparison = distinguish(*[[r["worst_db"] for r in group] for group in groups])
    return dict(
        kind="file_preflight",
        plane=plane,
        reference_ohm=50,
        assignment={},
        project_verified=False,
        model_compared=False,
        points=len(grid),
        max_gap_mhz=gap,
        band_mhz=[2402, 2480],
        sweeps=records,
        repeat=repeats,
        warnings=warnings,
        comparison=comparison,
        next_step={2: "B", 4: "A2", 6: "ledger"}[len(records)]
        if not warnings
        else "review",
    )


def render(data):
    info = (
        "包含 SMA 至 U.FL 转接线，只比较同板变化。"
        if data["plane"] == "SMA"
        else "请确认校准面确实已移至 J1，并保留校准证据。"
    )
    outcome_text = {
        "B": "下一步可更换 S1，采集两份 B。",
        "A2": "下一步恢复 0 Ω，采集两份恢复扫频。",
        "ledger": "六份文件齐全。请用测量记录和原工程核对台账。",
        "review": "请先复查扫频，再决定是否换件。",
    }[data["next_step"]]
    rows = "".join(
        f"<tr><td>{r['state']}</td><td>{escape(r['file'])}</td><td>{r['worst_db']:.3f}</td><td>{r['worst_mhz']:.4f}</td><td>{'通过' if r['passes'] else '未通过'}</td></tr>"
        for r in data["sweeps"]
    )
    repeat = "".join(
        f"<li>{r['state']} 的最差值相差 {r['spread_db']:.3f} dB，最大复反射系数差为 {r['max_delta_gamma']:.4f}。</li>"
        for r in data["repeat"]
    )
    summary = ""
    c = data["comparison"]
    if c:
        decision = {
            "improved": "改善",
            "worse": "恶化",
            "indistinguishable": "无法区分",
        }[c["state"]]
        summary = f"<p>按三组中位数计算，改善量 {c['improvement_db']:.3f} dB，恢复漂移 {c['recovery_drift_db']:.3f} dB，区分门槛 ±{c['threshold_db']:.3f} dB。"
        summary += (
            "请先处理扫频警告。" if data["warnings"] else "初步判断为" + decision + "。"
        ) + "</p>"
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>换件前的扫频检查</title>
<style>body{{font:16px/1.6 system-ui;color:#173846;max-width:850px;margin:3em auto;padding:0 15px}}h1{{font-size:1.4em}}table{{border-collapse:collapse;width:100%;white-space:nowrap}}td,th{{padding:9px;border-bottom:1px solid #dde7eb;text-align:left}}div{{overflow:auto}}strong{{color:#994623}}</style>
<small>2402–2480 MHz · 50 Ω · {data["plane"]} · {data["points"]} 点</small><h1>{outcome_text}</h1>
<p>{info} 本次只检查扫频文件，未核验工程、料号或校准记录。</p><strong>{" ".join(data["warnings"])}</strong>
<div><table><tr><th>装配</th><th>文件</th><th>最差 dB</th><th>频率 MHz</th><th>−10 dB</th></tr>{rows}</table></div>
<ul>{repeat}</ul>{summary}<a href="check.json">查看复核记录</a></html>"""


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("files", type=Path, nargs="+")
    cli.add_argument("--plane", required=True, choices=("SMA", "J1"))
    args = cli.parse_args()
    if args.output.exists() or args.output.is_symlink():
        cli.error("Choose a new directory")
    with outcome(args.output):
        try:
            data = inspect(args.files, args.plane)
        except (OSError, ValueError, ArithmeticError) as exc:
            cli.error(str(exc))
        args.output.mkdir(parents=True)
        save(args.output / "check.json", data)
        (args.output / "index.html").write_text(render(data), encoding="utf8")
        for item in data["warnings"]:
            notice(item)
        print(data["next_step"])
