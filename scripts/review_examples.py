"""Make a local, read-only walkthrough of placement, RF blockers and mesh decisions."""

import argparse
import json
from pathlib import Path

from antenna import read, save
from joint_record import EXAMPLE, replay
from outcome import outcome
from pi_dashboard import build as historical
from pi_stability import reference_summary
from product import render
from rf_example import example
from selection_plot import figure

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
FAULTS = (
    ("ws63", "branch", "extra_rf_branch", "R9"),
    ("esp32-c3", "keepout", "keepout_conflict gnd-via", "gnd-via"),
)


def blocked(folder, chip, fault, expected, ident):
    result = example(chip, folder, fault)["interface_check"]
    if (
        result["ok"] is not False
        or result["editable"] != []
        or result["reason"] != expected
        or result["blocked_ids"] != [ident]
        or ident not in {q["id"] for q in result["conflicts"]}
    ):
        raise ValueError("Expected the synthetic RF guard to block " + ident)
    return dict(chip=chip, synthetic=True, **result)


def compare(out, check):
    source = EXAMPLES / "v1.9"
    prior = reference_summary(source)
    historical(source, out, circuit_check=check)
    audit = read(out / "verification.json")
    values = [
        prior["grids"][name]["controls"]["input"]["fullwave_worst_db"]
        for name in ("sheet-fine", "sheet-confirm")
    ]
    if (
        prior["use"] != "per_assembly_fullwave"
        or audit["use"] != prior["use"]
        or prior["assignment"]
        or audit["screen_candidates"] != 0
        or not values[0] <= prior["limit_db"] < values[1]
    ):
        raise ValueError("Expected the historical P1 decision to reverse")
    return dict(
        p1_db=values,
        use=prior["use"],
        candidates=0,
        assignment={},
        circuit_checks=sum(g["cases"] for g in audit["circuit_checks"].values()),
    )


def check_reference(path, folder):
    from ws63_board import review
    from ws63_report import report

    data, shapes = review(path)
    if (
        not data["reference_match"]
        or not data["paths_verified"]
        or not data["routes_connected"]
        or data["editable"]
        or data["draw_allowed"]
    ):
        raise ValueError("Use the documented WS63E reference archive for this demo")
    folder.mkdir()
    save(folder / "review.json", data)
    (folder / "index.html").write_text(report(data, shapes), encoding="utf8")
    return dict(
        source=data["reference_url"],
        paths=len(data["paths"]),
        editable=[],
        measured=False,
        mode="read_only",
    )


def build(out, *, check=False, archive=None, refined=None, confirmation=None):
    if refined is None:
        refined = EXAMPLES / "v2.0/convergence"
        if confirmation is None and (EXAMPLES / "v2.0/confirmation").exists():
            confirmation = EXAMPLES / "v2.0/confirmation"
    if any(
        out.resolve().is_relative_to(p.resolve())
        for p in (EXAMPLES, refined, confirmation)
        if p
    ):
        raise ValueError("Choose a new output directory outside the input data")
    out.mkdir(parents=True)
    traces = {}
    selection = replay(traces=traces)
    board = read(EXAMPLE / "record.json")["inspection"]
    picture = figure()
    if picture != (EXAMPLE / "overview.svg").read_text(encoding="utf8"):
        raise ValueError("Selection figure differs from the numerical replay")
    (out / "selection.svg").write_text(picture, encoding="utf8", newline="\n")
    (out / "edges.html").write_text(render(board), encoding="utf8")
    save(out / "selection.json", selection)
    save(out / "edges.json", board)
    data = dict(
        kind="offline_replay",
        measured=False,
        live_eda=False,
        field_solver_run=False,
        provider_calls=0,
        selection=selection,
        guards=[blocked(out / c[1], *c) for c in FAULTS],
        historical=compare(out / "historical", check),
        reference=check_reference(archive, out / "ws63e") if archive else None,
        refined=None,
    )
    if refined:
        from pi_convergence import study
        from pi_resolve import write_results

        review = study(refined, circuit_check=check)
        (out / "terminal").mkdir()
        data["refined"] = write_results(
            refined, out / "terminal", review, check, confirmation=confirmation
        )
    save(out / "review.json", data)
    payload = (
        json.dumps(
            data | dict(traces=traces),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        )
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
    )
    page = (ROOT / "assets/review.html").read_text(encoding="utf8")
    if page.count("@REPLAY@") != 1:
        raise ValueError("Missing report template slot")
    (out / "index.html").write_text(
        page.replace("@REPLAY@", payload), encoding="utf8", newline="\n"
    )
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--circuit-check", action="store_true", help="Also run scikit-rf Circuit"
    )
    parser.add_argument(
        "--ws63-archive",
        type=Path,
        help="Local public WS63E ZIP for an optional read-only check",
    )
    parser.add_argument(
        "--refined", type=Path, help="Add a verified three-grid numerical study"
    )
    parser.add_argument(
        "--confirmation", type=Path, help="Replay nine loads bound to that study"
    )
    args = parser.parse_args()
    with outcome(args.output):
        try:
            result = build(
                args.output,
                check=args.circuit_check,
                archive=args.ws63_archive,
                refined=args.refined,
                confirmation=args.confirmation,
            )
            print("Open", args.output / "index.html")
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            ImportError,
        ) as exc:
            parser.error(str(exc))
