"""Search reserved PCB edges, lateral offsets and structures under the same RF limits."""

import argparse
import json
import math
import shutil
from itertools import product
from pathlib import Path
from antenna import read, save, evaluate, verified_case
from metrics import combine, convergence, loss, margin
from outcome import outcome
from pcb_source import Board, EDGES
from pcb_copy import snapshot, fingerprint, apply
from planar import geometry, SCAN, cover
from project_view import render
from placement_review import (
    publish,
    confirm,
    evidence_digest,
    make_preview,
    file_sum,
    STATES,
)


def finite(x):
    return type(x) in (float, int) and math.isfinite(x)


def candidates(board, cfg):
    common = cfg["common"]
    offsets, edges, structures = cfg["offsets_mm"], cfg["edges"], cfg["structures"]
    if set(cfg) - {
        "common",
        "offsets_mm",
        "edges",
        "structures",
        "tolerance_corners",
        "cover",
        "efficiency",
    }:
        raise ValueError("Unexpected search option")
    if (
        not 0 < len(edges) * len(offsets) * len(structures) <= 96
        or not all(finite(v) for v in offsets)
        or any(e not in EDGES for e in edges)
    ):
        raise ValueError("Invalid search grid")
    if len(set(edges)) != len(edges) or len(set(offsets)) != len(offsets):
        raise ValueError("Duplicate edge or offset")
    if {
        "type",
        "cover",
        "existing_copper",
        "optimization",
        "scan",
        "far_field",
    } & common.keys():
        raise ValueError("Use common board and simulation settings only")
    if type(cfg.get("efficiency", False)) is not bool or (
        cfg.get("efficiency") and common.get("copper_model") != "sheet"
    ):
        raise ValueError("Efficiency requires sheet copper")
    if not (
        common["band_mhz"][0] < common["target_mhz"] < common["band_mhz"][1]
        and common["s11_limit_db"] < 0
    ):
        raise ValueError("Check frequency band and S11 goal")
    plans = []
    rejects = []
    for i, (edge, offset, shape) in enumerate(product(edges, offsets, structures)):
        kind = shape["type"]
        if (
            kind not in SCAN
            or kind == "dipole"
            or set(shape)
            - {"type", "folds", "pitch_mm", "depth_mm", "tail_mm", "short_mm", "top_mm"}
        ):
            raise ValueError("Expected edge radiator geometry")
        p = common | shape
        if "short_mm" not in SCAN[kind]:
            p.pop("short_mm", None)
        for k in ("feed_mm", "short_mm"):
            if k in p:
                p[k] = round(p[k] + offset, 7)
        label = dict(
            id=f"c{i:02d}", edge=edge, offset_mm=offset, type=kind, feed_mm=p["feed_mm"]
        )
        try:
            model, plan = board.prepare(p, edge=edge, simulation_only=True)
        except ValueError as exc:
            rejects.append(label | dict(reason=str(exc)))
            continue
        plans.append((label, p, model, plan))
    return plans, rejects


def corners(model, tolerance):
    if tolerance is None:
        return {}
    if not isinstance(tolerance, dict) or set(tolerance) - {"er", "trace_mm"}:
        raise ValueError("Invalid tolerance keys")
    de, dw = tolerance.get("er", 0.2), tolerance.get("trace_mm", 0.05)
    if (
        not all(finite(v) and v > 0 for v in (de, dw))
        or model["er"] - de < 1
        or model["trace_mm"] <= dw
    ):
        raise ValueError("Invalid corner ranges")
    result = {}
    for e, w in product([-1, 1], repeat=2):
        p = model.copy()
        p["er"] = round(model["er"] + e * de, 7)
        p["trace_mm"] = round(model["trace_mm"] + w * dw, 7)
        # Preserve the feed and short centerlines and the open-tip x position.
        for k in ("top_mm", "feed_mm", "short_mm", "tail_mm"):
            if k in p:
                p[k] = round(p[k] - w * dw / 2, 7)
        geometry(p)
        result[f"er{e:+d}_w{w:+d}"] = p
    return result


def variations(m, cfg):
    fine = m | dict(
        mesh=m["mesh"] + 6,
        z_cells=m["z_cells"] + 1,
        subdivisions=m.get("subdivisions", 1) + 1,
        far_field=cfg.get("efficiency", False),
    )
    follow = fine | dict(far_field=False)
    checks = {
        "base": m,
        "fine": fine,
        "air": follow
        | dict(air_wavelengths=round(m.get("air_wavelengths", 0.45) + 0.1, 6)),
    }
    if m.get("verify_pml"):
        if m.get("boundary", "MUR") != "MUR":
            raise ValueError("Use MUR baseline for PML comparison")
        checks["pml"] = follow | dict(boundary="PML_8")
    extra = corners(follow, cfg.get("tolerance_corners"))
    if "cover" in cfg:
        cover(cfg)
        extra["cover"] = follow | dict(cover=cfg["cover"])
    return checks, extra


