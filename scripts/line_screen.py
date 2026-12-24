"""Sensitivity study on the fixed 23 mm pi board at J1. No de-embedded measurement claim."""

import hashlib
import math
from html import escape
from antenna import save
from matching import db
from tune import window, smith_chart

# Distance from J1's signal pad to each component centre along the nominal track.
SITES = {"P1": 1.6, "S1": 4.0, "P2": 6.4}
CASES = (("P1", 0.8), ("P2", 0.8), ("S1", 1.5))
MODEL_GRID = tuple((z, e) for z in (50, 62.5, 75) for e in (2.8, 3, 3.2))


def shift(z, zc, theta):
    t = 1j * math.tan(theta)
    return zc * (z + zc * t) / (zc + z * t)


def curve(rows, site, pf, zc, er, distance=None):
    dist = SITES[site] if distance is None else distance
    for mhz, z in rows:
        omega = math.tau * mhz * 1e6
        theta = omega * math.sqrt(er) * dist * 1e-3 / 299792458
        load = shift(z, zc, -theta)
        y = 1j * omega * pf * 1e-12
        changed = load + 1 / y if site == "S1" else 1 / (1 / load + y)
        yield shift(changed, zc, theta)


def screen(rows, target):
    if not math.isfinite(target) or target >= 0:
        raise ValueError("Expected negative target")
    result = []
    for site, pf in CASES:

        def worst(zc, er, distance=None):
            return max(db(z, 50) for z in curve(rows, site, pf, zc, er, distance))

        scores = [worst(zc, er) for zc, er in MODEL_GRID]
        result.append(
            dict(
                site=site,
                capacitance_pf=pf,
                distance_mm=SITES[site],
                j1_ideal_db=worst(50, 3, 0),
                worst_db_by_model=scores,
                best_db=min(scores),
                worst_db=max(scores),
                classification="all_pass"
                if max(scores) <= target
                else "all_miss"
                if min(scores) > target
                else "sensitive",
            )
        )
    return sorted(result, key=lambda x: x["worst_db"])


def smith(rows):
    return smith_chart(
        [("Direct", "#425768", [z for _, z in rows])]
        + [
            (
                site,
                "#007569" if site == "P2" else "#9853b8" if site == "P1" else "#c26316",
                curve(rows, site, pf, 62.5, 3),
            )
            for site, pf in CASES
        ]
    )


def report(src, out, lo, hi, target, kind):
    if kind != "simulation" or not float("-inf") < target < 0:
        raise ValueError(
            "Line screening requires a direct J1 simulation and a negative dB goal"
        )
    ref, rows = window(src, lo, hi)
    if ref != 50 or not 2300 <= lo < hi <= 2600:
        raise ValueError("Expected 50 ohm data within 2300–2600 MHz")
    result = dict(
        model="uniform_lossless_line",
        plane="J1",
        kind=kind,
        assignment={},
        input_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
        band_mhz=[lo, hi],
        target_db=target,
        baseline_db=max(db(z, 50) for _, z in rows),
        grid_zc_ohm_er_eff=MODEL_GRID,
        candidates=screen(rows, target),
    )
    html = "".join(
        f"<tr><td>{v['site']}</td><td>{v['capacitance_pf']}</td><td>{v['j1_ideal_db']:.2f}</td><td>{v['best_db']:.2f} … {v['worst_db']:.2f}</td><td>{dict(all_miss='均未通过', all_pass='均通过').get(v['classification'], '随参数变化')}</td></tr>"
        for v in result["candidates"]
    )
    page = f"""<!doctype html><meta charset="utf-8"><title>π 板位置初筛</title>
<style>body{{margin:4% auto;max-width:860px;color:#153952;font:16px/1.65 system-ui}}td,th{{text-align:left;padding:8px 14px;border-bottom:1px solid #cae0e9}}</style>
<h1>23 mm π 板 · 元件位置初筛</h1><p>{escape(kind)} · J1 直连 · {lo:g}–{hi:g} MHz · 门槛 {target:g} dB</p>
<p>均匀无损线的九组假设，特性阻抗 50、62.5、75 Ω，有效介电常数 2.8、3、3.2。表内采用带内最差 S11。仅供筛选，未分配器件。座子、焊盘、接地和过孔需要全波与实测复核。</p>
<table><tr><th>位置</th><th>pF</th><th>加在 J1 / dB</th><th>位置预测范围 / dB</th><th>九组判断</th></tr>{html}</table>
<h2>史密斯圆图</h2><p>50 Ω 归一化反射轨迹。线模型取 62.5 Ω 和有效介电常数 3。</p>{smith(rows)}"""
    out.mkdir(parents=True)
    save(out / "tuning.json", result)
    (out / "report.html").write_text(page, encoding="utf8")
    return result
