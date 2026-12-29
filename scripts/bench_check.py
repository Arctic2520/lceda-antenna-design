"""Check exported 50-ohm sweeps on the bench before changing a component."""

import argparse
from hashlib import sha256
from html import escape
from math import log10
from pathlib import Path
from typing import NamedTuple

from antenna import save
from bench_decision import MAX_GAP, LOAD_LIMIT, SLOTS, decide
from bench_precision import PeakInterval
from bench_session import (
    _example_traces,
    NUMERIC_EPS_DB,
    trace_id,
    at_limit,
    digest,
    distinguish,
    simulation_text,
)
from outcome import outcome, notice
from tune import reflection_window, parse_touchstone

LABELS = ("A", "A", "B", "B", "A2", "A2")
STEMS = tuple(slot.lower() for slot in SLOTS)
LOAD_ROLES = ("independent", "calibration", "unknown")
GAP = MAX_GAP
LOAD_LIMIT_DB = LOAD_LIMIT


class SweepSet(NamedTuple):
    summary: dict
    grid: list
    band: list
    gamma: list


def complex_peak(axis, first, second, left=None, right=None):
    delta = [abs(x - y) for x, y in zip(first, second, strict=True)]
    high = max(delta)
    pos = next(i for i, x in enumerate(delta) if high - x < 1e-12)
    # The sum of the two complex radii bounds the change at that frequency.
    # The largest bound need not occur at the largest observed difference.
    upper = where = None
    if left is not None and right is not None:
        values = [
            min(2.0, x + a + b) for x, a, b in zip(delta, left, right, strict=True)
        ]
        upper = max(values)
        where = axis[next(i for i, x in enumerate(values) if upper - x < 1e-12)]
    return dict(
        max_delta_gamma=high,
        peak_mhz=axis[pos],
        printed_delta_upper=upper,
        upper_mhz=where,
    )


def band_peak(rows, limit):
    """Preserve the maximum but locate the first of numerically equivalent peaks."""
    values = [at_limit(20 * log10(max(abs(g), 1e-12)), limit) for _, g in rows]
    high = max(values)
    pos = next(i for i, value in enumerate(values) if high - value <= NUMERIC_EPS_DB)
    return high, rows[pos][0]


def assessment(board, load=None, facts=None, *, synthetic=False):
    """Bind load checks to the actual raw board grid and check for recycled sweeps."""
    data = board.summary.copy() if board else None
    if board and load:
        data["same_load_grid"] = board.grid == load.grid
        if board.band == load.band:
            for a in board.gamma:
                for b in load.gamma:
                    if all(abs(x - y) < 1e-11 for x, y in zip(a, b, strict=True)):
                        raise ValueError("Load and board cannot share an acquisition")
    return decide(data, load.summary if load else None, facts, synthetic=synthetic)


def inspect(files, plane, *, load=None):
    scans = read_group(files, plane, load=load)
    decision = assessment(None, scans) if load else assessment(scans)
    # The legacy sequence describes file order only. A retest takes priority
    # over advancing to a new assembly or handing the files to the ledger.
    result = scans.summary | {"decision": decision}
    if decision["confidence"] == "retest":
        result["next_step"] = "review"
    return result