def assess(label, model, results, checks):
    if set(results) == {"base"}:
        worst = results["base"]["score"]
        if worst <= model["s11_limit_db"]:
            raise ValueError("A passing baseline requires all verification cases")
        return label | dict(
            passed=False,
            stability=dict(converged=False, reason="Base gate missed"),
            worst_db=worst,
            mismatch_loss_db=loss(worst),
            detune_margin_mhz=None,
            total_efficiency=None,
            cover_db=None,
            cases={"base": worst},
        )
    primary = [v for k, v in results.items() if k != "cover"]
    stability = convergence([results[k] for k in checks])
    worst = max(v["score"] for v in primary)
    return label | dict(
        passed=worst <= model["s11_limit_db"],
        worst_db=worst,
        mismatch_loss_db=loss(worst),
        stability=stability,
        detune_margin_mhz=combine([v["detune_margin_mhz"] for v in primary]),
        total_efficiency=results["fine"].get("total_efficiency")
        if stability["converged"]
        else None,
        cover_db=results.get("cover", {}).get("score"),
        cases={k: v["score"] for k, v in results.items()},
    )


def sort_rows(rows):
    compare_eff = all(
        r["total_efficiency"] is not None
        for r in rows
        if r["passed"] and r["stability"]["converged"]
    )

    def key(r):
        m = r["detune_margin_mhz"]
        return (
            not r["passed"],
            not r["stability"]["converged"],
            -min(m["up"], m["down"]) if m else 0,
            -(r["total_efficiency"] or 0) if compare_eff else 0,
            r["id"],
        )

    return sorted(rows, key=key)


def run(
    source,
    cfg,
    out,
    plan_only=False,
    draw=False,
    replay=None,
    resume=None,
    *,
    approval=None,
    config_path=None,
):
    if approval and (not replay or not draw):
        raise ValueError("Confirmation requires --replay and --draw")
    if draw and (not replay or not approval or plan_only):
        raise ValueError(
            "Review index.html first. Then use --replay, --draw and --confirm-preview"
        )
    config_file_hash = file_sum(config_path) if config_path else None
    if config_path and read(config_path) != cfg:
        raise ValueError("Configuration changed before planning")
    mode = (
        "plan" if plan_only else "replay" if replay else "resume" if resume else "solve"
    )
    if replay and resume:
        raise ValueError("Specify one recovery mode")
    if resume and out.resolve().is_relative_to(resume.resolve()):
        raise ValueError("Use a new destination")
    source = source.resolve(strict=True)
    if (
        out.resolve().is_relative_to(source.parent)
        or replay
        and out.resolve().is_relative_to(replay.resolve())
    ):
        raise ValueError("Use a fresh output outside source and replay")
    before = snapshot(source.parent)
    pcb = Board(source)
    plans, rejects = candidates(pcb, cfg)
    out.mkdir(parents=True)
    design = dict(
        source_hash=fingerprint(before),
        config=cfg,
        viable=[t[0] for t in plans],
        rejected=rejects,
    )
    save(out / "plan.json", design)
    if not plans:
        publish(out, pcb, design, 0, "no_geometry", mode=mode)
        return 3
    if (replay or resume) and read((replay or resume) / "plan.json") != design:
        raise ValueError("Replay source or settings changed")
    jobs = [(label, p, m, plan, *variations(m, cfg)) for label, p, m, plan in plans]
    budget = sum(len(checks) + len(extra) for *_, checks, extra in jobs)
    if plan_only:
        publish(out, pcb, design, budget, "plan", mode=mode)
        return 0
    rows = []
    for label, p, m, plan, checks, extra in jobs:
        root = (replay or out) / label["id"]
        if not replay:
            root.mkdir()
        results = {}
        log = []
        for k, trial in (checks | extra).items():
            folder = root / k
            prev = resume / label["id"] / k if resume else None
            if prev and (prev / "checksums.json").is_file():
                _, prior, _, _ = verified_case(prev)
                if prior != trial:
                    raise ValueError("Recovery settings changed")
                folder.mkdir()
                for name in (
                    "input.json",
                    "checksums.json",
                    "sweep.csv",
                    "antenna.s1p",
                    "geometry.json",
                    "result.json",
                    "run.log",
                    "pattern.csv",
                ):
                    if (prev / name).is_file():
                        shutil.copyfile(prev / name, folder / name)
                log.append(dict(case=k, status="complete", reused=True))
                save(root / "execution.json", log)
            elif not replay:
                evaluate(folder, trial, log)
            from screening import converged

            if (
                not (root / "execution.json").is_file()
                or not (folder / "checksums.json").is_file()
            ):
                raise ValueError("Missing case evidence")
            _, actual, _, r = verified_case(folder)
            trace = (folder / "run.log").read_text(encoding="utf8", errors="replace")
            if actual != trial or not converged(trace) or "Unused primitive" in trace:
                raise ValueError("Invalid case, geometry or termination")
            r["detune_margin_mhz"] = margin(
                folder / "sweep.csv", m["band_mhz"], m["s11_limit_db"]
            )
            results[k] = r
            if k == "base" and r["score"] > m["s11_limit_db"]:
                break
        row = assess(label, m, results, checks)
        rows.append(row)
        save(out / "progress.json", rows)
    if snapshot(source.parent) != before:
        raise ValueError("Source changed during comparison")
    ranked = sort_rows(rows)
    save(out / "ranking.json", ranked)
    report(out, ranked)
    win = ranked[0]

    def emit(stage, preview=None, changes=None):
        publish(out, pcb, design, budget, stage, ranked, preview, changes, mode)

    if not win["passed"]:
        emit("goal_missed")
        return 3
    if not win["stability"]["converged"]:
        emit("unstable")
        return 4
    if win["type"] not in ("ifa", "mifa"):
        emit("simulation_only")
        return 4 if draw else 0
    label, params, model, _ = next(p for p in plans if p[0]["id"] == win["id"])
    actual, plan = pcb.prepare(params, edge=label["edge"])
    if actual != model:
        raise ValueError("Different placement geometry")
    g = geometry(model)
    if config_path and config_file_hash != file_sum(config_path):
        raise ValueError("Configuration changed during comparison")
    evidence = evidence_digest(replay or out, ranked)
    preview = make_preview(
        pcb, design, win, plan, g, evidence, config_file_hash, ranking=ranked
    )
    if draw:
        try:
            confirm(approval, replay, preview, evidence, config_path)
        except (ValueError, OSError, KeyError, TypeError):
            emit("approval_changed")
            raise
        dest = out / "placement"
        dest.mkdir()
        save(dest / "plan.json", plan | dict(source_hash=fingerprint(before)))
        save(dest / "derived.json", model)
        save(dest / "verification.json", win | dict(limit_db=model["s11_limit_db"]))
        try:
            changes = apply(pcb, plan, g, dest, before)
            render(pcb, dest)
        except Exception:
            emit("unverified", preview)
            raise
        emit("verified", preview, changes)
    else:
        emit("pending", preview)
    return 0


