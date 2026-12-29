"""Robust single-site sensitivity study after the independent assembly checks."""

import csv
from math import isclose
from antenna import read, save
from pi_convergence import GRIDS, FALLBACK, canonical_copy
from pi_network import LIMIT_DB, MAX_ERROR_DB, checked_load, db, ideal, terminate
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


def ranking_sensitivity(rows):
    """Compare robust scores with each grid in isolation, keeping the eligible set fixed."""
    eligible = [r for r in rows if r["eligible"]]
    if len(eligible) < 2:
        return None
    first, second = eligible[:2]

    def describe(r):
        return dict(site=r["site"], nominal_pf=r["nominal_pf"], worst_db=r["worst_db"])

    local = {}
    for i, grid in enumerate(GRIDS):
        scores = [(max(case[i] for case in r["values_db"]), r) for r in eligible]
        best = min(value for value, _ in scores)
        local[grid] = [
            dict(site=r["site"], nominal_pf=r["nominal_pf"], worst_db=value)
            for value, r in scores
            if isclose(best, value, rel_tol=0, abs_tol=1e-8)
        ]
    return dict(
        first=describe(first),
        second=describe(second),
        gap_db=second["worst_db"] - first["worst_db"],
        by_grid=local,
        stable_first=all(
            len(winners) == 1
            and all(winners[0][k] == first[k] for k in ("site", "nominal_pf"))
            for winners in local.values()
        ),
    )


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
    summary["ranking_sensitivity"] = ranking_sensitivity(rows)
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


def fine_sweep(root, study, candidate):
    """Interpolate the load, never the full-wave spectra or the frequency grid."""
    center = round(candidate["nominal_pf"] * 1000)
    site = candidate["site"]
    loads = state(site, round(center / 100))
    networks = [
        (s4p(root / g / "fixture.s4p"), read(root / g / "review.json")["cell"])
        for g in GRIDS
    ]
    direct = [study["runs"][g]["cases"]["direct"]["fullwave_db"] for g in GRIDS]
    rows = []
    for ff in range(center - 100, center + 101):
        loads[site] = ff / 1000
        scores = [
            float(db(terminate(s, ideal(loads, cell))[0]).max()) for s, cell in networks
        ]
        rows.append(
            dict(
                pf=ff / 1000,
                **dict(zip(GRIDS, scores, strict=True)),
                worst_db=max(scores),
                spread_db=max(scores) - min(scores),
                gain_db=min(a - b for a, b in zip(direct, scores, strict=True)),
            )
        )
    peak = max(rows, key=lambda r: r["spread_db"])
    worst = max(rows, key=lambda r: r["worst_db"])
    return dict(
        kind="ideal_circuit",
        samples=len(rows),
        site=site,
        step_pf=0.001,
        worst_db=worst["worst_db"],
        worst_pf=worst["pf"],
        max_spread_db=peak["spread_db"],
        max_spread_pf=peak["pf"],
        within_limits=(
            worst["worst_db"] <= LIMIT_DB
            and peak["spread_db"] <= MAX_ERROR_DB
            and min(r["gain_db"] for r in rows) > 0
        ),
    ), rows


def write_results(root, out, data, validate, *, confirmation=None):
    from pi_chart import report

    summary, rows = screen(root, data, validate)
    traces = {}
    if confirmation is not None:
        from pi_confirm import summary as confirm

        summary["confirmation"] = confirm(root, confirmation, traces=traces)
    candidate = summary["proposed_simulation"] or summary.get("confirmation")
    if candidate:
        summary["fine_sweep"], sweep = fine_sweep(root, data, candidate)
        with (out / "tolerance.csv").open("x", encoding="ascii", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(sweep[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(sweep)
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
        report(root, data, summary, rows, traces=traces), encoding="utf8", newline="\n"
    )
    return summary