def read_group(files, plane, *, load=None, synthetic=False, ledger_order=False):
    if plane not in ("SMA", "J1"):
        raise ValueError("Specify the calibration plane")
    if load is not None and (load not in LOAD_ROLES or len(files) not in (1, 2)):
        raise ValueError("Use one or two independent acquisitions of the same load")
    if load and any(p.stem.lower() in STEMS for p in files):
        raise ValueError("Keep board names and 50 ohm checks separate")
    if len({p.name.casefold() for p in files}) != len(files):
        raise ValueError("Give each acquisition its own file name")
    if load is None and len(files) not in (2, 4, 6):
        raise ValueError(
            "Supply the calibration plane and 2, 4 or 6 sweeps in acquisition order"
        )
    if (
        load is None
        and not ledger_order
        and any(
            p.stem.lower() in STEMS and p.stem.lower() != STEMS[i]
            for i, p in enumerate(files)
        )
    ):
        raise ValueError("Check the order A1, A2, B1, B2, R1, R2 before changing S1")
    limit = LOAD_LIMIT_DB if load else -10
    phases = ("LOAD",) * len(files) if load else LABELS[: len(files)]
    records = []
    known = set() if synthetic else _example_traces(2402, 2480)
    samples, radii = [], []
    grid = None
    for phase, path in zip(phases, files, strict=True):
        if path.suffix.lower() != ".s1p":
            raise ValueError("Supply raw complex S1P files")
        raw = path.read_bytes()
        before = sha256(raw).hexdigest()
        text = raw.decode("utf-8-sig")
        if not synthetic and simulation_text(text):
            raise ValueError("Do not use demonstration sweeps in a live file check")
        printed = PeakInterval()
        ref, full = parse_touchstone(text, observe=printed.observe)
        if ref != 50:
            raise ValueError("Use 50 ohm exports")
        rows = reflection_window(full, 2402, 2480)
        if digest(path) != before:
            raise ValueError("Sweep changed while reading")
        if not synthetic and trace_id(rows) in known:
            raise ValueError("Acquire independent sweeps, do not reuse samples")
        frequencies = [f for f, _ in full]
        if grid is not None and grid != frequencies:
            raise ValueError("Use identical start, stop and frequency grid")
        grid = frequencies
        worst, where = band_peak(rows, limit)
        bounds = printed.peak_db() if 2402 in grid and 2480 in grid else None
        if bounds and bounds[1] - bounds[0] <= 2 * NUMERIC_EPS_DB:
            bounds = [worst, worst]
        records.append(
            dict(
                file=path.name,
                state=phase,
                sha256=before,
                worst_db=worst,
                worst_mhz=where,
                printed_bounds_db=bounds,
                passes=worst <= limit,
            )
        )
        trace = [g for _, g in rows]
        if any(
            all(abs(x - y) < 1e-11 for x, y in zip(trace, prior, strict=True))
            for prior in samples
        ):
            raise ValueError("Acquire independent sweeps, do not reuse samples")
        samples.append(trace)
        radii.append(printed.radii if bounds else None)
    axis = [f for f, _ in rows]
    gap = max(b - a for a, b in zip(grid, grid[1:]) if b > 2402 and a < 2480)
    groups = [records[i : i + 2] for i in range(0, len(records) - 1, 2)]
    repeats = [
        dict(
            state=a["state"],
            spread_db=abs(a["worst_db"] - b["worst_db"]),
            **complex_peak(
                axis, samples[i * 2], samples[i * 2 + 1], radii[i * 2], radii[i * 2 + 1]
            ),
            split_verdict=a["passes"] != b["passes"],
        )
        for i, (a, b) in enumerate(groups)
    ]
    warnings = []
    if any(item["worst_db"] == limit for item in records):
        warnings.append(f"最差值恰在 {limit} dB 门槛上，请复测确认余量。")
    if gap > GAP + 1e-9:
        warnings.append(
            "带内最大间距超过 0.975 MHz。可改用 2390–2490 MHz、201 点并重新校准。"
        )
    if 2402 not in grid or 2480 not in grid:
        warnings.append("缺少带边原始点。请保留 2402 和 2480 MHz 的采样再复测。")
    if any(pair["split_verdict"] for pair in repeats) and not load:
        warnings.append(
            "同一装配的两次扫频跨过 −10 dB 门槛，请固定线缆并重新检查校准。"
        )
    comparison = None
    if load:
        if load != "independent":
            warnings.append(
                "请另用一只在目标频段有指标的 50 Ω 负载复核。回测原校准件只用于排查接触问题。"
            )
        if any(not item["passes"] for item in records):
            warnings.append(
                "负载 S11 高于 −20 dB 筛查线。先检查负载规格、接头、线缆和校准。"
            )
        if len(records) == 1:
            warnings.append("只有一次负载扫频，再独立扫一次核对重复性。")
    elif len(records) == 6:
        comparison = distinguish(*[[r["worst_db"] for r in group] for group in groups])
    recovery = None
    if len(samples) == 6:

        def center(group, i):
            if group[i] is None:
                return None
            return [(x + y) / 2 for x, y in zip(group[i], group[i + 1], strict=True)]

        recovery = complex_peak(
            axis,
            center(samples, 0),
            center(samples, 4),
            center(radii, 0),
            center(radii, 4),
        )
    data = dict(
        kind="synthetic" if synthetic else "load_screen" if load else "file_preflight",
        load_role=load,
        limit_db=limit,
        calibration_verified=False,
        plane=plane,
        reference_ohm=50,
        assignment={},
        project_verified=False,
        model_compared=False,
        points=len(grid),
        range_mhz=[grid[0], grid[-1]],
        in_band=sum(2402 <= f <= 2480 for f in grid),
        interpolated_edges_mhz=[f for f in (2402, 2480) if f not in grid],
        max_gap_mhz=gap,
        band_mhz=[2402, 2480],
        sweeps=records,
        repeat=repeats,
        recovery_gamma=recovery,
        warnings=warnings,
        comparison=comparison,
        next_step="review"
        if warnings
        else ("A" if load else {2: "B", 4: "A2", 6: "ledger"}[len(records)]),
    )
    return SweepSet(data, grid, axis, samples)


