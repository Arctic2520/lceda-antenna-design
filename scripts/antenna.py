"""Run parameter sets into a new directory. Each case runs in a fresh process."""

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
import time
from pathlib import Path

from planar import NAMES
from screening import converged, plan
from screening import report as screening_report


def save(file, obj):
    file.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf8"
    )


def read(file):
    return json.loads(
        file.read_text(encoding="utf-8-sig"),
        parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)),
    )


def fingerprint(path):
    files = ["input.json", "result.json", "geometry.json", "sweep.csv"]
    return {
        name: hashlib.sha256((path / name).read_bytes()).hexdigest() for name in files
    }


def match_verdict(p, score):
    limit = p.get("s11_limit_db")
    if limit is None:
        return "未指定 S11 门限，仅比较候选。"
    if type(limit) not in (int, float) or not math.isfinite(limit) or limit >= 0:
        raise ValueError("s11_limit_db 应为有限负数，单位 dB。")
    delta = limit - score
    label = "达到门限，余量" if delta >= 0 else "未达到门限，超出"
    return f"最差采样点 S11 为 {score:.2f} dB，要求 ≤ {limit:g} dB。{label} {abs(delta):.2f} dB。"


def verified_case(path):
    from planar import geometry

    if (path / "selection.json").is_file():
        selection = read(path / "selection.json")
        key = selection["case"]
        if not key.startswith("case") or not key[4:].isdigit():
            raise ValueError("Invalid case")
        if (path / "domain.json").exists():
            opt = read(path / "optimization.json")
            if selection.get("verification") != opt or opt["fine"] != key:
                raise ValueError("选择记录与复核算例不符，请重新求解。")
        path = path / key
    elif any((path / f).is_file() for f in ("screening.json", "domain.json")):
        raise ValueError("此目录没有已选方案，请检查几何预检和求解日志。")
    status_path = path.parent / "execution.json"
    if (
        any((path.parent / f).is_file() for f in ("screening.json", "domain.json"))
        and not status_path.is_file()
    ):
        raise ValueError("缺少求解状态，请重新运行。")
    if status_path.is_file() and not any(
        r["case"] == path.name and r["status"] == "complete" for r in read(status_path)
    ):
        raise ValueError("未能确认此候选已完成求解，禁止绘图或引用。")
    marker = path / "checksums.json"
    if status_path.is_file() and not marker.is_file():
        raise ValueError("缺少结果校验值，请重新运行。")
    if marker.exists() and read(marker) != fingerprint(path):
        raise ValueError("Case files changed. Rerun the simulation in a new directory.")
    p, g, r = [read(path / (key + ".json")) for key in ["input", "geometry", "result"]]
    if p["type"] in NAMES and geometry(p) != g:
        raise ValueError("Input and copper geometry differ. Rerun the simulation.")
    if p["type"] != "nfc":
        with (path / "sweep.csv").open() as f:
            rows = list(csv.reader(f))[1:]
        lo, hi = p.get("band_mhz", [p["target_mhz"]] * 2)
        points = [(float(row[0]), float(row[1])) for row in rows]
        if (
            not points
            or points[0][0] > lo + 1e-7
            or points[-1][0] < hi - 1e-7
            or any(not math.isfinite(x) for pt in points for x in pt)
        ):
            raise ValueError("Incomplete sweep")
        scores = [db for freq, db in points if lo - 1e-7 <= freq <= hi + 1e-7]
        if not scores or not math.isclose(max(scores), r["score"], abs_tol=1e-6):
            raise ValueError("Sweep and reported S11 differ. Rerun the simulation.")
    return path, p, g, r


def worker(path):
    p = read(path / "input.json")
    if p["type"] == "patch":
        from patch import solve
    elif p["type"] == "nfc":
        from nfc import solve
    elif p["type"] in NAMES:
        from radio import solve
    else:
        raise ValueError("Unknown model")
    r, g = solve(p, path)
    if p["type"] != "nfc":
        from metrics import loss, margin

        r["mismatch_loss_db"] = loss(r["score"])
        if p.get("band_mhz") and p.get("s11_limit_db") is not None:
            r["detune_margin_mhz"] = margin(
                path / "sweep.csv", p["band_mhz"], p["s11_limit_db"]
            )
    save(path / "result.json", r)
    save(path / "geometry.json", g)
    save(path / "checksums.json", fingerprint(path))


