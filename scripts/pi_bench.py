"""Compare a verified 23 mm J1 session with frozen assembly simulations, read only."""

import argparse
import re
from html import escape
from pathlib import Path
from statistics import median

import numpy as np

from antenna import read, save
from bench_ledger import snapshot, verify as verify_ledger
from bench_session import at_limit, digest
from draw import overlap, verify
from outcome import outcome, notice
from pi_board import layout
from pi_network import FREQ, LIMIT_DB, db
from pi_part import PART, predictions
from pi_stability import replay_study, sheet_groups
from product import documents
import pi_repeat

REFERENCE = Path(__file__).resolve().parents[1] / "examples/v1.9"
SETTINGS = {
    "LAYER",
    "PRIMITIVE",
    "RULE",
    "LAYER_PHYS",
    "SILK_OPTS",
    "NET",
    "META",
    "CANVAS",
    "ACTIVE_LAYER",
    "RULE_TEMPLATE",
    "D3_ATTRIBUTE",
    "PREFERENCE",
    "PANELIZE",
}


def manual_geometry(rows):
    """Match the actual isolated copper and hole primitives, allowing both text orientations."""
    g = layout()
    g["fills"] = overlap(g["fills"])
    geometry = {k: [] for k in ("pads", "lines", "vias", "outlines", "fills", "legend")}
    mirrors = set()
    for kind, _, v in rows:
        if kind in SETTINGS:
            continue
        layer, net = v.get("layerId"), v.get("netName")
        if kind == "POLY" and layer == 11 and v.get("polyType") == "NORMAL":
            geometry["outlines"].append(v["path"])
        elif (
            kind == "FILL"
            and v.get("fillStyle") == "SOLID"
            and len(v["path"]) == 1
            and not v.get("isBridgingCopper")
        ):
            geometry["fills"].append([layer, net, v["path"][0]])
        elif kind == "LINE":
            geometry["lines"].append(
                [net, layer, v["startX"], v["startY"], v["endX"], v["endY"], v["width"]]
            )
        elif kind == "VIA" and v.get("viaType") == "NORMAL":
            geometry["vias"].append(
                [net, v["centerX"], v["centerY"], v["holeDiameter"], v["viaDiameter"]]
            )
        elif kind == "PAD":
            pad = v["defaultPad"]
            if (
                pad["padType"] != "RECT"
                or pad.get("radius") != 0
                or v["padAngle"] != 0
                or v["hole"] is not None
                or v["padOffsetX"] != 0
                or v["padOffsetY"] != 0
                or v.get("specialPad")
                or v["padType"] != "NORMAL"
            ):
                raise ValueError("Modified 0603 or J1 pad")
            geometry["pads"].append(
                [layer, net, v["centerX"], v["centerY"], pad["width"], pad["height"]]
            )
        elif kind == "STRING" and layer == 4 and type(v.get("mirror")) is bool:
            mirrors.add(v["mirror"])
            geometry["legend"].append([layer, v["x"], v["y"], v["text"], False])
        else:
            raise ValueError("Unreviewed feature in hand-soldered fixture: " + kind)
    verify(g, geometry)
    if len(mirrors) != 1:
        raise ValueError("Mixed legend orientation")
    return "legacy" if mirrors.pop() else "RevB"


def manual_project(project):
    if project.suffix.lower() != ".eprj3":
        raise ValueError("Expected the 23 mm manual fixture folder project")
    files = list((project.parent / "pcb").glob("*.epcb2"))
    if len(files) != 1:
        raise ValueError("Expected a single PCB")
    boards = [
        rows
        for d, rows in documents(files[0].read_text("utf-8-sig"))
        if d["docType"] == "PCB"
    ]
    if len(boards) != 1:
        raise ValueError("Expected a single PCB document")
    return manual_geometry(boards[0])


def reason(meta, *, terminal=False):
    if meta["kind"] != "measurement":
        return "synthetic"
    if any(row["manifest"].get("plane") != "J1" for row in meta["evidence"]):
        return "adapter_included"
    c = meta["change"]
    if terminal:
        from pi_catalog import match

        return None if match(c) else "other_component"
    if (
        c["site"] != "S1"
        or c["part_number"].strip().upper() != PART + "D"
        or not re.fullmatch(r"1\.50*\s*pf", c["after"].strip(), re.I)
        or not re.fullmatch(r"(?:±|\+/-)?\s*0?\.10*\s*pf", c["tolerance"].strip(), re.I)
    ):
        return "other_component"
    return None


