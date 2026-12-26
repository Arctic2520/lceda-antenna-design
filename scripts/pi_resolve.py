"""Robust single-site sensitivity study after the independent assembly checks."""

import csv
from math import isclose
from antenna import read, save
from pi_convergence import GRIDS, FALLBACK, canonical_copy
from pi_network import checked_load, db, ideal
from pi_replay import s4p
from pi_screen import SITES, score, state


def rank(rows):
    """Do not let a deterministic display order silently break an electrical tie."""
    rows.sort(
        key=lambda r: (r["worst_db"], r["nominal_db"], r["site"], r["nominal_pf"])
    )
    eligible = [row for row in rows if row["eligible"]]
    if not eligible:
        return "no_robust_value", None
    if len(eligible) > 1 and isclose(
        eligible[0]["worst_db"], eligible[1]["worst_db"], abs_tol=1e-8, rel_tol=0
    ):
        return "tied_values", None
    return "screened", eligible[0]


def screen(root, study, validate):
    settings = study["policy"]["search"]
    summary = dict(
        kind="ideal_capacitor_screen",
        measured=False,
        assignment={},
        board=study["policy"]["board"],
        status=FALLBACK,
        candidates=0,
        eligible=0,
        proposed_simulation=None,
        component_verified=False,
        conditions=settings,
        grids=list(GRIDS),
        failed_checks=study["failed_checks"],
        checks=0,
        max_delta_gamma=None,
    )
    if study["use"] != "circuit_screening" or study["failed_checks"]:
        return summary, []
    networks = [
        (s4p(root / name / "fixture.s4p"), read(root / name / "review.json")["cell"])
        for name in GRIDS
    ]
    baseline = [study["runs"][k]["cases"]["direct"]["fullwave_db"] for k in GRIDS]
    rows = [row for site in SITES for row in score(networks, site, check_spread=True)]
    for row in rows:
        delta = min(
            base - value
            for case in row["values_db"]
            for base, value in zip(baseline, case, strict=True)
        )
        row["min_gain_vs_direct_db"] = delta
        row["eligible"] = row["eligible"] and delta > 0
    status, best = rank(rows)
    summary.update(
        status=status, candidates=len(rows), eligible=sum(x["eligible"] for x in rows)
    )
    if not best:
        return summary, rows
    if not validate:
        summary["status"] = "require_circuit_check"
        return summary, rows
    if set(study.get("live_cross_check", {})) != set(GRIDS):
        raise ValueError(
            "Cross-check the exported networks before identifying a candidate"
        )
    # Compare all unique terminations, not just the apparent optimum.
    cache = {}
    for row in rows:
        center = round(row["nominal_pf"] * 10)
        for value, group in zip(
            range(center - 1, center + 2), row["values_db"], strict=True
        ):
            for g, (predicted, (s, cell)) in enumerate(
                zip(group, networks, strict=True)
            ):
                key = row["site"], value, g
                if key not in cache:
                    reduced, check = checked_load(
                        s, ideal(state(row["site"], value), cell)
                    )
                    cache[key] = float(db(reduced).max()), check["max_delta_gamma"]
                if abs(cache[key][0] - predicted) > 1e-8:
                    raise ValueError("Candidate sensitivity differs from circuit check")
    summary.update(checks=len(cache), max_delta_gamma=max(v[1] for v in cache.values()))
    summary["proposed_simulation"] = {
        "assembly": state(best["site"], round(best["nominal_pf"] * 10)),
        **best,
    }
    return summary, rows


def write_results(root, out, data, validate):
    from pi_chart import report

    summary, rows = screen(root, data, validate)
    if out != root:
        save(out / "replay.json", data)
    save(out / "screen.json", summary)
    canonical_copy(out / "screen.json", out / "screen.json")
    if rows:
        keys = [k for k in rows[0] if k != "values_db"]
        columns = [
            f"{g}_{offset}_db" for offset in ("low", "nominal", "high") for g in GRIDS
        ]
        with (out / "ideal.csv").open("x", encoding="ascii", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(keys + columns)
            for row in rows:
                writer.writerow(
                    [row[k] for k in keys] + [v for q in row["values_db"] for v in q]
                )
    (out / "index.html").write_text(
        report(root, data, summary, rows), encoding="utf8", newline="\n"
    )
    return summary
