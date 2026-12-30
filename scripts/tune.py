"""One-port measurement review and robust matching search. No EDA writes."""

import argparse
import bisect
import cmath
import csv
from decimal import Decimal, DecimalException
import hashlib
import math
import re
from pathlib import Path
from antenna import save, read
from matching import assess, select, db, PARTS
from itertools import product, combinations
from rf_path import summary
from html import escape


def touchstone(path, *, diagnostic=False):
    return parse_touchstone(path.read_text(encoding="utf-8-sig"), diagnostic=diagnostic)


_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:E[+-]?\d+)?", re.ASCII)


def parse_touchstone(text, *, diagnostic=False, observe=None, details=None):
    """Parse one decoded acquisition. All checks can use the same byte snapshot."""
    points = []
    exponent = {"HZ": -6, "KHZ": -3, "MHZ": 0, "GHZ": 3}
    ref = None
    lines = [s.partition("!")[0].strip().upper() for s in text.splitlines()]
    if details is not None:
        # Report physical source lines, including blank lines and leading comments.
        numbers = [i for i, line in enumerate(lines, 1) if line]
        details.update(
            line=numbers[0] if numbers else None, version="1", error="header"
        )
    lines = [" ".join(s.split()) for s in lines if s]
    if lines and lines[0] == "[VERSION] 2.0":
        if details is not None:
            details.update(version="2.0", error="structure")
        if (
            len(lines) < 7
            or not lines[1].startswith("#")
            or lines[2] != "[NUMBER OF PORTS] 1"
            or lines[-1] != "[END]"
        ):
            raise ValueError("Expected one complete Touchstone 2.0 S1P network")
        key = "[NUMBER OF FREQUENCIES] "
        if (
            not lines[3].startswith(key)
            or lines[4] != "[NETWORK DATA]"
            or lines[3][len(key) :] != str(len(lines) - 6)
        ):
            raise ValueError(
                "Unsupported Touchstone keywords or frequency count mismatch"
            )
        lines = [lines[1], *lines[5:-1]]
        if details is not None:
            numbers = [numbers[1], *numbers[5:-1]]
    for index, line in enumerate(lines):
        if details is not None:
            details.update(
                line=numbers[index],
                error="header" if ref is None else "number",
                mhz=None,
            )
        if line.startswith("#"):
            if details is not None:
                details["error"] = "header"
            unit, s, fmt, r, value = line[1:].split()
            if (
                ref is not None
                or unit not in exponent
                or s != "S"
                or r != "R"
                or fmt not in ("RI", "MA", "DB")
            ):
                raise ValueError(
                    "Expected one explicit S1P header, e.g. # Hz S RI R 50"
                )
            if not _NUMBER.fullmatch(value):
                raise ValueError("Invalid reference impedance")
            ref = float(value)
            if details is not None:
                details.update(
                    unit=unit, format=fmt, header_line=numbers[index], error="reference"
                )
            if not math.isfinite(ref) or ref <= 0:
                raise ValueError("Invalid reference impedance")
            if details is not None:
                details["reference_ohm"] = ref
            continue
        if ref is None:
            raise ValueError("Missing S1P header")
        freq, real, imag = line.split()
        if not all(_NUMBER.fullmatch(x) for x in (freq, real, imag)):
            raise ValueError("Invalid Touchstone number")
        # Convert the decimal unit first. Identical physical grids exported
        # in Hz and MHz must not differ by one floating-point rounding step.
        try:
            f = float(Decimal(freq).scaleb(exponent[unit]))
        except DecimalException as exc:
            raise ValueError("Invalid Touchstone frequency") from exc
        if details is not None:
            details.update(error="order", mhz=f if math.isfinite(f) else None)
        x, y = float(real), float(imag)
        if (
            not all(map(math.isfinite, (f, x, y)))
            or f <= 0
            or (points and f <= points[-1][0])
        ):
            raise ValueError(
                "Expected finite data and strictly increasing positive frequencies"
            )
        if details is not None:
            details["error"] = "reflection"
        if fmt == "RI":
            g = complex(x, y)
        else:
            if (fmt == "MA" and x < 0) or (fmt == "DB" and x >= 0 and not diagnostic):
                raise ValueError("Invalid magnitude")
            g = cmath.rect(x if fmt == "MA" else 10 ** (x / 20), math.radians(y))
        if not math.isfinite(abs(g)):
            raise ValueError("Non-finite reflection")
        if not diagnostic and abs(g) >= 1:
            raise ValueError("Passive load required, check calibration")
        if observe is not None:
            observe(f, fmt, real, imag, x, y)
        points.append((f, g))
    if details is not None:
        details.update(
            error="short" if ref is not None else "header",
            points=len(points),
            line=None,
            mhz=None,
        )
    if len(points) < 3:
        raise ValueError("Too few samples")
    if details is not None:
        details.update(
            error=None, range_mhz=[points[0][0], points[-1][0]], reference_ohm=ref
        )
    return ref, points


