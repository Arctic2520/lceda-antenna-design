"""Single-MLCC sensitivity search on the verified sheet-port networks."""

import argparse
import csv
from pathlib import Path

from antenna import read, save
from outcome import outcome, notice
from pi_extract import STATES
from pi_network import LIMIT_DB, MAX_ERROR_DB, checked_load, db, ideal, terminate
from pi_replay import s4p
from pi_stability import replay_study, sheet_groups

SITES = ("P1", "S1", "P2")


def state(site, tenths):
    if site not in SITES or type(tenths) is not int or not 2 <= tenths <= 31:
        raise ValueError("Use one matching capacitor between 0.2 and 3.1 pF")
    parts = {} if site == "S1" else {"S1": "link"}
    parts[site] = tenths / 10
    return parts


def score(networks, site, *, check_spread=False):
    # Use integer tenths throughout selection so a common corner is only solved once.
    raw = {}
    for i in range(2, 32):
        raw[i] = []
        for s, cell in networks:
            g, _ = terminate(s, ideal(state(site, i), cell))
            raw[i].append(float(db(g).max()))
    cases = []
    for i in range(3, 31):
        corners = [max(raw[k]) for k in (i - 1, i, i + 1)]
        worst = max(corners)
        cases.append(
            dict(
                site=site,
                nominal_pf=i / 10,
                low_db=corners[0],
                nominal_db=corners[1],
                high_db=corners[2],
                worst_db=worst,
                all_corners_pass=worst <= LIMIT_DB,
                nominal_control=next(
                    (k for k, v in STATES.items() if v == state(site, i)), None
                ),
            )
        )
        if check_spread:
            rows = [raw[k] for k in (i - 1, i, i + 1)]
            spread = max(max(row) - min(row) for row in rows)
            cases[-1].update(
                max_grid_spread_db=spread,
                within_grid_budget=spread <= MAX_ERROR_DB,
                eligible=worst <= LIMIT_DB and spread <= MAX_ERROR_DB,
                values_db=rows,
            )
    return cases


def search(root, *, circuit_check=False):
    result = replay_study(root)
    grids = sheet_groups(result["runs"])
    base = dict(
        kind="ideal_capacitor_screen",
        assignment={},
        sheet_controls_pass=result["sheet_controls_pass"],
        sheet_mesh_within_budget=result["sheet_mesh_within_budget"],
        board="manual_v17",
        measured=False,
        nominal_min_pf=0.3,
        nominal_max_pf=3.0,
        step_pf=0.1,
        offsets_pf=[-0.1, 0, 0.1],
        port_width_mm=result["sheet_width_mm"],
        sensitive_controls=result["sensitive_verdicts"],
        mesh_sensitive=result["mesh_sensitive"],
        combinations_per_candidate=3 * len(grids),
        inputs={k: result["runs"][k]["batch_sha256"] for k in grids},
    )
    if result["use"] != "circuit_screening":
        return dict(
            **base,
            status="per_assembly_fullwave",
            candidates=0,
            failed_checks=[
                k
                for k in ("sheet_controls_pass", "sheet_mesh_within_budget")
                if not base[k]
            ],
        ), []
    networks = [
        (s4p(root / name / "fixture.s4p"), read(root / name / "review.json")["cell"])
        for name in grids
    ]
    rows = [v for k in SITES for v in score(networks, k)]
    rows.sort(
        key=lambda v: (v["worst_db"], v["nominal_db"], v["site"], v["nominal_pf"])
    )
    best = [next(row for row in rows if row["site"] == k) for k in SITES]
    checks = []
    if circuit_check:
        for row in best:
            i = round(row["nominal_pf"] * 10)
            for k in (i - 1, i, i + 1):
                for s, cell in networks:
                    _, q = checked_load(s, ideal(state(row["site"], k), cell))
                    checks.append(q["max_delta_gamma"])
    return dict(
        **base,
        status="screened",
        candidates=len(rows),
        best_per_site=best,
        passed=sum(v["all_corners_pass"] for v in rows),
        circuit_checks=len(checks),
        max_delta_gamma=max(checks, default=None),
    ), rows


def write_table(root, out, cross_check=False):
    data, rows = search(root, circuit_check=cross_check)
    out.mkdir(parents=True)
    if rows:
        with (out / "ideal.csv").open("x", encoding="ascii", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    else:
        notice("Screening blocked by the sheet controls or mesh sensitivity")
    save(out / "screen.json", data)
    return data


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("study", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--circuit-check", action="store_true")
    args = ap.parse_args()
    with outcome(args.output):
        print(write_table(args.study, args.output, args.circuit_check))
