"""Self-contained comparison of reconstructed and independently solved S11."""

from html import escape
import json
from pi_convergence import GRIDS
from pi_extract import HOLDOUT, STATES
from pi_network import FREQ, db
from pi_replay import load_traces

LABELS = {
    "direct": "直连",
    "series": "S1 串联 1.5 pF",
    "input": "P1 并联 0.8 pF",
    "output": "P2 并联 0.8 pF",
    "holdout": "留出组 · 三只电容",
}
NAMES = dict(zip(GRIDS, ("三等分", "四等分", "五等分"), strict=True))


def plot_data(folder):
    """CSV files use circuit first. The legend, solid trace and table use full wave first."""
    traces = load_traces(folder, {**STATES, "holdout": HOLDOUT})
    return {
        name: [[round(float(v), 6) for v in db(gamma)] for gamma in (fullwave, circuit)]
        for name, (circuit, fullwave) in traces.items()
    }


def sensitivity_note(ranking):
    if not ranking:
        return ""

    def part(row):
        return f"{row['site']} {row['nominal_pf']:.1f} pF"

    by_grid = "，".join(
        f"{NAMES[g]}为" + "、".join(map(part, ranking["by_grid"][g])) for g in GRIDS
    )
    warning = (
        ""
        if ranking["stable_first"]
        else "各档首位不一致，不能凭排序认定唯一最佳容值。"
    )
    return (
        f"<p>合格方案中，{part(ranking['first'])} 与 {part(ranking['second'])} "
        f"的最差值相差 {ranking['gap_db']:.4f} dB。分档比较首位方案，{by_grid}。{warning}</p>"
    )


def loaded_table(check, traces, series, labels):
    parts = []
    for key, title in (("low", "下限"), ("nominal", "标称"), ("high", "上限")):
        pf = check["assemblies"][key][check["site"]]
        labels[key] = f"{title} · {check['site']} {pf:.1f} pF"
        cells = []
        for grid in GRIDS:
            a, b = traces[grid][key]
            series[grid][key] = [[round(float(y), 6) for y in db(t)] for t in (a, b)]
            r = check["cases"][grid][key]
            freq = f"{FREQ[abs(a).argmax()] / 1e6:.6f}".rstrip("0").rstrip(".")
            cells.append(
                f"<td>{r['fullwave_db']:.3f}<small>{r['circuit_db']:.3f}</small>"
                f"<small>{freq} MHz</small></td>"
            )
        parts.append(
            f"<tr><th>{labels[key]}</th>{''.join(cells)}<td>{check['spread_db'][key]:.3f}</td></tr>"
        )
    failed = "".join(f"<li>{escape(s)}</li>" for s in check["failed_checks"])
    return f"""<section><h2>独立带载验证 · 标称值与容差端点</h2>
<p>每格依次为全波最差值、重建最差值（dB）与全波最差频点。末列为全波结果的跨网格极差。下方曲线可逐点对照。</p>
<div class="scroll"><table><tr><th>容值</th><th>三等分</th><th>四等分</th><th>五等分</th><th>极差 dB</th></tr>{"".join(parts)}</table></div>
<p>九组全波均需达到 −10 dB 且优于各自直连。最差值的重建误差和全波跨网格极差分别不得超过 1 dB。仅验证三个离散容值，未计入实际元件寄生。</p>
{('<ul class="bad">' + failed + "</ul>") if failed else ""}</section>"""


