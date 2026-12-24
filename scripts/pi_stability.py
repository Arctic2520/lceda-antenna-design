"""Matched mesh and terminal-width study for the floating pi network."""

import argparse
from pathlib import Path

from antenna import read, save
from outcome import notice, outcome
from pi_extract import PORTS, STATES
from pi_network import LIMIT_DB, MAX_ERROR_DB
from pi_replay import check_numeric, replay, s4p
from pi_review_em import review

GROUPS = ("sheet-base", "sheet-fine", "narrow-base", "narrow-fine")
CONFIRM = "sheet-confirm"


def sheet_groups(records):
    return (*GROUPS[:2], CONFIRM) if CONFIRM in records else GROUPS[:2]


def available(root):
    if (root / CONFIRM).exists():
        return (*GROUPS, CONFIRM)
    # Never silently omit a confirmation listed in a paired archive.
    if (root / "study.json").is_file() and CONFIRM in read(root / "study.json")["runs"]:
        raise ValueError("Missing confirmation grid from study")
    return GROUPS


def contrast(first, second):
    """Differences between two separate solves, not an estimate of absolute error."""
    result = {}
    for key in ("fullwave", "circuit"):
        changes = {}
        for name in STATES:
            a, b = first["cases"][name], second["cases"][name]
            changes[name] = dict(
                delta_db=b[key + "_db"] - a[key + "_db"],
                same_verdict=a[key + "_pass"] == b[key + "_pass"],
            )
        result[key] = dict(
            cases=changes,
            max_abs_delta_db=max(abs(v["delta_db"]) for v in changes.values()),
            same_order=first[key + "_order"] == second[key + "_order"],
            changed_verdicts=[k for k, v in changes.items() if not v["same_verdict"]],
        )
    return result


def summarize(records):
    if set(records) not in (set(GROUPS), set(GROUPS) | {CONFIRM}):
        raise ValueError("Need sheet and narrow controls on both meshes")
    a, b, c, d = (records[k] for k in GROUPS)
    if (
        any(r["sampling"] != "face" for r in records.values())
        or any(records[k].get("mesh_control") is not None for k in GROUPS)
        or len({r["openems"] for r in records.values()}) != 1
        or a["width_mm"] != b["width_mm"]
        or not 0.6 <= a["width_mm"] <= 0.8
        or c["width_mm"] != 0
        or d["width_mm"] != 0
        or a["mesh"] >= b["mesh"]
        or a["mesh_sha256"] == b["mesh_sha256"]
        or not all(v > u for u, v in zip(a["grid"], b["grid"]))
        or any(r["local_refine"] for r in (a, c))
        or not all(r["local_refine"] for r in (b, d))
        or any(
            r[key] != line[key]
            for r, line in [(a, c), (b, d)]
            for key in ("mesh", "mesh_sha256", "grid")
        )
        or any("holdout" not in r for r in (a, b))
    ):
        raise ValueError("Need paired grids, sheet holdouts and local refinement")
    pairs = {
        "sheet_refinement": contrast(a, b),
        "narrow_refinement": contrast(c, d),
        "width_base": contrast(c, a),
        "width_fine": contrast(d, b),
    }
    sheets = [records[key] for key in sheet_groups(records)]
    if CONFIRM in records:
        e = records[CONFIRM]
        if (
            e.get("mesh_control") != "thirds"
            or e["mesh"] != 36
            or e["mesh"] <= b["mesh"]
            or e["width_mm"] != b["width_mm"]
            or e["width_mm"] != 0.8
            or e["local_refine"] is not True
            or "holdout" not in e
            or not all(v > u for u, v in zip(b["grid"], e["grid"]))
            or len({x["mesh_sha256"] for x in sheets}) != 3
        ):
            raise ValueError(
                "Expected a separate third mesh and an independent holdout"
            )
        pairs["sheet_confirmation"] = contrast(b, e)
        pairs["sheet_span"] = contrast(a, e)
    passed = all(r["method"] == "circuit" and all(r["gates"].values()) for r in sheets)
    sensitive = sorted(
        {name for v in pairs.values() for name in v["fullwave"]["changed_verdicts"]}
    )
    mesh_sensitive = sorted(
        {
            k
            for name, pair in pairs.items()
            if name.startswith("sheet_")
            for comparison in pair.values()
            for k, change in comparison["cases"].items()
            if not change["same_verdict"] or abs(change["delta_db"]) > MAX_ERROR_DB
        }
    )
    # A third run can veto an unstable prediction. It cannot erase a previous
    # discrepancy. This tests sensitivity, not absolute physical accuracy.
    robust = all(
        not v["changed_verdicts"]
        and v["same_order"]
        and v["max_abs_delta_db"] <= MAX_ERROR_DB
        for name, pair in pairs.items()
        if name.startswith("sheet_")
        for v in pair.values()
    )
    return dict(
        kind="simulation",
        measured=False,
        sheet_controls_pass=passed,
        sheet_mesh_within_budget=robust,
        sheet_width_mm=a["width_mm"],
        max_sheet_error_db=max(
            v["error_db"] for r in sheets for v in r["cases"].values()
        ),
        max_holdout_error_db=max(r["holdout"]["error_db"] for r in sheets),
        sensitive_verdicts=sensitive,
        mesh_sensitive=mesh_sensitive,
        comparison=pairs,
        use="circuit_screening" if passed and robust else "per_assembly_fullwave",
        runs={
            name: dict(
                batch_sha256=r["batch_sha256"],
                mesh=r["mesh"],
                grid=r["grid"],
                method=r["method"],
                quality=r["quality"],
                gates=r["gates"],
                max_error_db=max(v["error_db"] for v in r["cases"].values()),
            )
            for name, r in records.items()
        },
    )


