"""Build a self-contained Chinese comparison view from verified numerical exports."""

import argparse
import json
from pathlib import Path

from antenna import read, save
from outcome import outcome
from pi_extract import STATES, digest
from pi_network import FREQ, db
from pi_part import predictions
from pi_refine import replay_refinement
from pi_replay import check_numeric, load_traces, replay, replay_circuits
from pi_screen import search
from pi_stability import (
    GROUPS,
    CONFIRM,
    available,
    component_study,
    sheet_groups,
    summarize,
)
from pi_terminal import paired_widths, replay_widths

ROOT = Path(__file__).resolve().parents[1]
TITLES = {
    "direct": "直连",
    "series": "S1 串 1.5 pF",
    "input": "P1 并 0.8 pF",
    "output": "P2 并 0.8 pF",
    "holdout": "三电容留出组",
}


def load_data(root, *, circuit_check=False, model=None):
    groups = {}
    records = {}
    for key in (GROUPS[0], GROUPS[1], CONFIRM, *GROUPS[2:], "center-24"):
        folder = root / key
        if not folder.is_dir():
            continue
        result = replay(folder)
        r = read(folder / "review.json")
        records[key] = r
        states = list(STATES)
        if result["holdout"]:
            states.append("holdout")
        traces = load_traces(folder, states)
        cases = {}
        for state, (x, y) in traces.items():
            a, b = db(x), db(y)
            cases[state] = dict(
                name=TITLES[state],
                circuit=a.round(7).tolist(),
                fullwave=b.round(7).tolist(),
                fastGamma=list(
                    zip(x.real.round(12).tolist(), x.imag.round(12).tolist())
                ),
                fullGamma=list(
                    zip(y.real.round(12).tolist(), y.imag.round(12).tolist())
                ),
                worst=float(b.max()),
                predicted=float(a.max()),
                error=float(abs(a.max() - b.max())),
                pointwise=float(abs(a - b).max()),
                edge=float(FREQ[b.argmax()] / 1e6),
            )
        groups[key] = dict(
            cases=cases,
            quality=result["quality"],
            checks=result["gates"],
            method=result["method"],
            order=result["fullwave_order"],
            grid=r["grid"],
            mesh=r["mesh"],
            width=r["width_mm"],
            center=r.get("same_grid_center", {})
            .get("quality", {})
            .get("max_reciprocity_error"),
        )
    if "sheet-base" not in groups:
        raise ValueError("Missing matched sheet-port reference")
    complete = all(k in groups for k in GROUPS)
    if not complete and (
        (root / "study.json").exists() or model is not None or CONFIRM in groups
    ):
        raise ValueError("A paired study requires all four source networks")
    audit = dict(
        kind="numerical_replay",
        measured=False,
        field_solver_run=False,
        component_recomputed=False,
        component_archive_checked=False,
        input_review_sha256={key: digest(root / key / "review.json") for key in groups},
        ideal_cases=sum(len(g["cases"]) for g in groups.values()),
        circuit_checks={},
    )
    if circuit_check or model is not None:
        audit["circuit_checks"] = {key: replay_circuits(root / key) for key in groups}
    data = dict(groups=groups, hz=FREQ.tolist(), verification=audit)
    if (root / "widths").is_dir():
        data["widths"] = replay_widths(root / "widths")["cases"]
    if (root / "widths-fine").is_dir():
        data["width_pair"] = paired_widths(root)
    if complete:
        aggregate = summarize({k: records[k] for k in available(root)})
        data["study"] = aggregate
        if (root / "refine").is_dir():
            result = replay_refinement(root / "refine", root)
            data["refinement"] = {k: result[k] for k in ("cases", "changes", "runs")}
        numbers, rows = search(root)
        if rows:
            data["screen"] = numbers
            data["sweep"] = {
                key: sorted(
                    (v for v in rows if v["site"] == key), key=lambda r: r["nominal_pf"]
                )
                for key in ("P1", "S1", "P2")
            }
        stored = {}
        if (root / "study.json").is_file():
            stored = read(root / "study.json")
            check_numeric({k: stored[k] for k in aggregate}, aggregate)
            part = predictions(
                stored.get("component"),
                controls_pass=aggregate["sheet_controls_pass"],
                groups=sheet_groups(records),
            )
            audit["study_sha256"] = digest(root / "study.json")
            if part:
                data["part"] = part
        if model is not None:
            if not aggregate["sheet_controls_pass"]:
                raise ValueError("Sheet controls must pass before applying a part")
            value = component_study(root, model, records)
            data["part"] = predictions(
                value, controls_pass=True, groups=sheet_groups(records)
            )
            if "component" in stored:
                check_numeric(stored["component"], value)
                audit["component_archive_checked"] = True
            audit["component_recomputed"] = True
            audit["component_input_sha256"] = digest(model)
        audit["use"] = aggregate["use"]
        audit["screen_candidates"] = numbers["candidates"]
    return data