def evaluate(path, p, run_status):
    root = path.parent
    path.mkdir()
    save(path / "input.json", p)
    print(path, flush=True)
    started = time.monotonic()
    with (path / "run.log").open("wb") as log:
        cmd = [
            sys.executable,
            "-B",
            str(Path(__file__).resolve()),
            "--worker",
            str(path.resolve()),
        ]
        try:
            rc = subprocess.run(
                cmd, stdout=log, stderr=subprocess.STDOUT, timeout=1800
            ).returncode
        except subprocess.TimeoutExpired:
            rc = 124
    record = {
        "case": path.name,
        "seconds": round(time.monotonic() - started, 2),
        "exit_code": rc,
    }
    if rc:
        record["status"] = "solver_error"
    elif p["type"] != "nfc" and not converged(
        (path / "run.log").read_text(encoding="utf8", errors="replace")
    ):
        record["status"] = "convergence_unconfirmed"
    else:
        record["status"] = "complete"
    run_status.append(record)
    save(root / "execution.json", run_status)
    if record["status"] != "complete":
        raise RuntimeError(
            f"{path.name} {record['status']}，未生成排名。检查 {path}/run.log 和 doctor.py。"
        )
    _, _, _, r = verified_case(path)
    return r


def run(config, root, plan_only=False):
    p = read(config)
    if "optimization" in p:
        raise ValueError("此配置包含自动优化参数，请用 scripts/optimize.py 运行。")
    scan = p.pop("scan", {})
    rf = p["type"] != "nfc"
    candidates = plan(p, scan)
    if rf:
        match_verdict(p, 0)
        target = p["target_mhz"]
        delta = p["span_fraction"]
        lo, hi = p.get("band_mhz", [target, target])
        if not (
            0 < target
            and 0 < delta < 0.8
            and target * (1 - delta) <= lo <= hi <= target * (1 + delta)
        ):
            raise ValueError("Invalid target or band outside sweep")
    root.mkdir(parents=True)
    save(root / "config.json", p | {"scan": scan})
    save(root / "screening.json", candidates)
    summary = screening_report(candidates)
    (root / "screening.md").write_text(summary, encoding="utf8")
    print(summary, flush=True)
    if not any(row["status"] == "eligible" for row in candidates):
        raise ValueError(
            "没有可行方案。请检查 screening.md，调整板框、净空或天线尺寸。未启动求解器。"
        )
    if plan_only:
        return
    jobs = []
    run_status = []
    for row in candidates:
        if row["status"] != "eligible":
            continue
        path = root / row["case"]
        change = row["parameters"]
        r = evaluate(path, p | change, run_status)
        jobs.append((path, change, r))
    best = min(jobs, key=lambda j: j[2]["score"])
    save(
        root / "selection.json",
        dict(case=best[0].name, parameters=best[1], result=best[2]),
    )
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 5), layout="constrained")
    rows = []
    for path, ch, r in jobs:
        with (path / "sweep.csv").open() as file:
            data = list(csv.reader(file))[1:]
        x = [float(v[0]) for v in data]
        y = [float(v[1 if rf else 2]) for v in data]
        win = path == best[0]
        ax.plot(
            x,
            y,
            label=path.name,
            linewidth=2.6 if win else 1.2,
            marker=None if rf else "o",
        )
        row = [path.name, *ch.values()]
        if rf:
            from metrics import loss

            row += [r[k] for k in ("min_mhz", "min_db", "target_db", "score")]
            row.append(loss(r["score"]))
        else:
            row += [
                r["history"][-1]["uH"],
                r["needed_total_pf"],
                *r["frequencies_mhz"],
                r["score"],
            ]
        rows.append(row)
    header = ["case", *scan] + (
        ["dip_MHz", "dip_dB", "target_dB", "worst_band_dB", "mismatch_loss_dB"]
        if rf
        else [
            "L_uH",
            "required_total_pF",
            *[f"MHz_at_{c}pF_stray" for c in p["stray_pf"]],
            "worst_error_MHz",
        ]
    )
    with (root / "compare.csv").open("w", newline="") as file:
        csv.writer(file).writerows([header, *rows])
    if rf:
        ax.axvline(p["target_mhz"], ls="--", color="grey")
        if "s11_limit_db" in p and p["s11_limit_db"] is not None:
            ax.axhline(p["s11_limit_db"], ls=":", color="#bd5100", label="S11 limit")
        if "band_mhz" in p:
            ax.axvspan(*p["band_mhz"], alpha=0.1)
        ax.set(
            xlabel="Frequency (MHz)",
            ylabel="S11 (dB)",
            title=p["type"].upper() + "  /  openEMS",
        )
    else:
        ax.axhline(p["target_mhz"], ls="--", color="grey")
        ax.set(
            xlabel="Assumed parasitic capacitance (pF)",
            ylabel="LC frequency (MHz)",
            title="Winding sensitivity  /  FastHenry",
        )
    if len(rows) <= 12:
        ax.legend()
    ax.grid(alpha=0.2)
    fig.savefig(root / "curve.png", dpi=150)
    title = NAMES.get(p["type"], "贴片") + "天线扫频" if rf else "线圈电感与谐振初算"
    msg = (
        "按频段内最差采样点的 S11 排序，单位 dB。采用理想导体、等效介质损耗和集总馈电，未计实物馈线、外壳和装配。最低点在边界时应扩大扫频。需加密网格复核。"
        if rf
        else "按各寄生电容假设下最大频差排序，单位 MHz。电容是假设值，FastHenry 只提取导体阻抗。未计邻近金属、芯片动态负载和手机耦合，不能据此推断读距或取电功率。"
    )
    if p.get("copper_model") == "sheet":
        msg = msg.replace("理想导体", "有限电导率薄片")
    report = [
        f"# {title}\n",
        match_verdict(p, best[2]["score"]) + "\n" if rf else "",
        f"仅对几何可行且完成求解的 {len(jobs)} 组排名，排除 {len(candidates) - len(jobs)} 组。详见 [几何检查](screening.md)。\n",
        f"目标 {p['target_mhz']} MHz。当前候选中 {best[0].name} 得分最低。{msg}",
        "\n![参数扫描](curve.png)\n",
        "| " + " | ".join(header) + " |",
        "|" + "---|" * len(header),
    ]
    for row in rows:
        report.append(
            "| "
            + " | ".join(f"{v:.5g}" if type(v) is float else str(v) for v in row)
            + " |"
        )
    report += [
        "",
        "各方案的 input.json、result.json 和 sweep.csv 包含输入、结果及曲线数据。以下数值未经实物测量。",
    ]
    for path, ch, r in jobs:
        if rf:
            report.append(
                f"- {path.name} 频段两端 S11 为 {r['band_edges_db'][0]:.2f} 和 {r['band_edges_db'][1]:.2f} dB，网格 {r['grid']}，目标阻抗 {r['target_R']:.2f} {r['target_X']:+.2f}j Ω。"
                + ("最低点在边界。" if r["edge_min"] else "")
                + (
                    f"目标频率方向性 {r['directivity_dBi']:.2f} dBi。"
                    if "directivity_dBi" in r
                    else ""
                )
            )
        else:
            note = "，".join(
                f"{a['mesh']} 为 {a['uH']:.5f} μH / {a['ohm']:.4f} Ω"
                for a in r["history"]
            )
            report.append(
                f"- {path.name} 截面划分 {note}。"
                + (
                    f"末两档电感相差 {r['L_change_pct']:.2f}%，电阻相差 {r['R_change_pct']:.2f}%。"
                    if len(r["history"]) > 1
                    else "未检查网格收敛。"
                )
            )
    if rf:
        for folder, _, result in jobs:
            report.append(
                f"{folder.name} · mismatch_loss_db {result.get('mismatch_loss_db')} · detune_margin_mhz {result.get('detune_margin_mhz')} · total_efficiency {result.get('total_efficiency')}"
            )
    (root / "report.md").write_text("\n".join(report), encoding="utf8")
    print("Candidate:", best[0], best[2])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(Path(sys.argv[2]))
    else:
        ap = argparse.ArgumentParser()
        ap.add_argument("config", type=Path)
        ap.add_argument("output", type=Path)
        ap.add_argument(
            "--plan-only",
            action="store_true",
            help="Only screen geometry, without launching solvers",
        )
        args = ap.parse_args()
        from outcome import outcome

        with outcome(args.output):
            try:
                run(args.config, args.output.resolve(), args.plan_only)
            except (
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                OSError,
                RuntimeError,
            ) as exc:
                ap.error(str(exc))
