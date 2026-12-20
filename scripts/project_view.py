"""Before/after drawing from the actual native records, without local paths."""

from html import escape
from pcb_source import EDGES, Board
from antenna import read


def panel(board, x, title, plan, changes):
    i = EDGES.index(plan["edge"])
    w, h = board.dimensions(i)
    items = board.local(i)
    depth = plan["available_mm"]

    def shape(k):
        layer, net, X, Y, a, b = items[k]
        kind = board.raw[k][0]["type"]
        color = "#498b82" if layer == 1 else "#65bcfc"
        if k in changes["added"]:
            color = "#ffd06d"
        if k in changes["removed"]:
            color = "#f78b66"
        tip = escape(f"{kind}  L{layer}  {net}  {k}")
        if kind == "PAD":
            return f'<circle cx="{X + a / 2}" cy="{Y + b / 2}" r="{a / 2}" fill="white" stroke="{color}" stroke-width=".12"><title>{tip}</title></circle>'
        r = min(a, b) / 2 if kind == "LINE" else 0
        return f'<rect x="{X}" y="{Y}" width="{a}" height="{b}" rx="{r}" fill="{color}"><title>{tip}</title></rect>'

    layers = sorted(
        items,
        key=lambda k: (
            board.raw[k][0]["type"] == "PAD",
            items[k][0],
            k != plan["ground"],
        ),
    )
    body = "".join(shape(k) for k in layers)
    return f'''<text x="{x + 125}" y="113" text-anchor="middle" font-size="19" font-weight="600">{title}</text>
    <svg x="{x}" y="134" width="250" height="360" viewBox="0 0 {w} {h}">
    <rect width="{w}" height="{h}" fill="#123942"/>
    <rect width="{w}" height="{depth}" fill="#245059"/>
    {body}<path d="M0 {depth} H{w}" stroke="#efffff" stroke-width=".105" stroke-dasharray=".55 .4"/>
    </svg>'''


def render(source, out):
    plan = read(out / "plan.json")
    diff = read(out / "diff.json")
    opt = read(out / "verification.json")
    target = Board(out / "project" / source.project.name)
    if not diff["drc"] or diff["source_before"] != diff["source_after"]:
        raise ValueError("无法核对副本。")
    edge = ["上", "右", "下", "左"][EDGES.index(plan["edge"])]
    title = "替换原天线" if plan["remove"] else "在预留区新增天线"
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1050" height="568" viewBox="0 0 1050 568" role="img" aria-label="原工程与副本的铜形对比">
    <rect width="1050" height="568" rx="14" fill="#f3f7f8"/>
    <g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif" fill="#193641">
    <text x="36" y="49" font-size="26" font-weight="700">{source.w:g} × {source.h:g} mm　/　{title}</text>
    <text x="1014" y="47" font-size="17" text-anchor="end" fill="#386359">原工程校验一致　·　副本 DRC 通过</text>
    <path d="M36 72H1014" stroke="#c8d9dc"/>
    {panel(source, 24, "原工程", plan, diff)}
    {panel(target, 278, "工程副本", plan, diff)}
    <rect x="551" y="101" width="462" height="391" rx="16" fill="white"/>
    <text x="581" y="145" font-size="17" fill="#466576">直连天线　/　三次复核中的最差 S11</text>
    <text x="579" y="208" font-size="52" font-weight="700" fill="#007260">{opt["worst_db"]:.2f} dB</text>
    <text x="581" y="248" font-size="18">门限 {opt["limit_db"]:g} dB，余量 {opt["limit_db"] - opt["worst_db"]:.2f} dB</text>
    <path d="M581 274H981" stroke="#dce6e5"/>
    <g font-size="17">
    <text x="581" y="316">选定板边</text><text x="980" y="316" text-anchor="end">{edge}边　/　净空 {plan["available_mm"]:g} mm</text>
    <text x="581" y="360">图元变更</text><text x="980" y="360" text-anchor="end">新增 {len(diff["added"])}　移除 {len(diff["removed"])}</text>
    <text x="581" y="404">原记录保留</text><text x="980" y="404" text-anchor="end">{diff["preserved_records"]} 条</text>
    <text x="581" y="448">原走线保留</text><text x="980" y="448" text-anchor="end">{diff["preserved_lines"]} 条</text></g>
    <text x="36" y="539" font-size="15" fill="#48626d">选定边朝上。虚线为参考地边界，黄色为新增铜形，橙色为移除铜形，蓝色为底层铜，白点为焊盘。仿真结果未经实板测量。</text>
    </g></svg>"""
    (out / "changes.svg").write_text(svg, encoding="utf8")
    return svg