def overview(data):
    """Static chart for readers without scripting. Use the sheet control grid only."""
    groups = data["groups"]
    g = groups.get(CONFIRM, groups.get("sheet-fine", groups["sheet-base"]))
    cases = g["cases"]
    x0, x1 = 220, 689
    step = (x1 - x0) / 25

    def at(level):
        return x0 + min(25, max(0, -level)) * step

    def label(x, y, value, size=15, color="#163442", weight=400, anchor="start"):
        return f'<text x="{x:.2f}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{value}</text>'

    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 403" role="img" aria-labelledby="title desc">',
        '<title id="title">23 mm π 型板带内最差 S11</title>',
        '<desc id="desc">四种理想装配的独立全波和四端口重建对照。右侧为数值，单位 dB。</desc>',
        '<rect width="1024" height="403" rx="16" fill="#f3f7f6"/>',
        '<g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif">',
        label(30, 45, "23 mm π 型板  ·  带内最差 S11", 25, weight=700),
        label(
            30,
            75,
            f"2402–2480 MHz    /    {g['width']} mm 面端口    /    网格参数 {g['mesh']}    /    数值仿真",
            15,
            "#506a70",
        ),
        label(31, 116, "装配", 15, "#506a70", 600),
        label(785, 116, "逐案全波", 15, "#006756", 600, "end"),
        label(886, 116, "四端口", 15, "#285bb6", 600, "end"),
        label(982, 116, "绝对误差", 15, "#506a70", 600, "end"),
    ]
    for i in range(0, 26, 5):
        x = at(-i)
        lines.extend(
            [
                label(x, 116, str(-i), 14, "#506a70", anchor="middle"),
                f'<path d="M{x},128 V340" stroke="{"#b16222" if i == 10 else "#d3dfde"}" stroke-dasharray="4 4"/>',
            ]
        )
    for index, key in enumerate(STATES):
        row = cases[key]
        y = 151 + index * 54
        v, w = row["worst"], row["predicted"]
        lines.extend(
            [
                label(31, y + 7, TITLES[key], 17, weight=600),
                f'<rect x="{x0}" y="{y - 10}" width="{at(v) - x0:.2f}" height="8" rx="4" fill="#007866"/>',
                f'<rect x="{x0}" y="{y + 2}" width="{at(w) - x0:.2f}" height="8" rx="4" fill="#416fca"/>',
                label(785, y + 6, f"{v:.3f}", 18, "#006756", 600, "end"),
                label(886, y + 6, f"{w:.3f}", 18, "#285bb6", 600, "end"),
                label(982, y + 6, f"{row['error']:.3f}", 17, anchor="end"),
            ]
        )
    lines.extend(
        [
            '<path d="M30,348 H994" stroke="#ccd9d7"/>',
            label(
                31,
                380,
                "横轴单位为 dB，向右表示反射更小。橙色虚线为 −10 dB 门槛。",
                15,
                "#506a70",
            ),
            "</g></svg>",
        ]
    )
    return "\n".join(lines) + "\n"


def build(root, out, *, circuit_check=False, model=None):
    if out.resolve().is_relative_to(root.resolve()):
        raise ValueError("Choose an output directory outside the numerical evidence")
    data = load_data(root, circuit_check=circuit_check, model=model)
    payload = (
        json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    template = (ROOT / "assets/four-port.html").read_text(encoding="utf8")
    if template.count("@DATA@") != 1:
        raise ValueError("Incorrect report template")
    out.mkdir(parents=True)
    save(out / "verification.json", data["verification"])
    (out / "index.html").write_text(
        template.replace("@DATA@", payload), encoding="utf8", newline="\n"
    )
    (out / "overview.svg").write_text(overview(data), encoding="utf8", newline="\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("examples", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument(
        "--circuit-check",
        action="store_true",
        help="Re-run scikit-rf Circuit on each exported assembly",
    )
    ap.add_argument(
        "--s2p",
        type=Path,
        help="Recalculate the component prediction with a reviewed local S2P and check circuits",
    )
    args = ap.parse_args()
    with outcome(args.output):
        build(
            args.examples, args.output, circuit_check=args.circuit_check, model=args.s2p
        )