def window(path, lo, hi, grid=None):
    return sample_window(*touchstone(path), lo, hi, grid)


def reflection_window(points, lo, hi, grid=None):
    """Keep the acquired complex reflection at native points, including very deep nulls."""
    fs = [f for f, g in points]
    if not fs[0] <= lo < hi <= fs[-1]:
        raise ValueError("Sweep must cover both band edges")
    inside = [f for f in fs if lo <= f <= hi]
    if len(inside) < 3:
        raise ValueError("Need at least three measured points in band")

    def reflection(f):
        if not lo <= f <= hi:
            raise ValueError("Frequency outside the comparison band")
        j = bisect.bisect_left(fs, f)
        g = points[j][1]
        if fs[j] != f:
            a, h = points[j - 1]
            g = h + (g - h) * ((f - a) / (fs[j] - a))
        return g

    return [(f, reflection(f)) for f in (grid or sorted(set(inside + [lo, hi])))]


def sample_window(ref, points, lo, hi, grid=None):
    def impedance(g):
        z = ref * (1 + g) / (1 - g)
        if not math.isfinite(abs(z)) or z.real <= 0:
            raise ValueError("Invalid impedance")
        return z

    return ref, [(f, impedance(g)) for f, g in reflection_window(points, lo, hi, grid)]


def metrics(freq, values, target):
    i = values.index(min(values))
    a = b = i
    if values[i] <= target:
        while a and values[a - 1] <= target:
            a -= 1
        while b + 1 < len(values) and values[b + 1] <= target:
            b += 1
    return dict(
        worst_db=max(values),
        minimum_mhz=freq[i],
        minimum_db=values[i],
        band_edge=i in (0, len(freq) - 1),
        span_mhz=freq[b] - freq[a],
        passes=max(values) <= target,
    )


def smith_chart(traces, z0=50):
    rings = ['<circle r="120" fill="white" stroke="#557689"/>']
    for r in (0.2, 0.5, 1, 2, 5):
        rings.append(f'<circle cx="{120 * r / (1 + r)}" r="{120 / (1 + r)}"/>')
    for x in (0.2, 0.5, 1, 2, 5):
        for sign in (-1, 1):
            rings.append(f'<circle cx="120" cy="{sign * 120 / x}" r="{120 / x}"/>')
    tracks = []
    for label, color, values in traces:
        gs = [(z - z0) / (z + z0) for z in values]
        pts = " ".join(f"{g.real * 120:.3f},{-g.imag * 120:.3f}" for g in gs)
        tracks.append(
            f'<polyline points="{pts}" stroke="{color}" stroke-width="2.7"><title>{escape(label)}</title></polyline><text x="140" y="{-60 + len(tracks) * 32}" fill="{color}">{escape(label)}</text>'
        )
    return f'<svg viewBox="-130 -130 360 260" style="width:100%;max-width:670px" fill="none"><defs><clipPath id="disk"><circle r="120"/></clipPath></defs><g clip-path="url(#disk)" stroke="#d5e3e8" stroke-width=".7">{"".join(rings)}<path d="M-120 0H120"/></g>{"".join(tracks)}</svg>'


