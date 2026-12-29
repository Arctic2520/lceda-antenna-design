"""RevB: perturb only the ideal C term of each nominal series S2P model."""

import argparse
import csv
from html import escape
from itertools import permutations
from pathlib import Path

import numpy as np

import pi_catalog
from antenna import read
from outcome import outcome
from pi_convergence import GRIDS, study
from pi_extract import Z0, digest
from pi_network import (
    FREQ,
    LIMIT_DB,
    MAX_ERROR_DB,
    checked_load,
    db,
    ideal,
    require_shape,
    solve,
)
from pi_part import series_load
from pi_replay import s4p

ARCHIVE = pi_catalog.BASE / "parts/sensitivity.json"
ARCHIVE_ID = "27932e735aa35afd6973ac6f3d9eea0f7648c539f80fda4257a49e1463206298"
DELTA_PF = 0.1
INTERVALS = 2000
CAP = 1 / (2j * np.pi * FREQ * 1e-12)
SAMPLES = len(FREQ)


def fixture(s, cell):
    """Terminate only the two unpopulated shunts, retaining J1 and S1."""
    keep, shunt = [0, 2], [1, 3]
    require_shape(s, (SAMPLES, 4, 4))
    loads = ideal({}, cell)[:, [0, 2]]
    sq = s[:, :, shunt] * loads[:, None, :]
    waves, _ = solve(np.eye(2) - sq[:, shunt], s[:, shunt][:, :, keep])
    result = s[:, keep][:, :, keep] + sq[:, keep] @ waves
    require_shape(result, (SAMPLES, 2, 2))
    return result


def coefficients(net, port, nominal):
    """Return u,v,w,x such that Gamma_J1(c) = (u*c + v)/(w*c + x); c in pF."""
    require_shape(port, FREQ.shape)
    require_shape(net, (SAMPLES, 2, 2))
    if not np.isfinite(nominal) or nominal <= DELTA_PF or np.max(abs(port)) >= 1:
        raise ValueError("Need a positive capacitance and lossy series model")
    residual = Z0 * (1 + port) / (1 - port) - CAP / nominal
    a, b = residual - Z0, residual + Z0
    p, q = net[:, 0, 0], net[:, 1, 1]
    r = net[:, 0, 1] * net[:, 1, 0]
    w, x = b - q * a, CAP * (1 - q)
    u, v = p * w + r * a, p * x + r * CAP
    for term in (u, v, w, x):
        require_shape(term, FREQ.shape)
    return u, v, w, x


def stationary(terms):
    """Find the real extrema candidates of |(u*c+v)/(w*c+x)|^2 per frequency."""
    u, v, w, x = terms
    n2, n1, n0 = abs(u) ** 2, 2 * (u * v.conj()).real, abs(v) ** 2
    d2, d1, d0 = abs(w) ** 2, 2 * (w * x.conj()).real, abs(x) ** 2
    a, b, c = n2 * d1 - n1 * d2, 2 * (n2 * d0 - n0 * d2), n1 * d0 - n0 * d1
    disc = b * b - 4 * a * c
    # Stable quadratic formula. A linear derivative has just one root c/q.
    q = -0.5 * (b + np.copysign(np.sqrt(np.maximum(0.0, disc)), b))
    roots = np.full((2, len(a)), np.nan)
    np.divide(q, a, out=roots[0], where=(disc >= 0) & (a != 0))
    np.divide(c, q, out=roots[1], where=(disc >= 0) & (q != 0))
    roots[0, (a != 0) & (q == 0)] = 0
    return roots


def evaluate(terms, c):
    u, v, w, x = terms
    return (u * c + v) / (w * c + x)