def replay_study(root):
    """Only re-evaluate the public numerical controls, never authorize a new part."""
    records = {}
    for name in available(root):
        folder = root / name
        replay(folder)
        records[name] = read(folder / "review.json")
    summary = summarize(records)
    if (root / "study.json").is_file():
        stored = read(root / "study.json")
        check_numeric({key: stored[key] for key in summary}, summary)
    return summary


def reference_summary(root):
    """Small read-only result for an agent. Do not derive a placement from an S1P."""
    from pi_terminal import paired_widths

    result = replay_study(root)
    grids = {}
    for name in available(root):
        record = read(root / name / "review.json")
        grids[name] = dict(
            mesh=record["mesh"],
            width_mm=record["width_mm"],
            max_error_db=result["runs"][name]["max_error_db"],
            controls={
                k: dict(
                    fullwave_worst_db=v["fullwave_db"],
                    circuit_worst_db=v["circuit_db"],
                    fullwave_pass=v["fullwave_pass"],
                )
                for k, v in record["cases"].items()
            },
        )
    widths = paired_widths(root)
    return dict(
        kind="simulation",
        board="manual_v17",
        port_order=list(PORTS),
        source="bundled_four_port_and_independent_fullwave",
        measured=False,
        limit_db=LIMIT_DB,
        assembly_states=STATES,
        assignment={},
        use=result["use"],
        sensitive_controls=result["sensitive_verdicts"],
        mesh_sensitive=result["mesh_sensitive"],
        sheet_controls_pass=result["sheet_controls_pass"],
        sheet_mesh_within_budget=result["sheet_mesh_within_budget"],
        max_sheet_error_db=result["max_sheet_error_db"],
        max_sheet_change_db=max(
            v["fullwave"]["max_abs_delta_db"]
            for k, v in result["comparison"].items()
            if k.startswith("sheet_")
        ),
        max_holdout_error_db=result["max_holdout_error_db"],
        grids=grids,
        p1_width_controls=widths,
    )


def component_study(root, part, records):
    """Apply the reviewed S2P independently to the verified sheet networks."""
    from pi_part import predict

    models = {
        key: predict(part, s4p(root / key / "fixture.s4p"), records[key])
        for key in sheet_groups(records)
    }
    return dict(
        predictions=models,
        kind="component_simulation",
        measured=False,
        mesh_delta_db=models["sheet-fine"]["board_worst_db"]
        - models["sheet-base"]["board_worst_db"],
    )


def study(sheet, narrow, holdouts, out, part=None, confirm=None):
    out.mkdir(parents=True)
    records = {}
    for name, raw, extra in zip(
        GROUPS, [*sheet, *narrow], [*holdouts, None, None], strict=True
    ):
        records[name] = review(raw, out / name, independent=extra)
        replay(out / name)
    if confirm:
        batch, extra = confirm
        records[CONFIRM] = review(batch, out / CONFIRM, independent=extra)
        replay(out / CONFIRM)
    summary = summarize(records)
    if part:
        if summary["sheet_controls_pass"]:
            summary["component"] = component_study(out, part, records)
        else:
            summary["component"] = dict(kind="blocked", reason="failed sheet controls")
    if summary["use"] != "circuit_screening":
        notice(
            "Use full-wave results for each assembly. Inspect sheet comparison and refinement."
        )
    save(out / "study.json", summary)
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path)
    for k in ("sheet", "narrow", "holdout"):
        ap.add_argument(
            "--" + k, type=Path, nargs=2, metavar=("BASE", "FINE"), required=True
        )
    ap.add_argument("--s2p", type=Path)
    ap.add_argument(
        "--confirm",
        type=Path,
        nargs=2,
        metavar=("THIRDS", "HOLDOUT"),
        help="Also check the 36 mesh with three terminal subdivisions",
    )
    args = ap.parse_args()
    with outcome(args.output):
        print(
            study(
                args.sheet,
                args.narrow,
                args.holdout,
                args.output,
                args.s2p,
                args.confirm,
            )["use"]
        )