def chart(fs, columns, goal):
    floor = min(-20, goal - 3, min(map(min, columns.values())))

    def y(v):
        return 25 + 235 * v / floor

    svg = '<svg viewBox="0 0 850 312" role="img" aria-label="S11 versus frequency in MHz">'
    for v in [0, goal, floor]:
        svg += f'<path d="M75 {y(v)}H810" stroke="#b7c7d2" stroke-dasharray="5 3"/><text x="8" y="{y(v) + 5}">{v:.1f}</text>'
    for i in range(5):
        svg += f'<text x="{75 + i * 735 / 4}" y="287" text-anchor="middle">{fs[0] + i * (fs[-1] - fs[0]) / 4:g}</text>'
    legend = ""
    for (label, vs), color in zip(
        columns.items(),
        ["#0e4674", "#008064", "#b95612", "#8748b4", "#bf2363"],
        strict=False,
    ):
        pts = " ".join(
            f"{75 + 735 * (f - fs[0]) / (fs[-1] - fs[0]):.3f},{y(v):.3f}"
            for f, v in zip(fs, vs, strict=True)
        )
        svg += f'<polyline fill="none" stroke="{color}" stroke-width="2.4" points="{pts}"/>'
        legend += f'<b style="color:{color}">● {label} &nbsp;</b>'
    return legend + svg + "</svg>"


def footprints(path):
    slots = []
    for step in path["steps"]:
        for side in ("shunt", "series"):
            slots.extend((side, ref) for ref in step[side])
    return slots


def constrained(slots, parts=PARTS):
    """Enumerate physical sites, including electrically tied ideal alternatives."""
    if not 1 <= len(slots) <= 3 or len({ref for _, ref in slots}) != len(slots):
        raise ValueError("Expected one to three distinct positions")
    for size in range(len(slots) + 1):
        for sites in combinations(slots, size):
            for group in product(parts, repeat=size):
                yield tuple(
                    (side, ref, *part) for (side, ref), part in zip(sites, group)
                )


def ideal_options(slots):
    for positions in constrained(slots):
        yield tuple((side, k, v) for side, _, k, v in positions)


def alternatives(slots, network):
    options = []
    for sites in combinations(slots, len(network)):
        if [s for s, _ in sites] != [s for s, _, _ in network]:
            continue
        changes = {ref: "link" if side == "series" else "DNP" for side, ref in slots}
        for (_, ref), (_, kind, value) in zip(sites, network):
            changes[ref] = f"{value:g} {'pF' if kind == 'C' else 'nH'}"
        options.append(changes)
    if not options:
        raise ValueError("Footprint mismatch")
    return options


def assign(slots, network):
    choices = alternatives(slots, network)
    return choices[0] if len(choices) == 1 else {}