def envelope(terms, axis):
    """Enclose max_f dB(c, f) on each C interval at the 81 saved frequencies."""
    u, v, w, x = terms
    # Reject poles anywhere on the interval, not just at the sampled C values.
    vertex = np.divide(
        -(w * x.conj()).real, abs(w) ** 2, out=np.zeros_like(w.real), where=w != 0
    )
    closest = np.clip(vertex, axis[0], axis[-1])
    if np.any(abs(w * closest + x) <= 1e-10 * (abs(w) * axis[-1] + abs(x) + 1)):
        raise ValueError("Unstable loaded network")
    mag = abs(evaluate(terms, axis[:, None]))
    require_shape(mag, (len(axis), len(FREQ)))
    lower = np.minimum(mag[:-1], mag[1:])
    upper = np.maximum(mag[:-1], mag[1:])
    values = np.where(mag[:-1] >= mag[1:], axis[:-1, None], axis[1:, None])
    for candidate in stationary(terms):
        inside = (candidate > axis[0]) & (candidate < axis[-1])
        cols = np.nonzero(inside)[0]
        rows = np.searchsorted(axis, candidate[inside]) - 1
        peak = abs(evaluate(terms, np.where(inside, candidate, axis[0])))[inside]
        key = (rows, cols)
        values[key] = np.where(peak > upper[key], candidate[inside], values[key])
        upper[key] = np.maximum(upper[key], peak)
        lower[key] = np.minimum(lower[key], peak)
    if not np.isfinite(upper).all() or np.max(upper) > 1 + 1e-8:
        raise ValueError("Unphysical input reflection")
    i, j = np.unravel_index(upper.argmax(), upper.shape)

    def peak_db(m):
        return 20 * np.log10(np.maximum(m.max(axis=1), 1e-12))

    return peak_db(mag), peak_db(lower), peak_db(upper), float(values[i, j]), int(j)


def verify_points(terms, s, cell, port, nominal, values):
    """Rebuild full 4-port loads and scikit-rf circuits at endpoints, center and peak."""
    error = 0.0
    for c in sorted(set(values)):
        z = Z0 * (1 + port) / (1 - port) + (1 / c - 1 / nominal) / (
            2j * np.pi * FREQ * 1e-12
        )
        load = ideal({}, cell)
        load[:, 1] = (z - Z0) / (z + Z0)
        g, check = checked_load(s, load)
        error = max(
            error, check["max_delta_gamma"], float(max(abs(g - evaluate(terms, c))))
        )
    if not np.isfinite(error) or error > 1e-8:
        raise ValueError("Series perturbation and full circuit disagree")
    return error


def analyse(nets, port, nominal, previous):
    axis = nominal + np.linspace(-DELTA_PF, DELTA_PF, INTERVALS + 1)
    grids, traces = {}, {}
    for key in GRIDS:
        s, cell, reduced = nets[key]
        terms = coefficients(reduced, port, nominal)
        points, low, high, worst_c, j = envelope(terms, axis)
        err = verify_points(
            terms, s, cell, port, nominal, [axis[0], nominal, axis[-1], worst_c]
        )
        center = db(evaluate(terms, nominal))
        if (
            abs(float(center.max()) - previous[key]["worst_db"]) > 1e-7
            or FREQ[center.argmax()] / 1e6 != previous[key]["worst_mhz"]
        ):
            raise ValueError("Nominal prediction changed")
        traces[key] = (points, low, high)
        grids[key] = dict(
            minus_db=float(points[0]),
            nominal_db=float(center.max()),
            plus_db=float(points[-1]),
            worst_db=float(high.max()),
            worst_pf=worst_c,
            worst_mhz=float(FREQ[j] / 1e6),
            max_delta_gamma=err,
        )
    # For each pair at a COMMON C, bound max(S11_i) - max(S11_j).
    # max_f min_C S11_j <= max_f S11_j(C) <= max_f max_C S11_j.
    differences = np.ptp([traces[k][0] for k in GRIDS], axis=0)
    i = int(differences.argmax())
    spread = float(differences[i])
    for key in GRIDS:
        s, cell, reduced = nets[key]
        err = verify_points(
            coefficients(reduced, port, nominal), s, cell, port, nominal, [axis[i]]
        )
        grids[key]["max_delta_gamma"] = max(err, grids[key]["max_delta_gamma"])
        grids[key]["at_spread_db"] = float(traces[key][0][i])
    bound = max(
        float((traces[a][2] - traces[b][1]).max()) for a, b in permutations(GRIDS, 2)
    )
    summary = dict(
        grids=grids,
        sampled_spread_db=spread,
        spread_pf=float(axis[i]),
        spread_bound_db=bound,
    )
    if nominal in (1.0, 1.1, 1.2):
        summary["spread_curve"] = [
            [float(axis[j]), float(differences[j])]
            for j in sorted(set(range(0, INTERVALS + 1, 20)) | {i})
        ]
    return summary


