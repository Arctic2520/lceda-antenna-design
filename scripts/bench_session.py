"""Traceable single-port sessions. Distinguish improvement from bench drift."""

import argparse
import csv
from functools import lru_cache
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

# Only absorb floating point noise from gamma -> Z -> gamma. This is not
# an instrument tolerance and never replaces the repeatability check.
NUMERIC_EPS_DB = 1e-10


def at_limit(value, limit):
    return float(limit) if abs(value - limit) <= NUMERIC_EPS_DB else value


def has_simulation_label(path):
    return simulation_text(path.read_text("utf-8-sig"))


def simulation_text(text):
    text = text.upper()
    return any(mark in text for mark in ("SYNTHETIC", "SIMULATION ONLY", "合成演示"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(manifest, path):
    m = read(manifest)
    if not isinstance(m, dict):
        raise ValueError("Expected a measurement object")
    for key in ("board_id", "calibration_id", "fixture", "posture", "assembly_id"):
        if (
            not isinstance(m.get(key), str)
            or not m[key].strip()
            or m[key].strip().startswith(("RECORD_", "REPLACE_"))
        ):
            raise ValueError("Missing " + key)
    if m.get("plane") not in ("SMA", "J1", "bare_load"):
        raise ValueError("Unknown calibration plane")
    if m.get("plane") == "bare_load":
        record = m.get("deembedding_record")
        if (
            not isinstance(record, str)
            or not record.strip()
            or record.strip().startswith(("RECORD_", "REPLACE_"))
        ):
            raise ValueError("Supply the verified load plane record")
    if m.get("kind", "unclassified") not in (
        "synthetic",
        "measurement",
        "unclassified",
    ):
        raise ValueError("Invalid provenance")
    if m.get("kind") != "synthetic" and has_simulation_label(path):
        raise ValueError("Synthetic samples cannot be marked as measurements")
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
    if delta > threshold + NUMERIC_EPS_DB:
        state = "improved"
    elif delta < -threshold - NUMERIC_EPS_DB:
        state = "worse"
    return dict(
        state=state,
        improvement_db=delta,
        repeat_range_db=spread,
        recovery_drift_db=drift,
        threshold_db=threshold,
    )


def normalized_assembly(record):
    """Keep original labels in the evidence, compare equivalent baseline labels."""
    result = {k: v.strip() for k, v in record.items()}
    for k in ("P1", "S1", "P2"):
        value = "".join(result[k].lower().split())
        if value in {"dnp", "dnf", "dni", "nc", "open", "未装", "不贴"}:
            result[k] = "DNP"
        elif value == "link" or re.fullmatch(r"0+(?:\.0+)?(?:ohms?|ω|r0*)?", value):
            result[k] = "0 ohm"
    return result


def _signature(rows):
    return tuple((round(f, 8), round(z.real, 9), round(z.imag, 9)) for f, z in rows)


SCENARIOS = {
    "complete": 6,
    "keep": 2,
    "candidate": 2,
    "calibration": 2,
    "motion": 2,
    "restore": 4,
    "partial": 6,
    "small": 6,
    "worse": 6,
    "drift": 6,
}


def demo_curve(slot, scenario="complete"):
    """Analytical S11 in the offline viewer, including the two dummy loads."""
    if scenario not in SCENARIOS or not 0 <= slot < 8:
        raise ValueError("Unknown synthetic scenario")
    k = slot
    if scenario == "keep" and slot < 2:
        k += 2
    if slot in (2, 3) and scenario in {"small", "worse"}:
        k -= 2
    shift = (
        {"small": -0.08, "worse": 2, "partial": 2}.get(scenario, 0)
        if slot in (2, 3)
        else 0
    )
    rotated = (scenario == "motion" and slot == 1) or (
        scenario == "drift" and slot in (4, 5)
    )
    for i in range(201):
        f = 2390 + i * 0.5
        trial = k in (2, 3)
        x = (f - (2442 if trial else 2478) - k * 0.19) / (145 if trial else 136)
        g = math.hypot(x, 0.073 if trial else 0.134) / math.hypot(1, x)
        if k >= 6:
            g = 0.027 + 0.001 * (k - 6) + i * 0.00001
        g *= 10 ** (shift / 20)
        phase = math.atan2(x, 0.105) + k * 0.013 + (math.pi / 3 if rotated else 0)
        yield f, complex(g * math.cos(phase), g * math.sin(phase))


def trace_id(points):
    """Identify a bundled example by its band and complex S11, independent of file headers."""

    def pack(f, g):
        return ",".join(str(math.floor(1e6 * x + 0.5)) for x in (f, g.real, g.imag))

    data = ";".join(pack(f, g) for f, g in points)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def sample_id(rows):
    return trace_id((f, (z - 50) / (z + 50)) for f, z in rows)


@lru_cache(maxsize=1)
def board_examples():
    """Recognize ideal loaded, direct, and circuit records even after S1P conversion."""
    root = Path(__file__).resolve().parents[1] / "examples/v2.0"
    groups = {}
    for path in sorted((root / "convergence").glob("*/comparison.csv")):
        with path.open(encoding="utf8", newline="") as stream:
            for row in csv.DictReader(stream):
                for prefix in ("circuit", "fullwave"):
                    key = path.parent.name, row["case"], prefix
                    g = complex(float(row[prefix + "_re"]), float(row[prefix + "_im"]))
                    groups.setdefault(key, []).append((float(row["MHz"]), g))
    loaded = root / "confirmation/loaded.csv"
    if loaded.is_file():
        with loaded.open(encoding="utf8", newline="") as stream:
            for row in csv.DictReader(stream):
                key = row["grid"], row["corner"], "loaded"
                g = complex(float(row["s11_re"]), float(row["s11_im"]))
                groups.setdefault(key, []).append((float(row["Hz"]) / 1e6, g))
    signatures = {trace_id(points) for points in groups.values()}
    for scenario, count in SCENARIOS.items():
        for k in (*range(count), 6, 7):
            signatures.add(
                trace_id(
                    (f, g) for f, g in demo_curve(k, scenario) if 2402 <= f <= 2480
                )
            )
    for k in range(6):
        signatures.add(
            trace_id((f, g) for f, g in ledger_demo_curve(k) if 2402 <= f <= 2480)
        )
    return frozenset(signatures)


def ledger_demo_curve(index):
    for freq in range(2300, 2601):
        yield (
            freq,
            complex(
                (0.18 if index in (2, 3) else 0.42) + 0.001 * index,
                (freq - 2441) * 0.0018,
            ),
        )


def _example_traces(lo, hi):
    """Bundled public and simulated traces are not measurements of the fixture."""
    root = Path(__file__).resolve().parents[1] / "examples"
    signatures = set(board_examples()) if (lo, hi) == (2402, 2480) else set()
    for pattern in ("v1.5/*.s1p", "v1.7/pi/direct.s1p", "v1.8/dn007-*/**/antenna.s1p"):
        for path in root.glob(pattern):
            try:
                _, rows = window(path, lo, hi)
            except ValueError:
                continue
            signatures.add(sample_id(rows))
    return signatures


def compare(manifests, out, lo=2402, hi=2480):
    groups = {"A": [], "B": [], "A2": []}
    identity = None
    states = {}
    seen = set()
    in_band = set()
    known = _example_traces(lo, hi)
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
        if ref != 50:
            raise ValueError("Use a 50 ohm S1P export for the RevB session")
        # Comments and out-of-band changes cannot establish independent repeats.
        signature = _signature(rows)
        if sample_id(rows) in known and m.get("kind") != "synthetic":
            raise ValueError("Bundled example cannot count as a fixture sweep")
        if signature in in_band:
            raise ValueError(
                "Repeated complex samples in band, acquire independent sweeps"
            )
        in_band.add(signature)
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
        ] + [
            ref,
            m.get("deembedding_record"),
            m.get("instrument"),
            m.get("kind", "unclassified"),
        ]

        if state == "B" and any(
            not isinstance(m.get(k), str)
            or not m[k].strip()
            or m[k].strip().startswith(("RECORD_", "REPLACE_"))
            for k in ("part_number", "tolerance", "lot")
        ):
            raise ValueError("Record replacement part, tolerance and lot")
        if state == "B":
            replacements.add((m["part_number"], m["tolerance"], m["lot"]))
            if len(replacements) > 1:
                raise ValueError("Mixed replacement components")
        if identity is None:
            identity = key
        assembly = normalized_assembly(m["assembly"])
        if identity != key or states.setdefault(state, assembly) != assembly:
            raise ValueError("Mixed assembly, reference plane, board or setup")
        worst = at_limit(max(db(z, 50) for _, z in rows), -10)
        traces.setdefault(state, []).append([z for _, z in rows])
        groups[state].append(worst)
        evidence.append(dict(manifest=m, manifest_sha256=digest(file), worst_db=worst))
    result = distinguish(*groups.values())
    if (
        states["A"]["S1"] != "0 ohm"
        or any(states["A"][k] != "DNP" for k in ("P1", "P2"))
        or states["A"] != states["A2"]
        or states["A"]["J1"] != states["B"]["J1"]
        or sum(states["A"][k] != states["B"][k] for k in states["A"]) != 1
    ):
        raise ValueError("Restore baseline and change one matching position")
    changed = next(k for k in states["A"] if states["A"][k] != states["B"][k])
    part, tolerance, lot = next(iter(replacements))
    result["change"] = dict(
        site=changed,
        before=states["A"][changed],
        after=states["B"][changed],
        part_number=part,
        tolerance=tolerance,
        lot=lot,
    )
    result["warnings"] = []
    if any(-10 in values for values in groups.values()):
        result["warnings"].append("at_band_limit")
    if any(min(values) <= -10 < max(values) for values in groups.values()):
        result["warnings"].append("split_band_verdict")
    if identity[4] == "SMA":
        result["warnings"].append("includes_adapter")
    if identity[6] > 20:
        result["warnings"].append("review_connector_wear")
    result.update(
        band_mhz=[lo, hi],
        kind=identity[-1],
        passes_all={s: max(values) <= -10 for s, values in groups.items()},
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
    label = {
        "synthetic": "合成演示 · 不作为实测",
        "measurement": "实测导入 · 由操作员声明",
        "unclassified": "来源未分类",
    }[identity[-1]]

    def show(v):
        return escape(str(v))

    trace_table = "".join(
        f"<tr><td>{i:02d}</td><td>{show(e['manifest']['assembly_id'])}</td><td>{show(e['manifest'].get('original_file', '—'))}</td><td>{e['worst_db']:.3f}</td><td><code>{e['manifest']['sha256'][:12]}</code></td></tr>"
        for i, e in enumerate(evidence, 1)
    )
    page = f"""<!doctype html><meta charset="utf-8"><title>同板复测</title>
<style>body{{max-width:840px;margin:4% auto;color:#173351;font:16px/1.6 system-ui}}td,th{{padding:8px 12px;text-align:left;border-bottom:1px solid #d5e3e8}}svg{{width:100%}}code,td{{overflow-wrap:anywhere}}body{{padding:0 14px}}h1,h2{{line-height:1.25}}h2{{margin-top:2em}}th{{background:#eaf2f7}}</style>
<p>{label}</p><h1>同板复测 · {title}</h1><p>{escape(identity[0])} · {identity[4]} · {lo:g}–{hi:g} MHz · 50 Ω</p>
<p>更换 {show(changed)}　{show(states["A"][changed])} → {show(states["B"][changed])} · {show(part)} · {show(tolerance)} · 批次 {show(lot)}</p>
<p>改善量 {result["improvement_db"]:.3f} dB，判定门槛 ±{result["threshold_db"]:.3f} dB。恢复漂移 {result["recovery_drift_db"]:.3f} dB。</p>
{"<p>最差值恰在 −10 dB 门槛上，需复测确认余量。</p>" if "at_band_limit" in result["warnings"] else ""}
{"<p>同一装配有扫频分布在 −10 dB 两侧，请固定线缆、核对校准并复测。</p>" if "split_band_verdict" in result["warnings"] else ""}
<table><tr><th>状态</th><th>次数</th><th>最差值中位数 / dB</th><th>极差 / dB</th><th>全组 ≤ −10 dB</th></tr>{table}</table>
<p>A2 为恢复直连。每组绘制最差值最接近组中位数的一条原始轨迹，等距时取较早记录。完整记录见 comparison.json。</p>
<p>{"测量包含转接线。" if identity[4] == "SMA" else ""}{"请复核连接器磨损。" if identity[6] > 20 else ""}</p>
<h2>带内 S11 · dB</h2>{chart(grid, lines, -10)}
<h2>史密斯圆图</h2>{smith_chart(curves)}
<h2>采集记录</h2><p>仪器 {show(identity[9] or "未登记")} · 校准 {show(identity[2])} · 夹具 {show(identity[3])} · 姿态 {show(identity[5])} · 插拔 {identity[6]} 次</p>
<table><tr><th>顺序</th><th>状态</th><th>原文件</th><th>最差值 / dB</th><th>摘要前 12 位</th></tr>{trace_table}</table>
<p>工程摘要 <code>{show(identity[1])}</code></p>"""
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
