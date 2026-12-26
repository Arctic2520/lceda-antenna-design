"""Offline report for the two independently traced radio channels."""

from html import escape


def outline(poly):
    def ring(points):
        return "M" + " L".join(f"{x:.5f},{y:.5f}" for x, y in points.coords) + " Z"

    return " ".join(map(ring, [poly.exterior, *poly.interiors]))


def reference_labels(route, lane):
    """Callouts tuned to the reviewed revision only, never assumed on a different board."""
    points = {
        pin.rsplit(".", 1)[0]: (x, y)
        for seg in route["segments"]
        for pin, (x, y) in seg["pad_centers_mm"].items()
    }
    coil = route["protected"][1]
    contacts = [
        xy
        for seg in route["segments"]
        for pin, xy in seg["pad_centers_mm"].items()
        if pin.rsplit(".", 1)[0] == coil
    ]
    points[coil] = [sum(col) / 2 for col in zip(*contacts)]
    direction = 1 if lane else -1
    arrows = []
    for tag, shift, anchor in [
        (route["source"], 0, "start"),
        (route["protected"][0], -0.36, "middle"),
        (coil, 0, "middle"),
        (route["protected"][2], 0.36, "middle"),
        (route["terminal"], 0, "end"),
    ]:
        x, y = points[tag.split(".")[0]]
        arrows.append(
            f'<path d="M{x} {y + direction * 0.19} L{x + shift} {y + direction * 0.85}" stroke="#c5e6ea" stroke-width=".026"/>'
            f'<text x="{x + shift}" y="{y + direction * 1.17}" fill="#f1fbfb" text-anchor="{anchor}" dominant-baseline="central" font-size=".41">{escape(tag)}</text>'
        )
    return "".join(arrows)