def identity():
    return dict(
        kind="series_capacitance_sensitivity",
        measured=False,
        tolerance_verified=False,
        independent_assembly_validation=False,
        assignment={},
        plane="J1",
        reference_ohm=50,
        assembly={"P1": "DNP", "P2": "DNP", "S1": "series"},
        nominal_sha256=pi_catalog.REFERENCE_ID,
        catalog_sha256=pi_catalog.CATALOG_ID,
        method="fixed_series_residual",
        delta_pf=DELTA_PF,
        intervals=INTERVALS,
        frequencies_mhz=[2402, 2480],
        points=SAMPLES,
        temperature_c=25,
        bias_v=0,
    )


def compute(directory):
    prior = pi_catalog.stored()
    base = pi_catalog.NETWORK
    if pi_catalog.binding(study(base, circuit_check=True)) != {
        k: v for k, v in prior.items() if k != "models"
    }:
        raise ValueError("Check the terminal study")
    nets = {}
    for key in GRIDS:
        s = s4p(base / key / "fixture.s4p")
        cell = read(base / key / "review.json")["cell"]
        nets[key] = (s, cell, fixture(s, cell))
    models = {}
    for name, entry in pi_catalog.catalog().items():
        port = series_load(directory / (name + ".s2p"), name, entry["sha256"])
        models[name] = analyse(nets, port, entry["nominal_pf"], prior["models"][name])
    if pi_catalog.stored() != prior:
        raise ValueError("Nominal reference changed")
    return identity() | {"models": models}


def stored():
    if digest(ARCHIVE) != ARCHIVE_ID:
        raise ValueError("Changed sensitivity archive")
    return read(ARCHIVE)


def ranking(record):
    models = record["models"]
    parts = pi_catalog.catalog()
    if record != identity() | {"models": models} or set(models) != set(parts):
        raise ValueError("Expected the full fixed-residual study")
    ref = pi_catalog.stored()
    rows = []
    for key, detail in models.items():
        nominal = parts[key]["nominal_pf"]
        grids = detail["grids"]
        if set(grids) != set(GRIDS):
            raise ValueError("Missing mesh")
        for mesh, entry in grids.items():
            if (
                not all(np.isfinite(x) for x in entry.values())
                or not 0 <= entry["max_delta_gamma"] <= 1e-8
                or entry["worst_mhz"] not in FREQ / 1e6
                or abs(entry["worst_pf"] - nominal) > DELTA_PF + 1e-9
                or max(
                    entry[k]
                    for k in ("minus_db", "nominal_db", "plus_db", "at_spread_db")
                )
                > entry["worst_db"] + 1e-8
                or abs(entry["nominal_db"] - ref["models"][key][mesh]["worst_db"])
                > 1e-7
            ):
                raise ValueError("Invalid corner or circuit check")
        low = detail["sampled_spread_db"]
        high = detail["spread_bound_db"]
        if (
            not 0 <= low <= high + 1e-9
            or not np.isfinite(high)
            or not abs(detail["spread_pf"] - nominal) <= DELTA_PF + 1e-9
            or abs(low - np.ptp([e["at_spread_db"] for e in grids.values()])) > 1e-8
        ):
            raise ValueError("Inconsistent mesh bounds")
        worst_grid = max(grids, key=lambda k: grids[k]["worst_db"])
        worst = grids[worst_grid]
        state = (
            "reflection"
            if worst["worst_db"] > LIMIT_DB
            else "mesh"
            if low > MAX_ERROR_DB
            else "unresolved"
            if high > MAX_ERROR_DB
            else "screened"
        )
        rows.append(
            dict(
                model=key,
                nominal_pf=nominal,
                minus_db=max(e["minus_db"] for e in grids.values()),
                nominal_db=max(e["nominal_db"] for e in grids.values()),
                plus_db=max(e["plus_db"] for e in grids.values()),
                worst_db=worst["worst_db"],
                worst_pf=worst["worst_pf"],
                worst_mhz=worst["worst_mhz"],
                worst_grid=worst_grid,
                sampled_spread_db=low,
                spread_bound_db=high,
                spread_pf=detail["spread_pf"],
                status=state,
            )
        )
    return sorted(rows, key=lambda r: (r["worst_db"], r["model"]))


