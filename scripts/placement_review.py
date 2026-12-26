"""Review exact copy-only copper edits and the RF evidence that permits them."""

import hashlib
import json
from html import escape
from pathlib import Path
from antenna import read, save, fingerprint
from pcb_copy import proposed
from pcb_source import mm
from product import SIDES, board_data, render


def digest(data):
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def file_sum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_preview(board, design, win, plan, g, evidence, config_bytes=None, *, ranking):
    changes = proposed(board, plan, g)
    return preview_record(
        design, win, plan, g, digest(evidence), config_bytes, changes, ranking
    )


def preview_record(design, win, plan, g, evidence_hash, config_bytes, changes, ranking):
    """Bind the board, every trial and the exact new copper to one approval."""
    body = dict(
        schema=1,
        source_sha256=design["source_hash"],
        config_sha256=digest(design["config"]),
        config_file_sha256=config_bytes,
        plan_sha256=digest(design),
        candidate=win,
        ranking_sha256=digest(ranking),
        plan=plan,
        geometry_sha256=digest(g),
        copper_sha256=digest(changes),
        additions=changes,
        evidence_sha256=evidence_hash,
        limit_db=design["config"]["common"]["s11_limit_db"],
        band_mhz=design["config"]["common"]["band_mhz"],
    )
    return dict(**body, approval_sha256=digest(body))


def approval_details(preview):
    fields = (
        "source_sha256",
        "config_sha256",
        "copper_sha256",
        "evidence_sha256",
        "limit_db",
        "band_mhz",
        "approval_sha256",
    )
    row = preview["candidate"]
    result = {k: preview[k] for k in fields}
    result.update({k: row[k] for k in ("id", "type", "edge", "offset_mm", "worst_db")})
    return dict(
        **result,
        additions=len(preview["additions"]),
        removals=len(preview["plan"]["remove"]),
    )


def evidence_digest(root, rows):
    items = {}
    for row in rows:
        folder = root / row["id"]
        log = folder / "execution.json"
        items[row["id"]] = file_sum(log)
        records = read(log)
        for key in row["cases"]:
            here = folder / key
            expected = read(here / "checksums.json")
            if expected != fingerprint(here) or not any(
                e["case"] == key and e["status"] == "complete" for e in records
            ):
                raise ValueError("Solver evidence changed during review")
            items[row["id"] + "/" + key] = dict(
                files=expected, log=file_sum(here / "run.log")
            )
    return items


def confirm(token, replay, preview, evidence, config):
    """Never use proposed shapes or scores supplied by the caller as instructions."""
    if not replay or not token or preview is None:
        raise ValueError(
            "Inspect index.html first, then use --replay and --confirm-preview"
        )
    if (
        token != preview["approval_sha256"]
        or read(replay / "preview.json") != preview
        or digest(read(replay / "ranking.json")) != preview["ranking_sha256"]
        or evidence_digest(replay, read(replay / "ranking.json")) != evidence
        or digest(read(replay / "plan.json")) != preview["plan_sha256"]
        or (config and file_sum(config) != preview["config_file_sha256"])
    ):
        raise ValueError(
            "Approval no longer matches the board, configuration, copper or solver records"
        )


def overlay(board, preview):
    def box(x, y, w, h, color, tooltip):
        return (
            f'<rect x="{x:.5f}" y="{y:.5f}" width="{w:.5f}" height="{h:.5f}" '
            f'fill="{color}"><title>{escape(tooltip)}</title></rect>'
        )

    parts = [
        f'<svg viewBox="0 0 {board.w} {board.h}" role="img" aria-label="原工程与拟添加铜形">',
        box(0, 0, board.w, board.h, "#102b37", "板框"),
    ]
    for key, (layer, net, x, y, w, h) in sorted(
        board.copper.items(), key=lambda kv: kv[1][0]
    ):
        parts.append(
            box(
                x,
                y,
                w,
                h,
                "#285d63" if layer == 1 else "#6495dc",
                f"L{layer} {net} {key}",
            )
        )
    for k, data in preview.get("additions", []) if preview else []:
        if k == "FILL":
            _, x, y, w, h, *_ = data["path"][0]
            parts.append(
                box(
                    mm(x) - board.x,
                    mm(-y) - board.y,
                    mm(w),
                    mm(h),
                    "#ffd27f",
                    "新增顶层铜形",
                )
            )
        elif k == "PAD":
            x = mm(data["centerX"]) - board.x
            y = mm(-data["centerY"]) - board.y
            a = mm(data["defaultPad"]["width"]) / 2
            parts.append(
                f'<circle cx="{x}" cy="{y}" r="{a}" fill="#fff5ca"><title>{escape(data["num"])}</title></circle>'
            )
    return "".join(parts) + "</svg>"


STATES = {
    "plan": "待仿真",
    "no_geometry": "没有可用的板边组合",
    "goal_missed": "最差工况未达标",
    "unstable": "仿真稳定性待复核",
    "simulation_only": "该结构仅支持仿真",
    "pending": "已通过仿真，待确认铜形",
    "verified": "副本已通过回读与 DRC",
    "declined": "已取消落图",
    "approval_changed": "确认与本轮预览不一致",
    "unverified": "副本未完成核验",
}

