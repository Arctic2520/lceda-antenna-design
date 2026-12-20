"""Compare planar topologies on a common board and apply the best eligible design."""

import argparse
from pathlib import Path
from antenna import read, save
from pcb_source import Board
from pcb_copy import snapshot
from project import verify_run, run
from optimize import search, domain
from matching import review
from compare import render
from design_report import publish

LABELS = {
    "mifa": "Meandered inverted F",
    "ifa": "Inverted F",
    "meander": "Meandered monopole",
    "monopole": "Straight monopole",
    "inverted_l": "Inverted L",
}


def prepare(board, configs):
    seen = set()
    models = []
    reference = None
    for c in configs:
        kind = c["type"]
        if kind not in LABELS or kind in seen:
            raise ValueError("Expected distinct planar structures")
        seen.add(kind)
        p, plan = board.prepare(c, simulation_only=True)
        domain(p)
        shared = {
            k: p.get(k)
            for k in (
                "board_mm",
                "existing_copper",
                "height_mm",
                "er",
                "tan_delta",
                "trace_mm",
                "feed_mm",
                "gap_mm",
                "margin_mm",
                "target_mhz",
                "band_mhz",
                "span_fraction",
                "port_ohm",
                "mesh",
                "z_cells",
                "subdivisions",
                "air_wavelengths",
                "clearance_mm",
                "s11_limit_db",
            )
        }
        shared.update(
            {
                k: c["optimization"].get(k)
                for k in ("min_trials", "max_trials", "reserve_db")
            }
        )
        if {"feed_mm", "trace_mm"} & c["optimization"]["axes"].keys() or (
            reference and reference != shared
        ):
            raise ValueError(
                "Keep board, feed, material, mesh, target and trial budgets identical"
            )
        reference = shared
        models.append((c, p))
    if len(models) < 2:
        raise ValueError("Supply at least two structures")
    return models


def rank(rows):
    return sorted(rows, key=lambda r: (not r["passed"], r["worst_db"], r["type"]))


def compare(source, configs, out, reuse=None, draw=False):
    source = source.resolve(strict=True)
    if out.resolve().is_relative_to(source.parent) or (
        reuse and out.resolve().is_relative_to(reuse.resolve())
    ):
        raise ValueError("Use a new output outside the source and simulation folders")
    if source.suffix.lower() != ".eprj3":
        raise ValueError(
            "Use product.py to inspect packed boards before selecting a supported local project"
        )
    original = snapshot(source.parent)
    models = prepare(Board(source), configs)
    out.mkdir(parents=True)
    roots = {}
    rows = []
    for config, model in models:
        kind = config["type"]
        root = (reuse or out) / kind
        roots[kind] = root
        if not reuse:
            search(model, root)
        opt, _ = verify_run(root, model)
        scores = [
            read(root / opt[k] / "result.json")["score"]
            for k in ("search", "fine", "boundary")
        ]
        rows.append(
            dict(
                type=kind,
                passed=opt["passed"],
                worst_db=max(scores),
                scores=scores,
                solves=opt["solves"],
                parameters=read(root / "selection.json")["parameters"],
            )
        )
        save(out / "progress.json", rows)
    if snapshot(source.parent) != original:
        raise ValueError("Board changed during comparison")
    rows = rank(rows)
    save(out / "ranking.json", rows)
    render([roots[r["type"]] for r in rows], out / "curves.html")
    lines = [
        "# Antenna selection",
        "",
        "All scores are worst in-band S11 in dB. Ranking uses the least favorable of the three simulations.",
        "",
        "| Structure | Search | Fine mesh | Larger air box | Worst | Gate |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        lines.append(
            "| "
            + LABELS[r["type"]]
            + " | "
            + " | ".join(f"{v:.2f}" for v in [*r["scores"], r["worst_db"]])
            + " | "
            + ("Pass" if r["passed"] else "Miss")
            + " |"
        )
    win = rows[0]
    kind = win["type"]
    lines += [
        "",
        ("Selected " + LABELS[kind] if win["passed"] else "No structure passed")
        + ". Component matching is excluded from the ranking.",
    ]
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    if not win["passed"]:
        publish(out, roots[kind], rows, LABELS, False)
        return 3
    if not reuse:
        review(roots[kind])
    if draw:
        if kind not in ("ifa", "mifa"):
            print("Winner needs an isolated feed. Review its network before placement.")
            publish(out, roots[kind], rows, LABELS, False)
            return 4
        status = run(
            source,
            out / "placement",
            next(c for c, p in models if c["type"] == kind),
            reuse=roots[kind],
        )
        if status:
            return status
    publish(out, roots[kind], rows, LABELS, draw)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument(
        "--candidates",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "assets/nearlink_candidates.json",
    )
    ap.add_argument("--reuse", type=Path)
    ap.add_argument("--draw", action="store_true")
    args = ap.parse_args()
    try:
        raise SystemExit(
            compare(
                args.source, read(args.candidates), args.output, args.reuse, args.draw
            )
        )
    except (ValueError, KeyError, TypeError, RuntimeError, OSError) as e:
        ap.error(str(e))
