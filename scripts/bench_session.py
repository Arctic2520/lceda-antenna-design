"""Traceable single-port sessions. Distinguish improvement from bench drift."""

import argparse
import hashlib
import json
import math
import re
from pathlib import Path
from statistics import median
from antenna import read, save
from matching import db
from tune import window, chart, smith_chart
from html import escape
from outcome import outcome


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(manifest, path):
    m = read(manifest)
    if not isinstance(m, dict):
        raise ValueError("Expected a measurement object")
    for key in ("board_id", "calibration_id", "fixture", "posture", "assembly_id"):
        if not isinstance(m.get(key), str) or not m[key].strip():
            raise ValueError("Missing " + key)
    if m.get("plane") not in ("SMA", "J1", "bare_load"):
        raise ValueError("Unknown calibration plane")
    if (
        m.get("plane") == "bare_load"
        and not str(m.get("deembedding_record") or "").strip()
    ):
        raise ValueError("Supply the verified load plane record")
    if not re.fullmatch("[0-9a-f]{64}", str(m.get("project_sha256", ""))) or m.get(
        "sha256"
    ) != digest(path):
        raise ValueError("Check project identity and S1P digest")
    if type(m.get("ufl_mating_count")) is not int or m["ufl_mating_count"] < 0:
        raise ValueError("Missing mating count")
    parts = m.get("assembly")
    if (
        not isinstance(parts, dict)
        or not parts
        or any(not isinstance(v, str) or not v.strip() for v in parts.values())
    ):
        raise ValueError("Record all assembly sites")
    return m


def distinguish(a, b, restored):
    groups = (a, b, restored)
    if any(len(g) < 2 or not all(math.isfinite(x) for x in g) for g in groups):
        raise ValueError("Repeat each state at least twice")
    spread = max(max(g) - min(g) for g in groups)
    drift = abs(median(restored) - median(a))
    delta = median(a) - median(b)
    threshold = 2 * max(spread, drift)
    state = "indistinguishable"
    if delta > threshold:
        state = "improved"
    elif delta < -threshold:
        state = "worse"
    return dict(
        state=state,
        improvement_db=delta,
        repeat_range_db=spread,
        recovery_drift_db=drift,
        threshold_db=threshold,
    )


def compare(manifests, out, lo=2402, hi=2480):
    groups = {"A": [], "B": [], "A2": []}
    identity = None
    states = {}
    seen = set()
    evidence = []
    traces = {}
    replacements = set()
    phase = 0
    grid = None
    for file in manifests:
        path = file.with_suffix(".s1p")
        m = validate(file, path)
        if set(m["assembly"]) != {"J1", "P1", "S1", "P2"}:
            raise ValueError("Expected the J1/P1/S1/P2 fixture")
        state = m["assembly_id"]
        if state not in groups or m["sha256"] in seen:
            raise ValueError("Expected unique A, B and A2 sweeps")
        index = list(groups).index(state)
        if index < phase or index > phase + 1:
            raise ValueError("Use acquisition order A, B, A2")
        phase = index
        seen.add(m["sha256"])
        ref, rows = window(path, lo, hi)
        frequencies = [f for f, _ in rows]
        if grid is not None and frequencies != grid:
            raise ValueError("Use the same sweep grid across all states")
        grid = frequencies
        key = [
            m[k]
            for k in (
                "board_id",
                "project_sha256",
                "calibration_id",
                "fixture",
                "plane",
                "posture",
                "ufl_mating_count",
            )
        ] + [ref, m.get("deembedding_record")]
        if state == "B" and any(
            not isinstance(m.get(k), str)
            or not m[k].strip()
            or m[k].startswith("RECORD_")
            for k in ("part_number", "tolerance", "lot")
        ):
            raise ValueError("Record replacement part, tolerance and lot")
        if state == "B":
            replacements.add((m["part_number"], m["tolerance"], m["lot"]))
            if len(replacements) > 1:
                raise ValueError("Mixed replacement components")
        if identity is None:
            identity = key
        if identity != key or states.setdefault(state, m["assembly"]) != m["assembly"]:
            raise ValueError("Mixed assembly, reference plane, board or setup")
        worst = max(db(z, 50) for _, z in rows)
        traces.setdefault(state, []).append([z for _, z in rows])
        groups[state].append(worst)
        evidence.append(dict(manifest=m, manifest_sha256=digest(file), worst_db=worst))
    result = distinguish(*groups.values())
    if (
        states["A"] != states["A2"]
        or states["A"]["J1"] != states["B"]["J1"]
        or sum(states["A"][k] != states["B"][k] for k in states["A"]) != 1
    ):
        raise ValueError("Restore baseline and change one matching position")
    result["warnings"] = []
    if identity[4] == "SMA":
        result["warnings"].append("includes_adapter")
    if identity[6] > 20:
        result["warnings"].append("review_connector_wear")
    result.update(
        band_mhz=[lo, hi],
        reference_ohm=50,
        grid_mhz=grid,
        groups=groups,
        evidence=evidence,
    )
    out.mkdir(parents=True)
    save(out / "comparison.json", result)
    selected = {
        key: min(
            traces[key], key=lambda zs: abs(max(db(z, 50) for z in zs) - median(values))
        )
        for key, values in groups.items()
    }
    lines = {key: [db(z, 50) for z in zs] for key, zs in selected.items()}
    curves = [
        (k, color, selected[k])
        for k, color in zip(groups, ("#0e4674", "#008064", "#b95612"))
    ]
    title = {"improved": "改善", "worse": "变差", "indistinguishable": "无法区分"}[
        result["state"]
    ]
    table = "".join(
        f"<tr><td>{k}</td><td>{len(v)}</td><td>{median(v):.2f}</td><td>{max(v) - min(v):.2f}</td><td>{'通过' if max(v) <= -10 else '未全部通过'}</td></tr>"
        for k, v in groups.items()
    )
    page = f"""<!doctype html><meta charset="utf-8"><title>同板复测</title>
<style>body{{max-width:840px;margin:4% auto;color:#173351;font:16px/1.6 system-ui}}td,th{{padding:8px 12px;text-align:left;border-bottom:1px solid #d5e3e8}}svg{{width:100%}}</style>
<h1>同板复测 · {title}</h1><p>{escape(identity[0])} · {identity[4]} · {lo:g}–{hi:g} MHz · 50 Ω</p>
<p>改善量 {result["improvement_db"]:.3f} dB，判定门槛 ±{result["threshold_db"]:.3f} dB。恢复漂移 {result["recovery_drift_db"]:.3f} dB。</p>
<table><tr><th>状态</th><th>次数</th><th>最差值中位数 / dB</th><th>极差 / dB</th><th>全组 ≤ −10 dB</th></tr>{table}</table>
<p>A2 为恢复直连。每组绘制最差值最接近组中位数的一条原始轨迹，等距时取较早记录。完整记录见 comparison.json。</p>
<p>{"测量包含转接线。" if identity[4] == "SMA" else ""}{"请复核连接器磨损。" if identity[6] > 20 else ""}</p>
<h2>带内 S11 · dB</h2>{chart(grid, lines, -10)}
<h2>史密斯圆图</h2>{smith_chart(curves)}"""
    (out / "report.html").write_text(page, encoding="utf8")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("manifests", nargs="+", type=Path)
    args = ap.parse_args()
    with outcome(args.out):
        try:
            print(json.dumps(compare(args.manifests, args.out)["state"]))
        except (ValueError, OSError, KeyError) as exc:
            ap.error(str(exc))