FOLLOW_UP = {
    "plan": "先核对板边与参考地，确认求解预算后再启动仿真。",
    "no_geometry": "查看板边图中的最近铜形与未解析对象，核对预留空间、参考地和板框。",
    "goal_missed": "查看最坏工况，再调整走线长度、偏移或净空并重新求解。原板保持不变。",
    "unstable": "检查谷点是否落在扫频边缘，复核网格和空气域。稳定性通过前请勿落图。",
    "simulation_only": "需先核实该结构的馈电和接地方式，当前只保留仿真结果。",
    "pending": "核对下方铜形、馈点与原工程摘要，确认后才能生成副本。",
    "declined": "保留仿真记录。如需另做副本，先重新核对本次预览。",
    "approval_changed": "未写入副本。检查源工程、配置和求解记录，重新预览并确认本次铜形。",
    "unverified": "打开 status.json 查看错误，检查编辑器回读与 DRC。不要使用未核验目录打样。",
    "verified": "查看变更清单与回读，确认保留的走线和新增测试焊盘。射频指标为仿真值。",
}


def publish(
    out, board, design, budget, stage, rows=(), preview=None, changes=None, mode="solve"
):
    status = STATES[stage]
    accepted = preview is not None
    if accepted:
        save(out / "preview.json", preview)
    edges = board.inspect()
    [inspection] = board_data(board.project, depth=8)
    save(out / "board.json", inspection)
    (out / "board.html").write_text(render(inspection), encoding="utf8")
    win = rows[0] if rows else None
    checked_cases = sum(len(row["cases"]) for row in rows)
    reused = checked_cases if mode == "replay" else 0
    if mode == "resume":
        reused = sum(
            item.get("reused") is True
            for row in rows
            for item in read(out / row["id"] / "execution.json")
            if item["case"] in row["cases"] and item["status"] == "complete"
        )
    info = dict(
        stage=stage,
        mode=mode,
        source_sha256=design["source_hash"],
        project_sha256=inspection["project_sha256"],
        depth_mm=inspection["depth_mm"],
        edges=inspection["edges"],
        unresolved=inspection["unresolved"],
        unresolved_items=inspection["unresolved_items"],
        next_step=FOLLOW_UP[stage],
        geometry_check=edges,
        geometry_candidates=len(design["viable"]),
        geometry_rejections=len(design["rejected"]),
        solves_upper_bound=budget,
        verified_cases=checked_cases,
        reused_cases=reused,
        new_solves=checked_cases - reused,
        selected=win["id"] if accepted else None,
        confirmation=approval_details(preview) if accepted else None,
        copy_verified=stage == "verified",
        changes=changes,
    )
    save(out / "decision.json", info)
    common = design["config"]["common"]
    sides = "".join(
        f"<tr><th>{name}</th><td>{inspection['edges'][e]['count']}</td><td>{edges['edges'][e]['strip_mm']:g} mm</td>"
        f"<td>{sum(x['edge'] == e for x in design['viable'])}</td>"
        f"<td>{sum(x['edge'] == e for x in design['rejected'])}</td></tr>"
        for e, name in SIDES.items()
    )
    reasons = "".join(
        f"<li>{escape(q['id'])} · {SIDES[q['edge']]} · {escape(q['type'])} · {q['offset_mm']:g} mm　{escape(q['reason'])}</li>"
        for q in design["rejected"]
    )

    def describe(item):
        structures = design["config"]["structures"]
        shape = structures[int(item["id"][1:]) % len(structures)]
        tail = f" · 尾段 {shape['tail_mm']:g} mm" if "tail_mm" in shape else ""
        return f"{item['id']} · {item['type'].upper()}{tail}"

    trials = []
    for row in rows:
        state = (
            "初筛停止"
            if len(row["cases"]) == 1 and not row["passed"]
            else "未达标"
            if not row["passed"]
            else "数值待核"
            if not row["stability"]["converged"]
            else "通过"
        )
        worst = max((k for k in row["cases"] if k != "cover"), key=row["cases"].get)
        check = row["stability"]
        if "shift_percent" in check:
            spread = f"{check['shift_percent']:.3f}% / {check['spread_db']:.3f} dB"
        else:
            spread = "初筛未过" if len(row["cases"]) == 1 else "请扩展扫频"
        trace = "".join(
            f"<li>{escape(name)}　{score:.3f} dB</li>"
            for name, score in row["cases"].items()
        )
        trials.append(
            f"<tr><th><details><summary>{describe(row)} · {len(row['cases'])} 组</summary><ul>{trace}</ul></details></th>"
            f"<td>{SIDES[row['edge']]} · {row['offset_mm']:g} mm<br>馈线 {row['feed_mm']:g} mm</td>"
            f"<td>{row['worst_db']:.2f} dB</td><td>{escape(worst)}</td><td>{spread}</td><td>{state}</td></tr>"
        )
    title = "候选结果" if win else "候选预检"
    if accepted:
        stability = win["stability"]
        detail = (
            f"<p>{describe(win)} · {SIDES[win['edge']]}。新增 {len(preview['additions'])} 个图元，移除 {len(preview['plan']['remove'])} 个。"
            "金色为新增顶层铜，浅色圆点为测试端子，蓝色为原底层铜。</p>"
            f"<p>最差 S11 为 {win['worst_db']:.2f} dB。谷点漂移 {stability['shift_percent']:.3f}%，复核极差 {stability['spread_db']:.3f} dB。</p>"
            "<p>此板以短路臂接地，采用测试端子，未连接收发器。</p>"
            f"<p>铜形确认摘要</p><code>{preview['approval_sha256']}</code>"
            '<p><a href="preview.json">查看逐项坐标与核对摘要</a></p>'
        )
    else:
        detail = "<p>保持原工程不变。当前没有待写入的铜形。</p>"
    if stage == "verified":
        detail = detail.replace("铜形确认摘要", "本次落图确认摘要")
    if stage == "declined":
        detail = "<p><b>本次已取消，未写入 PCB。下方是保留的仿真方案。</b></p>" + detail
    if changes:
        detail += f'<p>保留 {changes["preserved_lines"]} 段原走线。<a href="placement/changes.svg">铜形对比</a> · <a href="placement/readback.json">重开回读</a> · <a href="placement/diff.json">变更清单</a></p>'
    origin = {
        "solve": "本轮求解",
        "plan": "几何计划",
        "replay": "存档复核",
        "resume": "续算复核",
    }[mode]
    html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>天线选型与铜形复核</title><style>