def report(data, shapes):
    def safe(x):
        return escape(str(x), quote=True)

    diagrams = []
    cards = []
    copper = dict(shapes)
    labels = ["无线收发", "雷达接收"]
    bounds = [g.bounds for _, g in shapes]
    vias = [p["via_mm"] for route in data["paths"] for p in route["returns"]]
    x0 = min([t[0] for t in bounds] + [p[0] for p in vias]) - 1.4
    y0 = min([t[1] for t in bounds] + [p[1] for p in vias]) - 1.2
    w = max([t[2] for t in bounds] + [p[0] for p in vias]) + 1.4 - x0
    h = max([t[3] for t in bounds] + [p[1] for p in vias]) + 1.2 - y0
    for i, route in enumerate(data["paths"]):
        label = labels[i]
        ink = ["#5be0c3", "#fece7b"][i]
        diagrams.append(f'<g class="lane l{i}">')
        rows = []
        for seg in route["segments"]:
            name = safe(seg["net"])
            nodes = safe("、".join(seg["pins"]))
            widths = ", ".join(
                f"{x:g}"
                for x in sorted({e["width_mm"] for e in seg["copper"] if e["width_mm"]})
            )
            polygon = copper[seg["net"]]
            diagrams.append(
                f'<path fill-rule="evenodd" fill="{ink}" d="{outline(polygon)}"><title>{name} · {nodes}</title></path>'
            )
            for key, (x, y) in seg["pad_centers_mm"].items():
                diagrams.append(
                    f'<circle cx="{x}" cy="{y}" r=".108" fill="#112c39"><title>{safe(key)}</title></circle>'
                )
            rows.append(
                f"<tr><th>{name}</th><td>{nodes}</td><td>{len(seg['copper'])}</td><td>{widths or '多边形'}</td><td>{seg['inner1_copper_fraction']:.1%} / {seg['inner2_ground_fraction']:.1%}</td></tr>"
            )
        for cap in route["returns"]:
            x, y = cap["via_mm"]
            diagrams.append(
                f'<circle cx="{x}" cy="{y}" r=".16" fill="none" stroke="#f8ffff" stroke-width=".058"><title>{safe(cap["pin"])} · GND</title></circle>'
            )
        if data["reference_match"]:
            diagrams.append(reference_labels(route, i))
        diagrams.append("</g>")
        returns = "　".join(
            f"{safe(q['pin'])} · {q['center_distance_mm']:.4f} mm"
            for q in route["returns"]
        )
        parts = "、".join(
            f"{safe(q['ref'])}（{safe(q['value'])}）" for q in route["components"][1:4]
        )
        state = (
            "图纸和 PCB 均显示天线 2 脚未接网，请按器件图纸复核。"
            if route["antenna_pin2"] != "ground_net"
            else "天线 2 脚标为地网。"
        )
        cards.append(f"""<section class="lane l{i}"><span>{label}</span>
<h2>{safe(route["source"])}　{safe(route["signal"])}　至　{safe(route["terminal"])}</h2>
<p>保留 {parts}。</p><div class="scroll"><table><tr><th>PCB 网络</th><th>两份图纸一致的引脚</th><th>铜图元</th><th>线宽 mm</th><th>L2 铜 / L3 地投影</th></tr>{"".join(rows)}</table></div>
<p>地焊盘至同一地铜连通区内最近的 L3 接地过孔，按中心距离计。{returns}</p><p>{state}</p></section>""")
    ref = data["documented_thickness_mm"]
    layer = (
        f"资料标称 {ref:g} mm，" if ref is not None else "本次输入与公开参考版不同，"
    )
    layer += f"PCB 文件为 {data['board_thickness_mm']:g} mm。"
    if not data["stackup_present"]:
        layer += "文件缺少介质层叠。"
    drc = data["upstream_drc_errors"]
    drc_note = (
        f"原项目附带的 DRC 报告列出 {sum(drc.values())} 项错误。"
        if drc is not None
        else "没有读取与公开版匹配的原项目 DRC 报告。"
    )
    credit = (
        f'<a href="{safe(data["reference_url"])}">CC 的 WS63E 四层开发板</a> · <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a> · 本页将原设计的两条射频铜路单独着色，改绘部分沿用同一许可。'
        if data["reference_match"]
        else "自备工程 · 请核对芯片封装和层叠。"
    )
    hashes = "<br>".join(f"{k}　{v}" for k, v in data["source_sha256"].items())
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>WS63E 射频路径核对</title>
<style>
*{{box-sizing:border-box}}body{{font:16px/1.65 system-ui;margin:0;background:#edf3f5;color:#153342}}main{{max-width:1060px;margin:auto;padding:20px}}header,section{{padding:22px 26px;background:white;border:1px solid #d6e3e6;border-radius:16px;margin:14px 0}}header{{background:#112c39;color:#f5ffff}}h1,h2,p{{margin:6px 0}}h2{{font-size:1.26rem}}span{{font-weight:650;color:#087367}}.l1 span{{color:#905807}}.note{{background:#fff7e5;border-color:#e6c990}}svg{{display:block;width:100%}}button{{border:1px solid #587785;background:none;color:white;padding:8px 14px;border-radius:6px;margin:7px 6px 0 0;cursor:pointer}}button[aria-pressed=true]{{background:#e5faf4;color:#163b40}}.scroll{{overflow:auto}}table{{width:100%;border-collapse:collapse;white-space:nowrap}}td,th{{text-align:left;border-bottom:1px solid #e0ebee;padding:9px 12px 9px 0}}footer,code{{overflow-wrap:anywhere;font-size:.88rem}}a{{color:#016e68}}.hidden{{display:none}}small{{color:#bcd8e3}}@media(max-width:680px){{main{{padding:10px}}header,section{{padding:14px}}h1{{font-size:1.35rem}}}}
</style><main><header><small>原理图与 PCB · 只读核对</small><h1>WS63E 两条射频路径</h1>
<button data-mode="all" aria-pressed="true">全部</button><button data-mode="l0" aria-pressed="false">收发 RFIO</button><button data-mode="l1" aria-pressed="false">雷达接收 RFI</button>
<svg viewBox="{x0} {y0} {w} {h}" role="img" aria-label="收发和雷达接收的顶层信号铜与地过孔位置">{"".join(diagrams)}</svg>
<small>绿色为 RFIO，黄色为 RFI。深色圆点标示信号焊盘中心，白圈标示地过孔。仅显示顶层信号铜，器件跨接处留空。</small></header>
<section class="note"><h2>保留两组滤波器，暂停自动改板</h2><p>{layer}本板未识别出独立可调的天线侧 π 网络。{drc_note}本次未运行 DRC、阻抗预测或电磁求解。</p></section>
{"".join(cards)}
<footer><p>投影比例按保存的铜区与相应信号铜及焊盘的重叠面积计算。过孔距离不等于电流路径长度。连通性核对不能代替板厂阻抗验证或实测。</p><p>{credit}</p>
<details><summary>输入文件 SHA-256</summary><code>{hashes}</code></details></footer></main>
<script>
const buttons=document.querySelectorAll('button');
for(const btn of buttons) btn.onclick=()=>{{
 for(const b of buttons)b.setAttribute('aria-pressed',String(btn===b))
 for(const e of document.querySelectorAll('.lane'))e.classList.toggle('hidden',btn.dataset.mode!=='all'&&!e.classList.contains(btn.dataset.mode))
}}
</script></html>'''
