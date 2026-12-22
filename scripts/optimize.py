"""Budgeted best-first search of discrete PCB geometries with openEMS confirmation."""

import argparse
import itertools
import math
from pathlib import Path

from antenna import evaluate, read, save
from planar import SCAN, geometry


def domain(config):
    p = dict(config)
    opt = p.pop("optimization")
    if (
        not isinstance(opt, dict)
        or "scan" in p
        or set(opt)
        - {
            "axes",
            "hold_tip",
            "min_trials",
            "max_trials",
            "reserve_db",
        }
    ):
        raise ValueError("不能同时使用 scan 和 optimization，请检查优化参数名。")
    axes = opt["axes"]
    allowed = SCAN.get(p["type"], set()) - {"clearance_mm", "gap_mm"}
    if not isinstance(axes, dict) or not axes or not set(axes) <= allowed:
        raise ValueError("只能调整平面天线的几何参数，板框、净空和端口间隙固定。")
    hold = opt.get("hold_tip", False)
    if type(hold) is not bool or (
        hold and (p["type"] not in ("mifa", "meander") or "tail_mm" in axes)
    ):
        raise ValueError("固定末端仅适用于蛇形结构，此时尾长由程序计算。")
    for k, vs in axes.items():
        if (
            not isinstance(vs, list)
            or p[k] not in vs
            or any(
                type(x) not in (float, int)
                or not math.isfinite(x)
                or x <= 0
                or (k == "folds" and type(x) is not int)
                for x in vs
            )
            or sorted(set(vs)) != vs
        ):
            raise ValueError(f"{k} 需要严格递增的正数列表，且包含原始值。")
    budget = opt["max_trials"]
    minimum = opt.get("min_trials", 1)
    reserve = opt.get("reserve_db", 0)
    if (
        math.prod(map(len, axes.values())) > 4096
        or type(budget) is not int
        or type(minimum) is not int
        or not 1 <= minimum <= budget <= 64
        or type(reserve) not in (int, float)
        or not 0 <= reserve <= 100
    ):
        raise ValueError(
            "参数组合最多 4096 个，求解预算为 1 至 64 次，余量须为非负数。"
        )
    lo, hi = p["band_mhz"]
    f = p["target_mhz"]
    span = p["span_fraction"]
    if not (
        0 < span < 0.8
        and 0 < f * (1 - span) <= lo < f < hi <= f * (1 + span)
        and type(p["s11_limit_db"]) in (float, int)
        and -200 <= p["s11_limit_db"] < 0
        and p["port_ohm"] > 0
    ):
        raise ValueError("需要有效的频段、端口和负数门限。")
    if not (
        12 <= p["mesh"] <= 154
        and 2 <= p["z_cells"] < 20
        and 1 <= p.get("subdivisions", 1) < 4
        and 0.25 <= p.get("air_wavelengths", 0.45) <= 1.9
    ):
        raise ValueError("需为加密网格与扩大空气域保留空间。")
    geometry(p)

    def tip(q):
        return (
            q["feed_mm"] + q["trace_mm"] + 2 * q["folds"] * q["pitch_mm"] + q["tail_mm"]
        )

    start = tuple(v.index(p[k]) for k, v in axes.items())
    valid = {}
    rejected = []
    for indices in itertools.product(*(range(len(v)) for v in axes.values())):
        params = {k: v[i] for (k, v), i in zip(axes.items(), indices)}
        if hold:
            q = p | params
            params["tail_mm"] = round(p["tail_mm"] + tip(p) - tip(q), 7)
        try:
            geometry(p | params)
            valid[indices] = params
        except ValueError as exc:
            rejected.append({"parameters": params, "reason": str(exc)})
    return p, valid, start, rejected, budget, reserve


def choose(remaining, history):
    """Take an untried immediate neighbour of the best available observation."""

    def key(item):
        point, prior = item
        delta = tuple(x - y for x, y in zip(point, prior["index"]))
        distance = sum(map(abs, delta))
        return (
            distance,
            prior["score"],
            tuple(-abs(x) for x in delta),
            tuple(-x for x in delta),
        )

    return min(itertools.product(remaining, history), key=key)