*{{box-sizing:border-box}}body{{background:#f2f6f8;font:16px/1.6 system-ui;color:#173743;margin:0}}
main{{max-width:1060px;margin:auto;padding:24px}}header,section{{background:white;border:1px solid #d8e3e9;border-radius:15px;padding:22px;margin-bottom:18px}}
header{{background:#123441;color:#fff}}h1,h2,p{{margin:0 0 10px}}h1{{font-size:1.7rem}}h2{{font-size:1.1rem}}
header p{{color:#96e6d4}}.pair{{display:grid;grid-template-columns:2fr 3fr;gap:20px}}svg{{width:100%;height:380px;background:#102b37;border-radius:10px}}
table{{width:100%;border-collapse:collapse}}td,th{{padding:7px;text-align:left;border-bottom:1px solid #e4edf2}}code,li{{overflow-wrap:anywhere}}a,summary{{color:#006856}}summary{{cursor:pointer}}section{{overflow:auto}}
@media(max-width:650px){{main{{padding:10px}}.pair{{display:block}}svg{{height:320px}}section{{padding:14px}}table{{font-size:14px}}}}
</style><main>
<header><p>{origin}　/　{common["band_mhz"][0]:g}–{common["band_mhz"][1]:g} MHz　/　S11 ≤ {common["s11_limit_db"]:g} dB</p>
<h1>{status}</h1>{board.w:g} × {board.h:g} mm　·　{info["geometry_candidates"]} 组几何可行　·　{info["verified_cases"]} 组求解记录　·　求解预算上限 {budget} 次
<div>本轮新算 {info["new_solves"]} 组，复用 {reused} 组。</div></header>
<section class="pair">{overlay(board, preview)}<div><h2>铜形与工程副本</h2>{detail}
<details><summary>原工程 SHA-256</summary><p>板边检查 · 工程描述与 PCB 文档</p><code>{info["project_sha256"]}</code>
<p>落图确认 · 工程目录内全部文件</p><code>{info["source_sha256"]}</code></details></div></section>
<section><h2>四边检查</h2><p>{info["next_step"]}</p>
<p><a href="board.html">按板边和图层定位图元</a> · 未解析 {info["unresolved"]} 个 · <a href="board.json">检查记录</a></p>
<table><thead><tr><th>位置</th><th>8 mm 内图元</th><th>整边空带</th><th>可仿真</th><th>排除</th></tr></thead>{sides}</table>
<details><summary>查看排除原因（{len(design["rejected"])}）</summary><ul>{reasons}</ul></details></section>
<section><h2>{title}</h2><p>先检查全带和网格稳定性，再比较双向平移余量。所有可选项都有总效率时，才以效率打破并列。盖板结果单列。</p>
<p>展开编号可查看各工况。谷点漂移须小于 0.5%，最差值极差须小于 1 dB。</p>
<div class="scroll"><table style="min-width:740px"><thead><tr><th>编号</th><th>位置与偏移</th><th>最差 S11</th><th>最坏工况</th><th>漂移 / 极差</th><th>复核</th></tr></thead>{"".join(trials)}</table></div>
<p><a href="plan.json">几何计划</a> · <a href="decision.json">决策依据</a></p></section></main></html>"""
    Path(out, "index.html").write_text(html, encoding="utf8")
    return info