def report(root, study, screen, rows, *, traces=None):
    series = {}
    table = []
    grids = []
    for name in GRIDS:
        run = study["runs"][name]
        series[name] = plot_data(root / name)
        info = study["grids"][name]
        q = run["quality"]
        grids.append(
            f"<tr><th>{NAMES[name]}</th><td>{' × '.join(map(str, info['grid']))}</td>"
            f"<td>{info['launch_cells']}</td><td>{info['board_cells']}</td><td>{info['p1_cells']} / {info['s1_cells']} / {info['p2_cells']}</td>"
            f"<td>{q['max_reciprocity_error']:.6g}</td><td>{q['max_singular_value']:.6f}</td></tr>"
        )
    for key, label in LABELS.items():
        values = [
            v["holdout"] if key == "holdout" else v["cases"][key]
            for v in (study["runs"][n] for n in GRIDS)
        ]
        a, b = [[v[k + "_db"] for v in values] for k in ("fullwave", "circuit")]
        changed = max(max(a) - min(a), max(b) - min(b))
        flip = len({v <= -10 for v in a + b}) > 1
        err = max(v["error_db"] for v in values)
        bad = flip or changed > 1 or err > 1
        status = (
            "结论变化"
            if flip
            else "超出误差"
            if bad
            else "通过"
            if max(a + b) <= -10
            else "未达标"
        )
        cells = "".join(f"<td>{x:.3f}<small>{y:.3f}</small></td>" for x, y in zip(a, b))
        table.append(
            f'<tr><th>{label}</th>{cells}<td>{err:.3f}</td><td>{changed:.3f}</td><td class="{"bad" if bad else ""}">{status}</td></tr>'
        )
    failures = study["failed_checks"]
    reason = "".join(f"<li><code>{escape(k)}</code></li>" for k in failures)
    proposal = screen["proposed_simulation"]
    if failures:
        decision = "保留逐装配全波结果"
        message = f"有 {len(failures)} 项检查未通过，未生成自动候选。请在下方对照跨网格差异与各组判定。"
    elif proposal:
        decision = "保留一个待全波复核的仿真候选"
        message = (
            f"{proposal['site']} · {proposal['nominal_pf']:.1f} pF。在 ±0.1 pF 与三档网格中，"
            f"最差 S11 为 {proposal['worst_db']:.3f} dB。{screen['candidates']} 组单位置方案中有 "
            f"{screen['eligible']} 组通过筛选。理想电容结果仅用于安排下一轮仿真。"
        )
    elif screen["status"] == "require_circuit_check":
        decision = "等待独立电路复核"
        message = "数值回放结束。使用 --circuit-check 复核端接结果后，再查看仿真候选。"
    else:
        decision = "没有唯一的稳健候选"
        message = "检查容差、达标余量和同分结果后，再安排逐装配全波。"
    labels = LABELS.copy()
    check = screen.get("confirmation")
    loaded = ""
    if check:
        loaded = loaded_table(check, traces, series, labels)
        decision = (
            "理想负载通过九组全波复核"
            if check["status"] == "ideal_load_confirmed"
            else "独立带载复核未通过，保留逐装配结果"
        )
        message = (
            f"{check['site']} · {check['nominal_pf']:.1f} ± {check['tolerance_pf']:.1f} pF。"
            f"全波最差 S11 为 {check['worst_db']:.3f} dB，最差值的最大重建误差为 "
            f"{check['max_error_db']:.3f} dB。结果仅适用于本仿真夹具，未指定实物料号。"
        )
    shortlist = ""
    sweep = screen.get("fine_sweep")
    note = ""
    if sweep:
        note = (
            f'<p><a href="tolerance.csv">容差区间细扫</a> · 仅用四端口电路计算 {sweep["samples"]} 个容值，'
            f"步进 0.001 pF。带内最差值为 {sweep['worst_db']:.3f} dB（{sweep['worst_pf']:g} pF）。"
            f"跨网格极差在 {sweep['max_spread_pf']:g} pF 达到最大值 {sweep['max_spread_db']:.3f} dB。</p>"
        )
        if not sweep["within_limits"]:
            note += '<p class="bad">区间内另有采样点未通过检查。请单独复核，勿将三个容值的结论外推到整个区间。</p>'
    if rows:
        entries = "".join(
            f"<tr><th>{row['site']}</th><td>{row['nominal_pf']:.1f}</td><td>{row['worst_db']:.3f}</td><td>{row['max_grid_spread_db']:.3f}</td><td>{'通过' if row['eligible'] else '排除'}</td></tr>"
            for row in rows[:6]
        )
        shortlist = f"""<section><h2>单只理想电容 · 按最差角点排序的前六项</h2>
<p>每个位置从 0.3 至 3.0 pF，步进 0.1 pF。每个标称值在三个容值和三档网格上复核。并联候选保留 S1 铜桥。完整记录见 <a href="ideal.csv">ideal.csv</a>。</p>
{sensitivity_note(screen.get("ranking_sensitivity"))}
{note}
<div class="scroll"><table><tr><th>位置</th><th>标称 pF</th><th>最差 dB</th><th>跨网格极差 dB</th><th>条件</th></tr>{entries}</table></div></section>"""
    data = json.dumps(
        dict(mhz=(FREQ / 1e6).tolist(), series=series, names=NAMES, labels=labels),
        ensure_ascii=False,
        allow_nan=False,
    )
    tabs = "".join(
        f'<button data-key="{key}" aria-pressed="false">{name}</button>'
        for key, name in labels.items()
    )
    return (
        f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>23 mm π 型板 · 网格与端接复核</title>
<style>
*{{box-sizing:border-box}}body{{background:#edf3f5;color:#143243;margin:0;font:16px/1.6 system-ui,sans-serif;font-variant-numeric:tabular-nums}}main{{max-width:1100px;margin:auto;padding:20px}}header,section{{background:white;border:1px solid #dbe4e7;border-radius:16px;margin:14px auto;padding:21px 27px}}header{{color:#f4fbfe;background:#0f3342}}
h1,h2,p{{margin:5px 0}}h1{{font-size:1.8rem}}h2{{font-size:1.22rem}}header b{{color:#96e6c7}}header p{{color:#c7e1ee;max-width:58em}}.stats{{display:flex;gap:20px;flex-wrap:wrap;margin-top:18px}}.stats div{{display:grid;min-width:26%}}.stats strong{{font-size:1.55rem}}
select{{font:inherit;border-radius:5px;padding:4px 9px;color:inherit;background:white;border:1px solid #a4bdc9}}button{{padding:8px 13px;border:1px solid #a4bdc9;border-radius:7px;margin:8px 5px 10px 0;color:inherit;background:white;cursor:pointer}}button[aria-pressed=true]{{background:#154354;color:white;border-color:#154354}}svg{{display:block;width:100%;height:auto}}input{{width:100%;accent-color:#006e65}}.scroll{{overflow:auto}}table{{border-collapse:collapse;width:100%;white-space:nowrap;margin:10px 0}}td,th{{padding:9px 13px;border-bottom:1px solid #dce5e9;text-align:right}}tr th:first-child{{text-align:left}}small{{display:block;font-size:.9em;color:#537389}}.bad{{color:#ac350d;background:#fff4e7}}#spot{{font-weight:700;color:#123f4f}}a{{color:#076a7e}}.notes{{font-size:.92rem;color:#456275}}li,code{{overflow-wrap:anywhere}}.legend{{display:flex;gap:16px;flex-wrap:wrap;font-weight:600}}
@media(max-width:700px){{main{{padding:9px}}header,section{{padding:14px}}h1{{font-size:1.36rem}}.stats strong{{font-size:1.21rem}}.stats{{gap:12px}}.stats div{{min-width:41%}}button{{padding:6px 9px}}}}
</style><main>
<header><b>23 × 45 mm · π 型手焊板 · 2402–2480 MHz</b><h1>{decision}</h1><p>{message}</p>
<div class="stats"><div>对照与留出组最大误差<strong>{study["max_reconstruction_error_db"]:.3f} dB</strong></div>
<div>对照与留出组跨网格最大变化<strong>{study["max_cross_grid_change_db"]:.3f} dB</strong></div><div>独立求解<strong>{"27 + 9" if check else "27"} 组</strong></div></div></header>
{loaded}
<section><h2>比较同一装配的六条曲线</h2><p>实线为独立带载全波，虚线为四端口重建。横向虚线为 −10 dB。拖动下方滑块可逐点核对。</p>{tabs}
<div><label>显示网格 <select id="grid"><option value="all">全部</option><option value="thirds">三等分</option><option value="quarters">四等分</option><option value="fifths">五等分</option></select></label></div>
<div class="scroll"><svg id="plot" viewBox="0 0 896 308" role="img" aria-label="频率与反射系数"></svg></div>
<input id="freq" type="range" aria-label="频点" min="0" max="80" value="40"><div id="spot" aria-live="polite"></div><div id="legend" class="legend"></div></section>
<section><h2>各组带内最差 S11</h2><p>各网格上行为全波，下行为重建，单位 dB。误差取同网格最大值，极差分别比较两种方法并取较大值。留出组 P1、S1、P2 依次为 0.4、1.2、0.5 pF。</p>
<div class="scroll"><table><tr><th>装配</th><th>三等分</th><th>四等分</th><th>五等分</th><th>误差</th><th>极差</th><th>相对 −10 dB</th></tr>{"".join(table)}</table></div>
<p>同网格误差与任意两档网格的变化均应 ≤ 1 dB。四组装配的排序与达标判定均应保持一致。留出组单独核对误差和判定。</p>
{("<h2>未通过的检查</h2><ul>" + reason + "</ul>") if failures else ""}</section>
{shortlist}
<section><h2>网格、端口与求解器</h2><p>openEMS {escape(study["openems"])} · J1、P1、S1、P2 · 50 Ω · 0.8 mm 端面 · 81 个频点</p>
<div class="scroll"><table><tr><th>细分</th><th>网格线数</th><th>J1 高度</th><th>板厚</th><th>P1 / S1 / P2</th><th>互易误差</th><th>最大奇异值</th></tr>{"".join(grids)}</table></div>
<p class="notes">J1 高度、板厚与端口间隙按单元数计。仅改变局部网格划分，材料、装配和参考面保持一致。每档含四次端口激励、四次带载对照和一次留出复核。结果来自仿真，未使用实测数据。<a href="screen.json">查看筛选记录</a></p></section></main>
<script>const evidence={data};</script>"""
        + JS
    )


JS = r"""<script>
const $=s=>document.getElementById(s), colors=['#007668','#285bc3','#b34b15'];
let active=evidence.labels.nominal?'nominal':'input';
function render(){
 const ix=Number($('freq').value), mhz=evidence.mhz, all=Object.keys(evidence.series);
 const grids=all.filter(k=>$('grid').value==='all'||k===$('grid').value);
 const ys=grids.flatMap(k=>evidence.series[k][active].flat()), step=Math.max(1,Math.ceil((Math.max(-10,...ys)-Math.min(-10,...ys))/5));
 const low=Math.floor((Math.min(-10,...ys)-.2)/step)*step, high=Math.ceil((Math.max(-10,...ys)+.2)/step)*step;
 const W=Math.max(345,Math.min(896,$('plot').clientWidth)), width=W-90;
 $('plot').setAttribute('viewBox','0 0 '+W+' 308');
 const X=i=>64+width*i/80,Y=y=>261-229*(y-low)/(high-low);
 let svg='<g font-size="14" font-family="system-ui" fill="#416276"><text x="10" y="18">S11 / dB</text>';
 for(let t=low;t<=high;t+=step)svg+='<path stroke="#d9e5ed" d="M64 '+Y(t)+'H'+X(80)+'"/><text x="51" y="'+(Y(t)+5)+'" text-anchor="end">'+t+'</text>';
 for(let i=0;i<=80;i+=(W<430?40:20))svg+='<text x="'+X(i)+'" text-anchor="middle" y="286">'+mhz[i]+'</text>';
 svg+='<text x="'+(W/2)+'" y="306" text-anchor="middle">MHz</text><path stroke="#873533" stroke-dasharray="5 6" d="M64 '+Y(-10)+'H'+X(80)+'"/><path stroke="#7793a2" d="M'+X(ix)+' 29V262"/>';
 let label='';
 grids.forEach(g=>{
  const i=all.indexOf(g);
  const values=evidence.series[g][active];
  values.forEach((v,j)=>{
   const d=v.map((y,k)=>(k?'L':'M')+X(k).toFixed(1)+' '+Y(y).toFixed(2)).join('');
   svg+='<path stroke="'+colors[i]+'" fill="none" stroke-width="'+(j?1.8:2.4)+'" stroke-dasharray="'+(j?'7 5':'none')+'" d="'+d+'"/><circle r="3.6" cx="'+X(ix)+'" cy="'+Y(v[ix])+'" stroke="'+colors[i]+'" fill="'+(j?'white':colors[i])+'"/>';
  });
  label+='<span style="color:'+colors[i]+'">'+evidence.names[g]+'　'+values.map(v=>v[ix].toFixed(3)).join(' / ')+'</span>';
 });
 $('plot').innerHTML=svg+'</g>';
 $('spot').textContent=evidence.labels[active]+' · '+mhz[ix].toFixed(4)+' MHz · 全波 / 重建 (dB)';
 $('legend').innerHTML=label;
 for(const b of document.querySelectorAll('button[data-key]')) b.setAttribute('aria-pressed',String(b.dataset.key===active));
}
for(const b of document.querySelectorAll('button[data-key]')) b.onclick=()=>{active=b.dataset.key;render()};
$('freq').oninput=render;
$('grid').onchange=render;
window.addEventListener('resize',render);
$('plot').onpointermove=e=>{if(e.pointerType==='mouse'){const r=$('plot').getBoundingClientRect();$('freq').value=Math.round(((e.clientX-r.left)*$('plot').viewBox.baseVal.width/r.width-64)*80/($('plot').viewBox.baseVal.width-90));render()}};
render();
</script></html>"""