def render(data):
    info = (
        "包含 SMA 至 U.FL 转接线，只比较同板变化。"
        if data["plane"] == "SMA"
        else "请确认校准面确实已移至 J1，并保留校准证据。"
    )
    if data["kind"] == "load_screen":
        info = "负载状态按操作者记录。−20 dB 是本次经验筛查线，不能证明仪器精度或校准有效。"
    from bench_report import language

    words = language()
    assessment = data["decision"]
    outcome_text = words["action"][assessment["action"]]
    hints = "".join(
        f"<li>{words['group'][item['where']]} · {words['issue'][item['code']]}</li>"
        for item in assessment["issues"]
        if item["level"] != "note"
    )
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
        summary = f"<p>按三组中位数计算，变化量 {c['improvement_db']:.3f} dB，区分门槛 ±{c['threshold_db']:.3f} dB。请用同板报告补充负载和测量条件后，再判断换件收益。</p>"
    edges = (
        "带边使用复数插值。" if data["interpolated_edges_mhz"] else "两端均有原始频点。"
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>换件前的扫频检查</title>
<style>body{{font:16px/1.6 system-ui;color:#173846;max-width:850px;margin:3em auto;padding:0 15px}}h1{{font-size:1.4em}}table{{border-collapse:collapse;width:100%;white-space:nowrap}}td,th{{padding:9px;border-bottom:1px solid #dde7eb;text-align:left}}div{{overflow:auto}}strong{{color:#994623}}</style>
<small>2402–2480 MHz · 50 Ω · {data["plane"]} · {data["points"]} 点</small><h1>{outcome_text}</h1>
<p>{info} 本次只检查扫频文件，未核验工程、料号或校准记录。</p><p>{words["hint"][assessment["action"]]}</p><ul>{hints}</ul>
<p>带内 {data["in_band"]} 个原始点，最大间距 {data["max_gap_mhz"]:.4f} MHz。{edges}</p>
<div><table><tr><th>装配</th><th>文件</th><th>最差 dB</th><th>频率 MHz</th><th>{data["limit_db"]} dB</th></tr>{rows}</table></div>
<ul>{repeat}</ul>{summary}<a href="check.json">查看复核记录</a></html>"""


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("files", type=Path, nargs="+")
    cli.add_argument("--plane", required=True, choices=("SMA", "J1"))
    cli.add_argument(
        "--load",
        choices=LOAD_ROLES,
        help="Screen a 50 ohm load, separately from board sweeps",
    )
    args = cli.parse_args()
    if args.output.exists() or args.output.is_symlink():
        cli.error("Choose a new directory")
    with outcome(args.output) as status:
        try:
            data = inspect(args.files, args.plane, load=args.load)
        except (OSError, ValueError, ArithmeticError) as exc:
            cli.error(str(exc))
        args.output.mkdir(parents=True)
        save(args.output / "check.json", data)
        (args.output / "index.html").write_text(render(data), encoding="utf8")
        for item in data["warnings"]:
            notice(item)
        status["message"] = data["decision"]["action"]
        print("decision", data["decision"]["action"], "sequence", data["next_step"])
