"""Read-only RF diagnostics for paired JLCEDA Pro boards and schematics."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import zipfile

from board_inputs import number, parse, pcb_parts, require, snapshot, unlinked, text
from board_ports import identify, trace
from board_example import CHIPS, CASES, fixture

DEFAULTS = dict(
    span=14.0, depth=8.0, edge_margin=0.15, return_margin=0.10, stitch=1.5, launch=0.4
)
TEMPLATE = Path(__file__).resolve().parents[1] / "assets/rf/board-review.html"
ERRORS = (
    OSError,
    ValueError,
    KeyError,
    IndexError,
    TypeError,
    ArithmeticError,
    AttributeError,
    RecursionError,
    zipfile.BadZipFile,
    RuntimeError,
)


def limits(**kw):
    values = DEFAULTS | kw
    require(values.keys() == DEFAULTS.keys(), "unknown_setting")
    for key, limit in zip(DEFAULTS, (500, 500, 20, 5, 10, 2), strict=True):
        n = number(values[key])
        require(
            (0 <= n if key.endswith("margin") else 0 < n) and n <= limit,
            "invalid_review_limits",
        )
    return values


def _path(g):
    from board_geometry import polygons, rings

    return "".join(
        "M" + " ".join(f"{x:.4f},{y:.4f}" for x, y in ring) + "Z"
        for poly in polygons(g)
        for ring in rings(poly)
    )


def _feature(f):
    from board_geometry import box_list

    result = dict(
        index=f.index,
        kind=f.kind,
        id=f.key,
        layers=list(f.layers),
        net=f.net,
        ref=f.ref,
        terminal=f.terminal,
        box=box_list(f.shape),
        path=_path(f.shape),
    )
    if f.axis is not None:
        result.update(width_mm=f.width, ends=[list(p) for p in f.axis.coords])
    if f.hole is not None:
        result.update(hole=_path(f.hole), through=f.through)
    return result


def _sheets(board):
    sheets = []
    for key, title, rows in board.pages:
        segments = []
        for k, i, r in rows:
            if k == "LINE" and r.get("lineGroup"):
                segments.append(
                    dict(
                        wire=text(r["lineGroup"]),
                        xy=[number(r[p]) for p in ("startX", "startY", "endX", "endY")],
                    )
                )
        up = any(
            k == "COMPONENT" and r.get("yAxisDirection") == "up" for k, _, r in rows
        )
        sheets.append(dict(id=key, title=title, y_up=up, segments=segments))
    return sheets


def _suppress(paths):
    """A structural candidate must never escape an unresolved board check."""
    for p in paths:
        if p["candidates"]:
            p["protected"] = sorted(set(p["protected"] + p["candidates"]))
            p["candidates"] = []


def analyze(board, idx, cfg, *, compact=False):
    from board_geometry import build, edges, box_list, ERRORS as GEOMETRY_ERRORS
    from board_return import check
    from board_schematic import compare

    issues = []

    def note(code, *, features=(), **data):
        issues.append(dict(code=code, features=list(features), **data))

    parts = pcb_parts(board)
    pins = compare(board, parts)
    devices = identify(parts, pins)
    paths = trace(parts, pins, devices)
    for code in sorted(set(board.notes)):
        note(code)
    if not devices:
        note("supported_radio_missing")
    if sum(p["role"] == "communication" for p in paths) > 1:
        note("separate_radios")
    if not any(p["role"] == "communication" for p in paths):
        note("communication_port_missing")
    for d in devices:
        for code in d["issues"]:
            note(code, ref=d["ref"])
        for port in d["ports"]:
            for code in port["issues"]:
                note(code, terminal=port["terminal"])
    mismatched = [p["terminal"] for p in pins if p["status"] == "review"]
    if mismatched:
        note("pin_review", terminal=mismatched[0], count=len(mismatched))
    for p in paths:
        for code in p["issues"]:
            note(code, terminal=p["source"])
    scene = None
    boundary = None
    surfaces = []
    signals = []
    shapes = []
    order = []
    verified = False
    try:
        scene = build(board, parts)
        order = list(scene.order)
        verified = scene.verified
        for r in scene.issues:
            note(**r)
        surfaces = edges(scene, cfg["span"], cfg["depth"], cfg["edge_margin"])
        signals = check(
            scene,
            paths,
            margin=cfg["return_margin"],
            stitch_mm=cfg["stitch"],
            launch_mm=cfg["launch"],
        )
        for record in signals:
            for item in record["issues"]:
                note(**item)
        if not any(e["windows"] for e in surfaces):
            note("no_clear_window")
        boundary = dict(
            box=box_list(scene.outline),
            area_mm2=round(scene.outline.area, 6),
            cutouts=len(scene.outline.interiors),
            path=_path(scene.outline),
        )
        if not compact:
            shapes = [_feature(f) for f in scene.features]
            lookup = {}
            for f in scene.features:
                if f.terminal:
                    lookup.setdefault(f.terminal, []).append(f.index)
            for pin in pins:
                pin["features"] = lookup.get(pin["terminal"], [])
            by_ref = {f.ref: f.index for f in scene.features if f.kind == "COMPONENT"}
            for i in issues:
                if not i["features"]:
                    i["features"] = lookup.get(i.get("terminal"), [])
                    if not i["features"] and i.get("ref") in by_ref:
                        i["features"] = [by_ref[i["ref"]]]
    except GEOMETRY_ERRORS as exc:
        reason = str(exc)
        note(
            reason
            if reason
            in {
                "outline_missing",
                "unsupported_rectangle_transform",
                "multiple_or_touching_outlines",
                "ambiguous_outline",
                "invalid_contour",
                "arc_too_large",
                "invalid_coordinate",
                "too_many_edges",
            }
            else "unsupported_geometry"
        )
    if issues:
        _suppress(paths)
    if not compact:
        for pin in pins:
            pin.setdefault("features", [])
    counts = Counter(p["status"] for p in pins)
    result = dict(
        pcb_index=idx,
        board_id=board.uid,
        title=board.title,
        version=board.version,
        synthetic=board.synthetic,
        status="review_required" if issues else "inspection_complete",
        draw_allowed=False,
        editable=[],
        radio_devices=devices,
        paths=paths,
        issues=issues,
        pin_counts={k: counts[k] for k in ("matched", "review", "unused")},
        reference=signals,
        layer_order=order,
        stack_verified=verified,
        outline=boundary,
        edges=surfaces,
        features=shapes,
        pins=[] if compact else pins,
        schematics=[] if compact else _sheets(board),
    )
    return result


def _scan(source, files, cfg, board, compact):
    require(board is None or type(board) is int and board >= 1, "invalid_board_index")
    try:
        import shapely

        if int(shapely.__version__.split(".")[0]) < 2:
            raise ImportError
    except ImportError as exc:
        raise ValueError("Install Shapely 2 to review native boards") from exc
    results = []
    for i, b in enumerate(parse(source, files), 1):
        if board is not None and i != board:
            continue
        results.append(analyze(b, i, cfg, compact=compact))
    require(results, "board_out_of_range")
    return results


def review(
    source=None, *, demo=None, case="clear", board=None, compact=False, **options
):
    cfg = limits(**options)
    require((source is None) != (demo is None), "choose_source_or_example")
    if demo:
        files = fixture(demo, case)
        source = Path(next(iter(files)))
        digest = hashlib.sha256(files[source.name]).hexdigest()
        kind = "synthetic"
    else:
        require(case == "clear", "case_requires_demo")
        source = unlinked(source)
        digest, files = snapshot(source)
        kind = "project"
    boards = _scan(source, files, cfg, board, compact)
    if not demo:
        require(snapshot(source)[0] == digest, "project_changed")
    return dict(
        schema="antenna-board-review/1",
        mode="read_only",
        origin=kind,
        synthetic=bool(demo or any(b["synthetic"] for b in boards)),
        example=demo,
        case=case if demo else None,
        settings=cfg,
        source_snapshot=digest,
        source_files=len(files),
        source_unchanged=True,
        measured=False,
        model_requests=0,
        board_writes=0,
        solver_runs=0,
        draw_allowed=False,
        editable=[],
        status="review_required"
        if any(b["issues"] for b in boards)
        else "inspection_complete",
        boards=boards,
    )


def for_tool(root, name, *, depth=8, board=None, span=14):
    """Limit model output to diagnostics, with no raw project text or instructions."""
    try:
        root = Path(root).resolve(strict=True)
        p = Path(name)
        require(
            name and not p.anchor and ".." not in p.parts and ":" not in str(p),
            "relative_file_required",
        )
        source = unlinked(root / p)
        require(source.is_relative_to(root), "outside_workspace")
        report = review(source, depth=depth, board=board, span=span, compact=True)

        def identifier(s):
            return (
                s
                if re.fullmatch(r"[a-zA-Z]{1,8}[0-9]{1,6}(?:\.[0-9]{1,4})?", s)
                else "?"
            )

        result = []
        for b in report["boards"]:
            result.append(
                dict(
                    pcb_index=b["pcb_index"],
                    status=b["status"],
                    pin_counts=b["pin_counts"],
                    layer_order=b["layer_order"],
                    issues=dict(Counter(x["code"] for x in b["issues"])),
                    radios=[
                        dict(
                            kind=d["kind"],
                            ref=identifier(d["ref"]),
                            family=d.get("family"),
                        )
                        for d in b["radio_devices"]
                    ][:16],
                    paths=[
                        dict(
                            source=identifier(t["source"]),
                            role=t["role"],
                            protected=[identifier(r) for r in t["protected"]][:24],
                            candidates=[identifier(r) for r in t["candidates"]],
                        )
                        for t in b["paths"]
                    ][:16],
                    window_edges=[
                        e["edge"] for e in b["edges"] if e["state"] == "fits_geometry"
                    ],
                    traces=[
                        dict(
                            source=identifier(r["source"]),
                            passed=r["passed"],
                            signal_passed=r["signal_passed"],
                            return_passed=r["return_passed"],
                            order_status=r["order_status"],
                            gap_count=sum(
                                not s["covered"] for s in r["reference_spans"]
                            ),
                        )
                        for r in b["reference"]
                    ][:16],
                )
            )
        return dict(
            mode="read_only",
            status=report["status"],
            source_snapshot=report["source_snapshot"],
            source_unchanged=True,
            synthetic=report["synthetic"],
            boards=result,
            editable=[],
            draw_allowed=False,
        )
    except ERRORS:
        raise ValueError(
            "Use a stable local .eprj3 or .epro2 project, Shapely 2 and a valid PCB index"
        ) from None


def _cell(value):
    s = str(value)
    return (
        "'" + s
        if s.lstrip().startswith(("=", "-", "+", "@"))
        or s.startswith(("\t", "\n", "\r"))
        else s
    )


def write_report(stage, result):
    raw = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    # Project strings remain inert even inside script type=application/json.
    payload = (
        raw.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    )
    layout = TEMPLATE.read_text(encoding="utf-8")
    require(layout.count("@BOARD_REVIEW@") == 1, "missing_report_template")
    (stage / "index.html").write_text(
        layout.replace("@BOARD_REVIEW@", payload), encoding="utf8", newline="\n"
    )
    (stage / "review.json").write_text(raw + "\n", encoding="utf8", newline="\n")
    with (stage / "pins.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        table = csv.writer(stream)
        table.writerow(
            [
                "PCB",
                "位号",
                "引脚",
                "原理图页",
                "图纸引脚名",
                "图纸网标",
                "PCB 网络",
                "PCB 焊盘",
                "结果",
                "原因",
            ]
        )
        for board in result["boards"]:
            for p in board["pins"]:
                s = p["schematic"]
                table.writerow(
                    [
                        _cell(t)
                        for t in [
                            board["pcb_index"],
                            p["ref"],
                            p["pin"],
                            s.get("page", ""),
                            s.get("name", ""),
                            " | ".join(s.get("labels", [])),
                            p["net"],
                            " | ".join(p["pad_ids"]),
                            p["status"],
                            " | ".join(p["reasons"]),
                        ]
                    ]
                )
    files = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(stage.iterdir())
    }
    status = dict(
        status=result["status"],
        exit_code=0 if result["status"] == "inspection_complete" else 3,
        source_snapshot=result["source_snapshot"],
        source_unchanged=True,
        draw_allowed=False,
        files=files,
    )
    (stage / "status.json").write_text(
        json.dumps(status, indent=2) + "\n", encoding="utf8", newline="\n"
    )


def run(source, out, **options):
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError("Use a new report directory")
    source = unlinked(source) if source else None
    if source and source.suffix.lower() == ".eprj3":
        require(
            not out.resolve().is_relative_to(source.parent),
            "Choose an output outside the project",
        )
    result = review(source, **options)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        target = Path(temp) / "report"
        target.mkdir()
        write_report(target, result)
        if source:
            require(snapshot(source)[0] == result["source_snapshot"], "project_changed")
        if out.exists() or out.is_symlink():
            raise FileExistsError("Existing output")
        target.rename(out)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", help="Local .eprj3 or .epro2")
    parser.add_argument("output", type=Path, help="New directory outside the project")
    parser.add_argument(
        "--board", type=int, help="One-based PCB index (default: all boards)"
    )
    parser.add_argument("--demo", choices=CHIPS)
    parser.add_argument("--case", choices=CASES, default="clear")
    for key, value in DEFAULTS.items():
        parser.add_argument(
            "--" + key.replace("_", "-"),
            type=float,
            default=value,
            help=f"mm (default {value:g})",
        )
    args = vars(parser.parse_args(argv))
    source = args.pop("source")
    out = args.pop("output")
    try:
        result = run(source, out, **args)
    except ERRORS as exc:
        print("Review stopped:", str(exc)[:160], file=sys.stderr)
        return 2
    for b in result["boards"]:
        print(
            "PCB",
            b["pcb_index"],
            b["status"],
            "pin counts",
            b["pin_counts"],
            "issues",
            len(b["issues"]),
        )
    print(out / "index.html")
    return 0 if result["status"] == "inspection_complete" else 3


if __name__ == "__main__":
    sys.exit(main())