def on_grid(ledger, meta):
    """Keep the measured extrema in the ledger. Resample complex gamma for this comparison only."""
    grid = FREQ / 1e6
    groups = {k: [] for k in ("A", "B", "A2")}
    differences, changed, gaps, counts = [], [], [], []
    for label, name, f, g, raw in pi_repeat.sweeps(ledger, meta):
        n = int(((grid[0] <= f) & (f <= grid[-1])).sum())
        if n < 3 or f[0] > grid[0] or f[-1] < grid[-1]:
            raise ValueError("Sweep must bracket the simulation band")
        counts.append(n)
        # Include the actual bracketing intervals at both band edges.
        gaps.append(float(np.diff(f)[(f[:-1] < grid[-1]) & (f[1:] > grid[0])].max()))
        peak = at_limit(float(db(np.interp(grid, f, g)).max()), LIMIT_DB)
        groups[label].append(peak)
        differences.append(abs(peak - raw))
        if (peak <= LIMIT_DB) != (raw <= LIMIT_DB):
            changed.append(name)
    checks = dict(
        minimum_raw_points=min(counts),
        maximum_source_gap_mhz=max(gaps),
        target_spacing_mhz=float(round(grid[1] - grid[0], 9)),
        maximum_peak_change_db=max(differences),
        changed_verdicts=changed,
    )
    return {k: median(v) for k, v in groups.items()}, checks


def offsets(raw, simulated):
    return {
        key: dict(
            direct_db=a,
            series_db=b,
            direct_residual_db=raw["A"] - a,
            series_residual_db=raw["B"] - b,
            improvement_residual_db=(raw["A"] - raw["B"]) - (a - b),
        )
        for key, (a, b) in simulated.items()
    }


def evaluate(ledger, project, *, terminal=False):
    meta = verify_ledger(ledger, project)
    manifest = meta["evidence"][0]["manifest"]
    status = reason(meta, terminal=terminal)
    result = dict(
        kind=meta["kind"],
        source="verified_ledger",
        plane=manifest["plane"],
        project_sha256=manifest["project_sha256"],
        session_sha256=digest(ledger / "checksums.json"),
        band_mhz=meta["band_mhz"],
        reference_ohm=meta["reference_ohm"],
        change=meta["change"],
        repeatability=meta["state"],
        improvement_db=meta["improvement_db"],
        threshold_db=meta["threshold_db"],
        warnings=meta["warnings"],
        original_worst_db={k: median(v) for k, v in meta["groups"].items()},
        original_passes_all=meta["passes_all"],
        recovery_drift_db=meta["recovery_drift_db"],
        repeat_range_db=meta["repeat_range_db"],
        assignment={},
        automatic_validation=False,
        status=status or "board_comparison",
        repeat_curves=pi_repeat.compare(ledger, meta),
        differences={},
    )
    if status:
        return result
    result["legend"] = manual_project(project)
    if terminal:
        import pi_sensitivity
        from pi_catalog import NETWORK, REFERENCE as nominal, match, stored
        from pi_convergence import GRIDS

        model = match(meta["change"])
        prediction = stored()
        scenarios = pi_sensitivity.ranking(pi_sensitivity.stored())
        scenario = next(row for row in scenarios if row["model"] == model)
        if scenario["status"] != "screened":
            result["warnings"] = [*result["warnings"], "component_sensitivity_review"]
        controls = read(NETWORK / "study.json")
        if digest(NETWORK / "study.json") != prediction["study_sha256"]:
            raise ValueError("Terminal study changed")
        estimates = prediction["models"][model]
        predicted = {
            g: (
                controls["runs"][g]["cases"]["direct"]["fullwave_db"],
                estimates[g]["worst_db"],
            )
            for g in GRIDS
        }
        result.update(
            component_model=model,
            component_sensitivity=scenario,
            sensitivity_sha256=digest(pi_sensitivity.ARCHIVE),
            nominal_sha256=digest(nominal),
            tolerance_verified=False,
            study_sha256=prediction["study_sha256"],
            source_model="terminal_nominal_prediction_and_direct_fullwave",
        )
        return compare_grid(ledger, project, meta, result, predicted)
    study = replay_study(REFERENCE)
    aggregate = read(REFERENCE / "study.json")
    part = predictions(
        aggregate.get("component"),
        controls_pass=study["sheet_controls_pass"],
        groups=sheet_groups(study["runs"]),
    )
    if not part:
        result["status"] = "model_blocked"
        return result
    if study["use"] != "circuit_screening":
        result["status"] = "grid_sensitivity"
        result["warnings"] = [*result["warnings"], "separate_grid_predictions"]
    predicted = {
        k: (
            read(REFERENCE / k / "review.json")["cases"]["direct"]["fullwave_db"],
            part[k],
        )
        for k in sheet_groups(study["runs"])
    }
    result.update(
        source_model="stored_component_prediction_and_direct_fullwave",
        study_sha256=digest(REFERENCE / "study.json"),
    )
    return compare_grid(ledger, project, meta, result, predicted)


