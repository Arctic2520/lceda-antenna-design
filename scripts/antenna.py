"""Run parameter sets into a new directory. Each case runs in a fresh process."""

import argparse
import csv
import hashlib
import itertools
import json
import math
import subprocess
import sys
from pathlib import Path

from planar import NAMES, SCAN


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


def verified_case(path):
    from planar import geometry

    if (path / "selection.json").is_file():
        key = read(path / "selection.json")["case"]
        if not key.startswith("case") or not key[4:].isdigit():
            raise ValueError("Invalid case")
        path = path / key
    marker = path / "checksums.json"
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
    save(path / "result.json", r)
    save(path / "geometry.json", g)
    save(path / "checksums.json", fingerprint(path))


def run(config, root):
    p = read(config)
    scan = p.pop("scan", {})
    rf = p["type"] != "nfc"
    allowed = (
        {"feed_x_mm", "length_mm", "width_mm"}
        if rf
        else {"turns", "gap_mm", "trace_mm", "margin_mm", "added_pf"}
    )
    if p["type"] in SCAN:
        allowed = SCAN[p["type"]]
    if "path_mm" in p:
        allowed = {"added_pf"}
    if not set(scan) <= allowed or not 1 <= math.prod(map(len, scan.values())) <= 64:
        raise ValueError("Review scan keys / size")
    if rf:
        target = p["target_mhz"]
        delta = p["span_fraction"]
        lo, hi = p.get("band_mhz", [target, target])
        if not (
            0 < target
            and 0 < delta < 0.8
            and target * (1 - delta) <= lo <= hi <= target * (1 + delta)
        ):
            raise ValueError("Invalid target or band outside sweep")
    if p["type"] in NAMES:
        from planar import geometry

        for v in itertools.product(*scan.values()):
            geometry(p | dict(zip(scan, v)))
    root.mkdir(parents=True)
    save(root / "config.json", read(config))
    jobs = []
    for i, values in enumerate(itertools.product(*scan.values())):
        path = root / f"case{i:02d}"
        path.mkdir()
        change = dict(zip(scan, values))
        save(path / "input.json", p | change)
        print(path, change, flush=True)
        with (path / "run.log").open("wb") as log:
            cmd = [
                sys.executable,
                "-B",
                str(Path(__file__).resolve()),
                "--worker",
                str(path.resolve()),
            ]
            rc = subprocess.run(
                cmd, stdout=log, stderr=subprocess.STDOUT, timeout=1800
            ).returncode
        if rc:
            raise RuntimeError(f"Failed case, inspect {path}/run.log")
        if (
            rf
            and "runfdtd: end-criteria of -40.00db reached"
            not in (path / "run.log").read_text(errors="replace").lower()
        ):
            raise RuntimeError(
                f"Check solver termination in {path}/run.log before ranking"
            )
        r = read(path / "result.json")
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
            row += [r[k] for k in ("min_mhz", "min_db", "target_db", "score")]
        else:
            row += [
                r["history"][-1]["uH"],
                r["needed_total_pf"],
                *r["frequencies_mhz"],
                r["score"],
            ]
        rows.append(row)
    header = ["case", *scan] + (
        ["dip_MHz", "dip_dB", "target_dB", "worst_band_dB"]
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
    report = [
        f"# {title}\n",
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
    (root / "report.md").write_text("\n".join(report), encoding="utf8")
    print("Candidate:", best[0], best[2])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(Path(sys.argv[2]))
    else:
        ap = argparse.ArgumentParser()
        ap.add_argument("config", type=Path)
        ap.add_argument("output", type=Path)
        args = ap.parse_args()
        run(args.config, args.output.resolve())