def run(
    src,
    out,
    lo,
    hi,
    plane,
    kind="measurement",
    z0=50,
    tol=0.05,
    target=-10,
    simulation=None,
    retest=None,
    board=None,
    confirm_load=None,
    absolute=None,
    reference=None,
    manifest=None,
):
    if (
        not plane.strip()
        or not math.isfinite(z0)
        or z0 <= 0
        or not math.isfinite(target)
        or target >= 0
    ):
        raise ValueError(
            "Supply the measurement plane, positive impedance and negative S11 goal"
        )
    if not 0 <= tol < 1 or (
        absolute is not None
        and (len(absolute) != 3 or any(not math.isfinite(a) or a < 0 for a in absolute))
    ):
        raise ValueError("Invalid tolerance")
    ref, rows = window(src, lo, hi)
    fs = [f for f, z in rows]
    measurement = None
    if manifest:
        from bench_session import validate

        measurement = validate(manifest, src)
        if (
            kind != "measurement"
            or measurement.get("kind", "measurement") != "measurement"
            or plane != measurement["plane"]
            or simulation
            or retest
        ):
            raise ValueError("Use one matching measured manifest per run")
    if (
        board
        and kind == "measurement"
        and (not measurement or measurement["plane"] != "bare_load")
    ):
        raise ValueError("Footprint assignment requires a bare_load manifest")
    if re.search(r"\b(?:J1|SMA|U\.?FL|CONNECTOR)\b", plane, re.IGNORECASE):
        if board or confirm_load or simulation or retest or reference:
            raise ValueError(
                "Review connector sweeps separately from load-plane tuning"
            )
        values = [db(z, z0) for _, z in rows]
        result = dict(
            decision="Connector plane only",
            plane=plane,
            manifest=measurement,
            assignment={},
            network=None,
            reference_ohm=z0,
            band_mhz=[lo, hi],
            sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
            metrics={kind: metrics(fs, values, target)},
        )
        out.mkdir(parents=True)
        save(out / "tuning.json", result)
        with (out / "curves.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["MHz", kind])
            writer.writerows(zip(fs, values))
        (out / "report.html").write_text(
            f'<!doctype html><meta charset="utf-8"><h1>{escape(plane)} · 整板反射</h1><p>{escape(kind)} · {lo:g}–{hi:g} MHz · 最差 {max(values):.2f} dB。包含校准面之后的馈线与网络，无法直接分配器件。</p>'
            + chart(fs, {kind: values}, target)
            + f"<h2>史密斯圆图 · {z0:g} Ω</h2>"
            + smith_chart([("Input", "#0e4674", [z for _, z in rows])], z0),
            encoding="utf8",
        )
        return result
    document = read(board) if board else {}
    if (
        "interface_check" in document
        and document["interface_check"].get("ok") is not True
    ):
        raise ValueError("Blocked by interface profile")
    paths = document["rf_paths"] if board else []
    slots = []
    if board:
        selected = [p for p in paths if p["source"] + "." + p["pin"] == confirm_load]
        if (
            len(selected) != 1
            or selected[0]["status"] != "candidate"
            or selected[0]["topology"] not in ("pi", "T", "L", "series", "shunt")
        ):
            raise ValueError(
                "Confirm one unambiguous bare-load path with --confirm-load REF.PIN"
            )
        slots = footprints(selected[0])
        from rf_guard import check_slots

        check_slots(document, selected[0], slots, measurement)
        if len(set(ref for side, ref in slots)) != len(slots):
            raise ValueError("Duplicate reference")
    elif confirm_load:
        raise ValueError("Supply a board for footprint assignment")
    winner = select(
        rows,
        z0,
        tol,
        candidates=ideal_options(slots) if slots else None,
        absolute=absolute,
    )
    options = alternatives(slots, winner) if slots else []
    changes = options[0] if len(options) == 1 else {}
    tied = len(options) > 1
    search_space = dict(
        model="ideal_zero_length",
        parts=PARTS,
        parts_per_site=len(PARTS),
        slots=slots,
        method="exhaustive_with_early_rejection",
        candidates=(1 + len(PARTS)) ** len(slots)
        if slots
        else 1 + 2 * len(PARTS) + 2 * len(PARTS) ** 2,
        three_part_candidates=len(PARTS) ** 3 if len(slots) == 3 else 0,
    )
    samples = assess(rows, z0, winner, tol, absolute)
    columns = {
        kind: [v[1] for v in samples],
        "predicted": [v[2] for v in samples],
        "tolerance": [v[3] for v in samples],
    }

    def record(p, ohm):
        return dict(
            file=p.name,
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
            reference_ohm=ohm,
        )

    inputs = {kind: record(src, ref)}
    stats = {}
    if simulation and kind != "measurement":
        raise ValueError("Use a measured baseline for a simulation comparison")
    for label, p in (("simulation", simulation), ("retest", retest)):
        if p:
            ref2, native = window(p, lo, hi)
            inputs[label] = record(p, ref2)
            stats[label] = metrics(
                [f for f, z in native], [db(z, z0) for f, z in native], target
            )
            columns[label] = [db(z, z0) for f, z in window(p, lo, hi, fs)[1]]
    for label, vs in columns.items():
        if label not in stats:
            stats[label] = metrics(fs, vs, target)
    delta = stats[kind]["worst_db"] - stats["tolerance"]["worst_db"]
    shift = (
        stats[kind]["minimum_mhz"] - stats["simulation"]["minimum_mhz"]
        if simulation
        else None
    )
    network = (
        " → ".join(f"{b} {v:g} {'pF' if k == 'C' else 'nH'}" for b, k, v in winner)
        or "Keep the direct connection"
    )

    from metrics import loss

    for row in stats.values():
        row["mismatch_loss_db"] = loss(row["worst_db"])
    if any(row["mismatch_loss_db"] is None for row in stats.values()):
        raise ValueError("Mismatch loss requires passive in-band data below 0 dB")
    gain = stats[kind]["mismatch_loss_db"] - stats["tolerance"]["mismatch_loss_db"]
    keep = stats[kind]["passes"] and gain < 0.2
    decision = (
        "Keep direct and reserve footprints"
        if keep
        else ("Review match" if winner else "No improvement; goal missed")
    )
    if keep or not winner:
        network = "Optional candidate: " + network if winner else "Direct connection"
    _, allpts = touchstone(src)

    # Use common reference even when the original file uses another impedance.
    def norm(pair):
        g = pair[1]
        return db(ref * (1 + g) / (1 - g), z0)

    frequency = min(allpts, key=norm)[0]
    offset = frequency - (lo + hi) / 2
    trim = "No geometry change inferred"
    if frequency in (allpts[0][0], allpts[-1][0]):
        trim = "Extend sweep before trimming"
    elif abs(offset) > (hi - lo) / 2:
        trim = (
            "Confirm the operating mode first. For a single arm, test "
            + ("shortening" if offset < 0 else "lengthening")
            + " in simulation before matching."
        )
    nominal = None
    if reference:
        from continuous import search

        nominal = search(rows, z0)
    tol_label = (
        f"±{tol * 100:g}%"
        if not absolute
        else f"absolute C/C/L limits {absolute}, otherwise ±{tol * 100:g}%"
    )
    result = dict(
        decision=decision,
        optional_candidate=keep and bool(winner),
        absolute_tolerances=absolute,
        continuous_reference=nominal,
        mismatch_saving_db=gain,
        sweep_minimum_mhz=frequency,
        offset_mhz=offset,
        trim_note=trim,
        inputs=inputs,
        manifest=measurement,
        plane=plane,
        band_mhz=[lo, hi],
        samples=len(fs),
        reference_ohm=z0,
        tolerance=tol,
        goal_db=target,
        network=winner,
        assignment=changes,
        assignment_options=options,
        assignment_status="ideal_tie"
        if tied
        else ("unique" if options else "no_board"),
        search=search_space,
        confirmed_source=confirm_load,
        metrics=stats,
        improvement_db=delta,
        minimum_shift_mhz=shift,
        rf_paths=paths,
    )
    body = "".join(
        f"<tr><td>{k}</td><td>{v['worst_db']:.2f}</td><td>{v['mismatch_loss_db']:.3f}</td><td>{v['minimum_mhz']:.3f}{'*' if v['band_edge'] else ''}</td><td>{v['span_mhz']:.3f}</td><td>{'Pass' if v['passes'] else 'Miss'}</td></tr>"
        for k, v in stats.items()
    )
    note = (
        f"Measured minus simulated minimum frequency {shift:+.3f} MHz."
        if simulation
        else ""
    )
    advice = (
        "Keep the existing direct connection. Test any optional candidate separately."
        if not winner or keep
        else "Test the proposed network at the stated plane."
    )
    if tied:
        advice = (
            "Ideal zero-length tie. Do not select a site without layout or measurement evidence. "
            + escape(str(options))
        )
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Antenna tuning report</title>
<style>body{{max-width:890px;margin:auto;padding:4%;font:16px/1.55 system-ui;color:#16334c}}h1,h2{{line-height:1.2}}section{{padding:16px;background:#eef7f5;border-left:5px solid #008064}}table,svg{{width:100%}}td,th{{border-bottom:1px solid #cad8da;text-align:left;padding:6px}}svg{{font:14px system-ui}}small{{overflow-wrap:anywhere}}@media print{{body{{font-size:12px}}svg{{max-height:235px}}}}</style>
<h1>Antenna tuning report</h1><p>{lo:g}–{hi:g} MHz · {z0:g} Ω · {target:g} dB goal · {len(fs)} evaluation points<br>Reference plane · {escape(plane)}</p>
<section><strong>{decision}</strong><br>Mismatch loss {stats[kind]["mismatch_loss_db"]:.3f} to {stats["tolerance"]["mismatch_loss_db"]:.3f} dB · saving {gain:.3f} dB<br>Full sweep dip {frequency:.2f} MHz ({offset:+.2f} MHz from center). {trim}<br>{("Continuous ideal search " + str(round(nominal["score_db"], 3)) + " dB. ") if nominal else ""}<strong>{network}</strong> {escape(" · ".join(k + " " + v for k, v in changes.items()))}<br>Source to load · ideal parts {tol_label} · predicted worst-case improvement {delta:.2f} dB</section>
<h2>Reflection coefficient · dB vs MHz</h2>{chart(fs, columns, target)}
<table><tr><th>Trace</th><th>Worst dB</th><th>Mismatch loss dB</th><th>Minimum at MHz</th><th>Span MHz</th><th>Goal</th></tr>{body}</table>
<p>{note} * Minimum at a band edge. Span covers contiguous passing samples around the minimum. Metrics use each sweep's own samples plus interpolated edges. Overlays interpolate complex S11 on the baseline grid.</p>
{summary(paths) if board else ""}
<h2>Input impedance · Smith chart · {z0:g} Ω</h2>{smith_chart([("Input", "#0e4674", [z for _, z in rows])], z0)}
<h2>Bench check</h2><p>{advice} Retain the radio reference circuit. Check DC continuity, component parasitics and layout. Repeat the calibrated sweep with the same fixture and enclosure. Predictions include nominal values and tolerance corners.</p>
<small>{"<br>".join(escape(k + " · " + v["file"] + " · " + str(v["reference_ohm"]) + " Ω · SHA256 " + v["sha256"]) for k, v in inputs.items())}</small></html>"""
    out.mkdir(parents=True)
    save(out / "tuning.json", result)
    with (out / "curves.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["MHz", *columns])
        writer.writerows(zip(fs, *columns.values(), strict=True))
    (out / "report.html").write_text(page, encoding="utf8")
    print(network, round(delta, 3), "dB")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--band", type=float, nargs=2, required=True)
    ap.add_argument(
        "--plane",
        required=True,
        help="Common calibrated reference plane for all traces",
    )
    ap.add_argument(
        "--kind", choices=["measurement", "simulation", "synthetic"], required=True
    )
    ap.add_argument(
        "--confirm-load",
        help="Confirmed REF.PIN and unmatched load measured after the network",
    )
    ap.add_argument("--z0", type=float, default=50)
    ap.add_argument("--tol", type=float, default=0.05)
    ap.add_argument("--target", type=float, default=-10)
    for name in ("simulation", "retest", "board"):
        ap.add_argument("--" + name, type=Path)
    tolerance = ap.add_mutually_exclusive_group()
    tolerance.add_argument(
        "--absolute",
        nargs=3,
        type=float,
        default=[0.05, 0.1, 0.1],
        metavar=("C1_pF", "C10_pF", "L3_nH"),
    )
    tolerance.add_argument(
        "--relative-only", dest="absolute", action="store_const", const=None
    )
    ap.add_argument("--reference", choices=["continuous"])
    ap.add_argument(
        "--layout-line",
        action="store_true",
        help="Screen only the 23 mm pi fixture at its direct J1 plane, no footprint assignment",
    )
    ap.add_argument("--manifest", type=Path, help="Verified per-sweep measurement JSON")
    args = vars(ap.parse_args())
    from outcome import outcome

    with outcome(args["out"]):
        args["lo"], args["hi"] = args.pop("band")
        try:
            if args.pop("layout_line"):
                if (
                    any(
                        args[k]
                        for k in (
                            "board",
                            "simulation",
                            "retest",
                            "manifest",
                            "confirm_load",
                            "reference",
                        )
                    )
                    or args["plane"] != "J1"
                    or args["z0"] != 50
                ):
                    raise ValueError(
                        "Use only the 50 ohm J1 direct sweep of the pi fixture"
                    )
                from line_screen import report

                report(
                    args["src"],
                    args["out"],
                    args["lo"],
                    args["hi"],
                    args["target"],
                    args["kind"],
                )
            else:
                run(**args)
        except (ValueError, OSError, ArithmeticError, KeyError) as e:
            ap.error(str(e))