def compare_grid(ledger, project, meta, result, predicted):
    measured, sampling = on_grid(ledger, meta)
    if sampling["maximum_source_gap_mhz"] > sampling["target_spacing_mhz"] + 1e-9:
        result["warnings"] = [*result["warnings"], "coarser_source_intervals"]
    if sampling["changed_verdicts"]:
        result["warnings"] = [*result["warnings"], "resampling_changed_verdict"]
    if snapshot(project, demo=False) != result["project_sha256"] or result[
        "session_sha256"
    ] != digest(ledger / "checksums.json"):
        raise ValueError("Project or ledger changed during comparison")
    result.update(
        grid_points=len(FREQ),
        common_grid_db=measured,
        sampling=sampling,
        differences=offsets(measured, predicted),
    )
    return result


MESSAGES = {
    "board_comparison": "同板 J1 与仿真对照",
    "synthetic": "合成示例，仅检查台账流程",
    "adapter_included": "校准面在 SMA 端，保留带转接线的同板结果",
    "other_component": "装配与已建模的串联电容不同，保留同板结果",
    "model_blocked": "未取得经过对照的整板预测",
    "grid_sensitivity": "不同网格的预测有差异，分别列出同板结果",
}


def render(result):
    r = result
    label = MESSAGES[r["status"]]
    note = "合成数据" if r["kind"] == "synthetic" else "用户导入的扫频"

    def row(items):
        return "<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in items) + "</tr>"

    groups = ["A", "B", "A2"]
    raw = row([f"{r['original_worst_db'][k]:.3f}" for k in groups])
    raw += row(
        ["各次达标" if r["original_passes_all"][k] else "有未达标记录" for k in groups]
    )
    part = r["change"]
    body = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{label}</title><style>body{{max-width:850px;margin:4em auto;padding:0 18px;color:#193946;font:16px/1.7 system-ui}}
h1{{font-size:1.8em;line-height:1.3}}h2{{font-size:1.2em}}small{{color:#17665c}}div{{overflow:auto}}
table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}th,td{{padding:9px;text-align:left;border-bottom:1px solid #dce8e8}}
th{{background:#eef6f5}}code,p{{overflow-wrap:anywhere}}svg{{display:block;width:100%;min-width:570px;font:15px system-ui;fill:#244954}}table{{min-width:490px}}</style>
<small>{note} · {escape(r["plane"])} · 50 Ω · 2402–2480 MHz</small>
<h1>{label}</h1><p>{escape(part["site"])} 换成 {escape(part["part_number"])}，标称 {escape(part["after"])}，容差 {escape(part["tolerance"])}。</p>
<h2>原始复测的整板带内最差 S11 中位数，单位 dB</h2>
<div><table><tr><th>A 直连</th><th>B 换件</th><th>A2 恢复</th></tr>{raw}</table></div>
<p>每次扫频都按 −10 dB 判断。组内最大极差 {r["repeat_range_db"]:.3f} dB，恢复直连漂移 {r["recovery_drift_db"]:.3f} dB。</p>
<p>改善量 {r["improvement_db"]:.3f} dB，重复性和恢复漂移门槛 ±{r["threshold_db"]:.3f} dB。正值表示换件后反射减小。</p>"""
    verdict = {
        "improved": "可区分的改善",
        "worse": "可区分的恶化",
        "indistinguishable": "差值未越过重复性门槛，无法区分",
    }
    if r["kind"] == "synthetic":
        body += f"<p>合成输入的计算结果为{verdict[r['repeatability']]}。这份记录仅用于演示，未测量实板。</p>"
    else:
        body += f"<p>同板复测结论为{verdict[r['repeatability']]}。</p>"
    if "at_band_limit" in r["warnings"]:
        body += "<p>最差值恰在 −10 dB 门槛上，请复测确认余量。</p>"
    if "split_band_verdict" in r["warnings"]:
        body += "<p>同一装配有扫频分布在 −10 dB 两侧，请核对校准并复测。</p>"
    body += pi_repeat.chart(r["repeat_curves"])
    if r["differences"]:
        lines = ""
        names = {
            "sheet-base": "常规网格",
            "sheet-fine": "加密网格",
            "sheet-confirm": "复核网格",
            "thirds": "端口三等分",
            "quarters": "端口四等分",
            "fifths": "端口五等分",
        }
        for k in r["differences"]:
            label = names[k]
            item = r["differences"][k]
            lines += row(
                [label]
                + [
                    f"{item[key]:.3f}"
                    for key in (
                        "direct_db",
                        "series_db",
                        "direct_residual_db",
                        "series_residual_db",
                        "improvement_residual_db",
                    )
                ]
            )
        body += f"""<h2>统一频点后的对照，单位 dB</h2>
<p>对复反射系数插值到 81 个仿真频点。A 为 {r["common_grid_db"]["A"]:.3f} dB，B 为 {r["common_grid_db"]["B"]:.3f} dB。原始复测结论保持不变。</p>
<div><table><tr><th>模型</th><th>A 全波</th><th>B 器件仿真</th><th>A 差值</th><th>B 差值</th><th>改善量差值</th></tr>{lines}</table></div>
<p>差值为同板复测减去仿真。A 用理想铜桥，B 取已记录的厂商电容模型整板预测。J1 采用简化馈电，差值还会受接口、焊接、板材和放置环境影响。</p>"""
        if "component_sensitivity" in r:
            item = r["component_sensitivity"]
            body += f"""<h2>同一型号的容量扰动</h2><p>{escape(item["model"])} 仅改变容量 ±0.1 pF，保留其余串联阻抗。区间最差 S11 为 {item["worst_db"]:.3f} dB。网格差异的采样峰值为 {item["sampled_spread_db"]:.4f} dB，位于 {item["spread_pf"]:.4f} pF，上界为 {item["spread_bound_db"]:.4f} dB。此项单列，实物误差仍按标称预测对照。不能据此反推焊上去的电容值。</p>"""
            if "component_sensitivity_review" in r["warnings"]:
                body += "<p><strong>容量扰动未通过全部筛选条件。</strong>请保留三档数值，复核同板重复性与元件信息。</p>"
        check = r["sampling"]
        body += f"""<p>各次原始扫频带内至少有 {check["minimum_raw_points"]} 个采样点，覆盖带边在内的最大原始间距为 {check["maximum_source_gap_mhz"]:.3f} MHz。统一频点后，单次带内最差值最多变化 {check["maximum_peak_change_db"]:.3f} dB。</p>"""
        if "coarser_source_intervals" in r["warnings"]:
            body += "<p>部分原始间距大于 0.975 MHz。插值无法恢复未采集的细节。</p>"
        if check["changed_verdicts"]:
            changed = escape("、".join(check["changed_verdicts"]))
            body += f"<p><strong>{changed}</strong> 在统一频点后跨过 −10 dB 门槛。以原始扫频判定，建议在变化处加密复测。</p>"
    if "separate_grid_predictions" in r["warnings"]:
        body += (
            "<p>网格复核未通过。请保留各档结果，不能挑选更接近实测的一档作为结论。</p>"
        )
    if "review_connector_wear" in r["warnings"]:
        body += "<p>请复核连接器磨损及插拔重复性。</p>"
    return (
        body
        + f"""<p>这份报告不自动判定模型通过，也不生成换件单。</p><p>工程摘要 <code>{r["project_sha256"]}</code></p></html>"""
    )


def run(ledger, project, out, *, terminal=False):
    if (
        out.exists()
        or out.is_symlink()
        or any(
            out.resolve().is_relative_to(a.resolve()) for a in [ledger, project.parent]
        )
    ):
        raise ValueError("Select a new output outside the session and project")
    with outcome(out):
        result = evaluate(ledger, project, terminal=terminal)
        if result["status"] != "board_comparison":
            notice(MESSAGES[result["status"]])
        out.mkdir(parents=True)
        pi_repeat.save_csv(out / "repeat.csv", result["repeat_curves"])
        save(out / "comparison.json", result)
        (out / "index.html").write_text(render(result), encoding="utf8", newline="\n")
        return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ledger", type=Path)
    ap.add_argument("project", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument(
        "--terminal",
        action="store_true",
        help="Use the three refined grids and reviewed GRM catalog",
    )
    args = ap.parse_args()
    print(run(args.ledger, args.project, args.output, terminal=args.terminal)["status"])