def search(config, root, solve=evaluate):
    p, remaining, start, rejected, budget, reserve = domain(config)
    root.mkdir(parents=True)
    save(root / "config.json", config)
    save(root / "domain.json", {"eligible": len(remaining), "rejected": rejected})
    history = []
    status = []
    points = []
    limit = p["s11_limit_db"]
    fine = dict(
        mesh=p["mesh"] + 6,
        z_cells=p["z_cells"] + 1,
        subdivisions=p.get("subdivisions", 1) + 1,
    )

    def measure(index, params, phase, parent=None, settings=None):
        case = f"case{len(history):02d}"
        settings = settings or {}
        trial = p | params | settings
        r = solve(root / case, trial, status)
        row = dict(
            case=case,
            index=index,
            phase=phase,
            parent=parent,
            parameters=params,
            settings=settings,
            score=r["score"],
            result=r,
        )
        history.append(row)
        save(root / "history.json", history)
        print(phase, params, round(r["score"], 3), flush=True)
        return row

    confirmed = set()
    checks = []
    fine_baseline = None
    while remaining and len(points) < budget:
        if not points:
            index, prior = start, None
        else:
            index, prior = choose(remaining, points)
        row = measure(
            index, remaining.pop(index), "search", prior["case"] if prior else None
        )
        points.append(row)
        pool = [q for q in points if q["index"] not in confirmed]
        best = min(pool, key=lambda q: q["score"])
        if (
            (
                len(points) >= config["optimization"].get("min_trials", 1)
                and best["score"] <= limit - reserve
            )
            or not remaining
            or len(points) == budget
        ):
            if fine_baseline is None:
                fine_baseline = measure(
                    start,
                    points[0]["parameters"],
                    "baseline_fine",
                    points[0]["case"],
                    fine,
                )
            check = (
                fine_baseline
                if best["index"] == start
                else measure(
                    best["index"], best["parameters"], "fine", best["case"], fine
                )
            )
            boundary = measure(
                best["index"],
                best["parameters"],
                "boundary",
                check["case"],
                fine
                | {"air_wavelengths": round(p.get("air_wavelengths", 0.45) + 0.1, 6)},
            )
            worst = max(a["score"] for a in [best, check, boundary])
            from metrics import convergence, loss

            additional = dict(
                stability=convergence([a["result"] for a in (best, check, boundary)])
            )
            if p.get("verify_pml"):
                if p.get("boundary", "MUR") != "MUR":
                    raise ValueError("PML cross-check requires MUR baseline")
                extra = measure(
                    best["index"],
                    best["parameters"],
                    "pml",
                    check["case"],
                    fine | dict(boundary="PML_8"),
                )
                worst = max(worst, extra["score"])
                additional = dict(
                    pml=extra["case"],
                    stability=convergence(
                        [a["result"] for a in (best, check, boundary, extra)]
                    ),
                )
            confirmed.add(best["index"])
            verification = dict(
                search=best["case"],
                fine=check["case"],
                boundary=boundary["case"],
                worst_db=worst,
                passed=worst <= limit,
                mismatch_loss_db=loss(worst),
                **additional,
            )
            checks.append(verification)
            save(root / ("check_" + best["case"] + ".json"), verification)
            if worst <= limit or not remaining or len(points) == budget:
                break
    winner = min(checks, key=lambda c: c["worst_db"])
    final = next(v for v in history if v["case"] == winner["fine"])
    summary = dict(
        baseline=points[0]["case"],
        baseline_fine=fine_baseline["case"],
        trials=len(points),
        solves=len(history),
        limit_db=limit,
        **winner,
    )
    save(root / "optimization.json", summary)
    save(
        root / "selection.json",
        dict(
            case=final["case"],
            parameters=final["parameters"],
            result=final["result"],
            verification=summary,
        ),
    )
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    from outcome import outcome

    with outcome(args.output):
        try:
            root = args.output.resolve()
            result = search(read(args.config), root)
            print(result, flush=True)
            from matching import review

            review(root)
            raise SystemExit(0 if result["passed"] else 3)
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            RuntimeError,
            OSError,
        ) as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