def profile(record, rows):
    """Display maximum differences at equal offsets from each model's own nominal."""

    def x(delta):
        return 60 + (delta + 0.1) * 3750

    def y(value):
        return 254 - value * 196

    marks = []
    for t in (0, 0.25, 0.5, 0.75, 1):
        color = "#bb5032" if t == 1 else "#d6e3e6"
        marks.append(
            f'<path d="M60 {y(t)}H810" stroke="{color}" stroke-dasharray="5 4"/><text x="46" y="{y(t) + 5}" text-anchor="end">{t:g}</text>'
        )
    for t in (-0.1, -0.05, 0, 0.05, 0.1):
        marks.append(f'<text x="{x(t)}" y="279" text-anchor="middle">{t:+.2f}</text>')
    for i, (v, color) in enumerate(
        zip((1.0, 1.1, 1.2), ("#b04a2c", "#1268ba", "#087558"), strict=True)
    ):
        row = next(r for r in rows if r["nominal_pf"] == v)
        series = record["models"][row["model"]]["spread_curve"]
        line = " ".join(f"{x(c - v):.3f},{y(d):.3f}" for c, d in series)
        marks.append(
            f'<polyline points="{line}" stroke="{color}" stroke-width="2.8" fill="none"/>'
        )
        marks.append(
            f'<circle cx="{x(row["spread_pf"] - v)}" cy="{y(row["sampled_spread_db"])}" r="4.5" fill="{color}"/>'
        )
        marks.append(
            f'<text x="{82 + i * 243}" y="24" font-weight="bold" fill="{color}">{v:.1f} pF　峰值 {row["sampled_spread_db"]:.4f} dB</text>'
        )
    return f'<svg viewBox="0 0 864 319" role="img" aria-label="1.0、1.1、1.2 pF 在共同容值偏移下三档网格的差值，单位 dB">{"".join(marks)}<text x="435" y="309" text-anchor="middle">相对各自标称值的偏移量 / pF</text></svg>'


