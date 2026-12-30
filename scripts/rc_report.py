"""Static offline acceptance summary, linked only to completed local artifacts."""

from html import escape
import json
from pathlib import Path
import re


def render(result):
    status = result["status"]
    titles = {
        "full": "完整离线检查通过",
        "partial": "基础流程通过，部分环境待补",
        "failed": "有检查未通过",
    }
    words = {
        "passed": "通过",
        "missing": "缺少依赖",
        "failed": "未通过",
        "not_requested": "未指定",
    }
    ready = {r["key"] for r in result["checks"] if r["status"] == "passed"}
    links = [("check.json", "完整记录")]
    for task, path, name in (
        ("skill", "lceda-antenna-design/assets/sweep.html", "打开离线扫频页"),
        ("cli", "report/index.html", "同板报告示例"),
        ("cli", "batches/index.html", "分批复查示例"),
        ("engineering", "review/index.html", "工程与仿真回放"),
        ("mcp", "host.json", "授权事件"),
    ):
        if task in ready:
            links.append((path, name))
    nav = "".join(f'<a href="{p}">{n}</a>' for p, n in links)
    details = []
    for step in result["checks"]:
        label = step["status"]
        hint = f"<p>{escape(step['fix'])}</p>" if step["fix"] else ""
        details.append(
            f'<li><strong>{escape(step["name"])}</strong><b class="{label}">{words[label]}</b>'
            f"<div>{escape(step['detail'])}{hint}</div></li>"
        )
    cases = ""
    if result["scenarios"]:
        # Static HTML is readable without script execution.
        text = (Path(__file__).resolve().parents[1] / "assets/sweep.html").read_text(
            encoding="utf8"
        )
        terms = json.loads(
            re.search(r'<script id="bench-labels"[^>]*>(.*?)</script>', text, re.S)[1]
        )
        labels = {
            "keep": "直连达标",
            "candidate": "直连未达标",
            "calibration": "校准件回测",
            "motion": "相位突变",
            "restore": "缺少恢复组",
            "complete": "换件有效",
            "partial": "改善但未达标",
            "small": "改善量小",
            "worse": "换件后变差",
            "drift": "恢复漂移",
        }
        rows = []
        for case in result["scenarios"]:
            key = case["example"]
            action = escape(terms["action"][case["action"]])
            service = " · ".join(
                escape(terms["issue"].get(code, code)) for code in case["reasons"]
            )
            detail = f"<p>{service}</p>" if service else ""
            rows.append(
                f'<a class="card" href="checks/{key}/index.html"><strong>{labels[key]}</strong>'
                f"<span>{action} ↗</span>{detail}</a>"
            )
        cases = (
            '<h2>合成案例与预检清单</h2><div class="cards">' + "".join(rows) + "</div>"
        )
    snapshot = result.get("source_snapshot")
    marks = (
        ("<p>安装资源摘要　<code>" + escape(snapshot) + "</code></p>")
        if snapshot
        else ""
    )
    if result.get("archive"):
        marks += (
            "<p>源码 ZIP 摘要　<code>"
            + escape(result["archive"]["sha256"])
            + "</code></p>"
        )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>RevB 本机复现检查</title>
<style>
*{{box-sizing:border-box}}body{{background:#edf3f5;color:#123947;margin:0;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}}
main{{max-width:1000px;margin:auto;padding:28px 18px 54px}}header{{background:#103643;color:white;padding:24px 28px;border-radius:16px}}
header strong{{font-size:13px;letter-spacing:.08em;color:#92e0c5}}header p{{max-width:48em;color:#dbe9ee;margin:0}}
h1{{font-size:clamp(23px,3vw,34px);line-height:1.35;margin:10px 0}}h2{{font-size:20px;margin:24px 0 10px}}
nav,.cards{{display:flex;flex-wrap:wrap;gap:10px}}nav{{margin:14px 0}}a{{color:#056855;font-weight:650;text-decoration:none}}
nav a{{background:white;padding:7px 12px;border-radius:8px}}a:hover,a:focus-visible{{text-decoration:underline}}
ul,.card{{list-style:none;background:white;margin:0;padding:0 18px;border:1px solid #d7e4e9;border-radius:13px}}
li{{display:grid;grid-template-columns:158px 94px 1fr;gap:12px;padding:14px 0;align-items:start;border-bottom:1px solid #dfebee;break-inside:avoid}}
li:last-child{{border:0}}li div{{color:#446372;font-size:14px}}li p{{color:#913a1b;margin:4px 0 0}}li b{{font-size:13px;justify-self:start;padding:2px 9px;border-radius:6px;color:#386178;background:#eef5f9}}
.passed{{color:#09644e;background:#e1f5ed}}.missing,.failed{{color:#913710;background:#fcefdd}}
.cards{{display:grid;grid-template-columns:repeat(2,1fr)}}.card{{padding:15px 17px;display:flex;flex-wrap:wrap;gap:4px 12px;justify-content:space-between;break-inside:avoid}}
.card strong{{color:#163846}}.card p,footer{{font-size:13px;font-weight:400;color:#536d7a;margin:4px 0 0;overflow-wrap:anywhere}}
footer{{margin:24px 0}}code{{font-family:ui-monospace,monospace}}
@media(max-width:670px){{main{{padding:12px}}header{{padding:18px}}li{{grid-template-columns:1fr auto;gap:4px 8px}}li div{{grid-column:1/-1}}.cards{{grid-template-columns:1fr}}}}
@media print{{body,header{{background:white;color:#123947}}header p,header strong{{color:inherit}}main,header{{padding:0}}}}
</style></head><body><main>
<header><strong>REVB　/　V2.0 RC　/　PYTHON {escape(result["python"])}</strong>
<h1>{titles[status]}</h1>
<p>本次使用合成扫频和归档记录。未启动电磁求解器，未改动 PCB，未请求在线模型。实板性能需用原始测量另行验收。</p></header>
<nav>{nav}</nav><h2>安装与复现记录</h2><ul>{"".join(details)}</ul>{cases}
<footer>{marks}<p>摘要采用 SHA-256。原件请留在本机，分享前请检查需要发送的文件。</p></footer>
</main></body></html>"""