def report(out, rows):
    lines = [
        "# 位置与结构联合复核",
        "",
        "外壳单列。未通过初筛的行只列初筛值。效率取稳定方案加密网格的目标频点。",
        "",
        "|候选|板边|偏移 mm|结构|最差 dB|失配损耗 dB|低 / 高频平移余量 MHz|总效率|外壳 dB|直连 / 稳定|",
        "|---|---|---:|---|---:|---:|---|---|---:|---|",
    ]
    for r in rows:
        m = r["detune_margin_mhz"]
        shifts = (
            " / ".join(
                ("≥" if k in m["lower_bound"] else "") + f"{m[k]:.2f}"
                for k in ("down", "up")
            )
            if m
            else "—"
        )
        eff = r["total_efficiency"]
        cover = r["cover_db"]
        label = "通过" if r["passed"] else "未过"
        state = "通过" if r["stability"]["converged"] else "未确认"
        lines.append(
            "|"
            + "|".join(
                [
                    r["id"],
                    r["edge"],
                    str(r["offset_mm"]),
                    r["type"],
                    f"{r['worst_db']:.2f}",
                    str(round(r["mismatch_loss_db"], 4))
                    if r["mismatch_loss_db"] is not None
                    else "—",
                    shifts,
                    f"{eff:.2%}" if eff is not None else "—",
                    f"{cover:.2f}" if cover is not None else "—",
                    label + " / " + state,
                ]
            )
            + "|"
        )
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf8")


def cli_summary(out):
    info = read(out / "decision.json")
    stage = info["stage"]
    return dict(
        stage=stage,
        message=STATES[stage],
        report="index.html",
        edge_counts={edge: info["edges"][edge]["count"] for edge in EDGES},
        budget=info["solves_upper_bound"],
        verified_cases=info["verified_cases"],
        selected=info["selected"],
        copy_verified=info["copy_verified"],
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path)
    ap.add_argument("config", type=Path)
    ap.add_argument("output", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--replay", type=Path)
    mode.add_argument("--resume", type=Path)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--plan-only", action="store_true")
    group.add_argument("--draw", action="store_true")
    ap.add_argument(
        "--confirm-preview", help="SHA-256 of the reviewed proposal from a prior run"
    )
    args = ap.parse_args()
    with outcome(args.output) as description:
        try:
            code = run(
                args.source,
                read(args.config),
                args.output,
                args.plan_only,
                args.draw,
                args.replay,
                args.resume,
                approval=args.confirm_preview,
                config_path=args.config,
            )
            summary = cli_summary(args.output)
            description["message"] = summary["message"]
            print(json.dumps(summary, ensure_ascii=False))
            raise SystemExit(code)
        except (ValueError, KeyError, RuntimeError, OSError, TypeError) as exc:
            ap.error(str(exc))