def render(record, rows):
    verdict = {
        "screened": "入围",
        "mesh": "网格差异",
        "reflection": "带内超限",
        "unresolved": "继续加密",
    }
    good = [r for r in rows if r["status"] == "screened"]
    cells = ""
    for r in rows:
        cols = "".join(
            f"<td>{r[k]:.4f}</td>"
            for k in (
                "minus_db",
                "nominal_db",
                "plus_db",
                "worst_db",
                "sampled_spread_db",
                "spread_bound_db",
                "spread_pf",
            )
        )
        cells += f'<tr><th>{escape(r["model"])}</th><td>{r["nominal_pf"]:.1f}</td>{cols}<td class="{r["status"]}">{verdict[r["status"]]}</td></tr>'
    winner = (
        f"入围型号中，{good[0]['nominal_pf']:.1f} pF 的区间最差值最低，为 {good[0]['worst_db']:.3f} dB。"
        if good
        else "没有满足两个条件的型号。"
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RevB 串联电容的容量偏差</title><style>body{{font:16px/1.65 system-ui;color:#193848;background:#f3f6f9;margin:24px auto;padding:0 14px;max-width:1160px;font-variant-numeric:tabular-nums}}section,header{{background:white;border-radius:14px;padding:clamp(15px,3vw,32px);margin:16px 0}}header{{background:#103642;color:white}}h1{{font-size:1.52em}}h2{{font-size:1.18em;margin:0}}p:last-child{{margin-bottom:0}}div{{overflow:auto}}svg{{display:block;max-width:960px;width:100%;min-width:680px;margin:14px auto;font-size:15px}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-size:14px}}th,td{{padding:9px;text-align:right;border-bottom:1px solid #e1e7ed}}tr th:first-child{{text-align:left}}tbody tr:nth-child(odd){{background:#f4f8fa}}a,.screened{{color:#076751}}.mesh,.reflection,.unresolved{{color:#a04d27}}</style>
<header><small>RevB　/　J1　/　50 Ω　/　2402–2480 MHz　/　模型计算</small>
<h1>容量偏差 ±0.1 pF 时，哪些型号值得在同板复测？</h1><p>共 {len(rows)} 个型号，{len(good)} 个入围。{winner}</p></header>
<section><h2>相同容量下，三档网格的带内最差值相差多少？</h2>
<p>横轴以各自的标称值为零点。虚线为 1 dB 复核线，圆点标出 2001 个容量采样中的最大差异。只看标称值和两个端点，可能漏掉区间内部的峰值。</p><div>{profile(record, rows)}</div></section>
<section><h2>按区间内最差 S11 排序</h2>
<p>前三个 dB 列取各档中最差者。每个频点都检查两端和内部驻点。区间最差值须 ≤ −10 dB，同一容量下的网格差异上界须 ≤ 1 dB。峰值 C 指采样网格差异最大时的容量。</p>
<div><table><thead><tr><th>村田型号</th><th>pF</th><th>−0.1</th><th>标称</th><th>+0.1</th><th>区间最差</th><th>差异采样</th><th>差异上界</th><th>峰值 C / pF</th><th>筛选</th></tr></thead><tbody>{cells}</tbody></table></div>
<p>仅改变模型中的理想容量项，保留同一器件在 25 °C、0 V 下的其余串联阻抗。P1、P2 空置。模型未覆盖焊接、材料、转接线或批次差异。频率只检查 81 个离散点。实际换件以同板复测为准。</p>
<a href="sensitivity.csv">下载全表</a>　<a href="sensitivity.json">查看逐档记录</a>　<a href="{pi_catalog.SOURCE}">原始模型来源</a></section></html>"""


def run(out, directory=None):
    if (
        out.exists()
        or out.is_symlink()
        or out.resolve().is_relative_to(pi_catalog.BASE.resolve())
        or (directory and out.resolve().is_relative_to(directory.resolve()))
    ):
        raise ValueError("Use a new directory outside the inputs")
    record = compute(directory) if directory else stored()
    rows = ranking(record)
    page = render(record, rows)
    out.mkdir(parents=True)
    pi_catalog.save_model(out / "sensitivity.json", record)
    with (out / "sensitivity.csv").open("x", encoding="ascii", newline="") as stream:
        table = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        table.writeheader()
        table.writerows(rows)
    (out / "index.html").write_text(page, encoding="utf8")
    return rows


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument(
        "--models", type=Path, help="Rebuild using the reviewed GRM S2P files"
    )
    args = cli.parse_args()
    if args.output.resolve().is_relative_to(pi_catalog.BASE.resolve()) or (
        args.models and args.output.resolve().is_relative_to(args.models.resolve())
    ):
        cli.error("Choose an output outside the inputs")
    with outcome(args.output):
        rows = run(args.output, args.models)
        print(
            len(rows),
            "series models,",
            sum(r["status"] == "screened" for r in rows),
            "screened in simulation",
        )
