"""Read-only RevB bench policy. Keep acquisition order separate from engineering advice.

Only compare repeated measurements from the same assembly and setup. No bare-load
impedance, reference-plane shift, board edits or automatic part assignment here.
"""

import math
import re
from statistics import median

import bench_parts
from bench_precision import minimum_excess, pair_at_risk
from bench_session import NUMERIC_EPS_DB as EPS, distinguish

VERSION = "revb.2"
TARGET = -10.0
LOAD_LIMIT = -20.0
MAX_GAP = 0.975
# Local review thresholds, not an uncertainty model or VNA accuracy spec.
REPEAT_FACTOR = 2.0
MAX_DELTA_GAMMA = 0.1
METADATA = ("board_id", "instrument", "calibration_id", "fixture", "posture")
COMPONENT = ("value", "part_number", "tolerance", "lot")
SUPPORT = ("calibration", "assembly")
LABELS = ("A", "A", "B", "B", "A2", "A2")
SLOTS = ("A1", "A2", "B1", "B2", "R1", "R2")


def filled(value):
    return (
        isinstance(value, str)
        and 0 < len(value.strip()) <= 120
        and not re.search(r"[\x00-\x1f\x7f]", value)
        and not value.strip().upper().startswith(("RECORD_", "REPLACE_", "DEMO-"))
        and value.strip().casefold()
        not in {"n/a", "unknown", "synthetic", "不详", "未知", "待填", "-"}
    )


def bound_digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


def _capacitance(text, *, tolerance=False):
    value = re.sub(r"\s+", "", text).lower()
    if tolerance:
        value = re.sub(r"^(?:±|\+/-|\+-)", "", value)
    matched = re.fullmatch(r"([0-9]*\.?[0-9]+)pf", value)
    return float(matched[1]) if matched else 0.0


def _check_part(part, issue):
    if (
        not isinstance(part, dict)
        or part.get("site") != "S1"
        or not all(filled(part.get(k)) for k in COMPONENT)
    ):
        issue("part", "B", "missing")
        return
    if re.fullmatch(
        r"(?:0+(?:\.0+)?(?:ohms?|ω|r0*)?|link|dnp|dni|open|nc|未装|不贴)",
        re.sub(r"\s+", "", part["value"].casefold()),
    ):
        issue("unchanged_part", "B")
        return
    pf = _capacitance(part["value"])
    pm = _capacitance(part["tolerance"], tolerance=True)
    if not 0 < pm < pf:
        issue("part_value", "B", "missing")
        return
    try:
        row = bench_parts.lookup(part["part_number"])
    except (OSError, ValueError):
        issue("catalog", "B", "missing")
        return
    if row and (pf, pm) != (row["nominal_pf"], bench_parts.DELTA_PF):
        issue("part_mismatch", "B")


def _paired(summary, load):
    records = summary["sweeps"]
    if summary["plane"] not in ("J1", "SMA") or summary["reference_ohm"] != 50:
        raise ValueError("RevB requires a known 50 ohm plane")
    if summary["band_mhz"] != [2402, 2480] or summary["limit_db"] != (
        LOAD_LIMIT if load else TARGET
    ):
        raise ValueError("Unexpected RevB band or target")
    states = ["LOAD"] * len(records) if load else list(LABELS[: len(records)])
    if (
        len(records) not in ((1, 2) if load else (2, 4, 6))
        or [r["state"] for r in records] != states
    ):
        raise ValueError("Unexpected repeat order")
    if len(summary["repeat"]) != len(records) // 2:
        raise ValueError("Missing repeat data")
    for r in records:
        if not math.isfinite(r["worst_db"]) or r["passes"] != (
            r["worst_db"] <= summary["limit_db"]
        ):
            raise ValueError("Invalid band result")


def check_repeat(a, b, r, load, limit, issue):
    """Evaluate an intact pair even if another pair has a broken file."""
    state = a["state"]
    values = [a["worst_db"], b["worst_db"]]
    spread = abs(values[0] - values[1])
    nearest = min(abs(x - limit) for x in values)
    peak = r["max_delta_gamma"]
    if not math.isfinite(peak) or not 0 <= peak <= 2.0 or r["state"] != state:
        raise ValueError("Invalid complex repeat difference")
    if peak > MAX_DELTA_GAMMA + EPS:
        issue("phase_repeat", state)
    elif (r.get("printed_delta_upper") or 0) > MAX_DELTA_GAMMA + EPS:
        issue("rounding_phase", state)
    if load and max(values) < limit:
        # Use |Γ| here: a very small reflection near the noise floor can
        # have a large spread in dB while remaining far below the limit.
        x, y = [10 ** (v / 20) for v in values]
        if 10 ** (limit / 20) - max(x, y) < REPEAT_FACTOR * abs(x - y) - EPS:
            issue("load_margin", state)
    if not load:
        if a["passes"] != b["passes"]:
            issue("split", state)
        elif nearest > EPS and nearest < REPEAT_FACTOR * spread - EPS:
            issue("margin", state)
    if (
        a["passes"] == b["passes"]
        and (not load or max(values) < limit)
        and pair_at_risk(a, b, limit, load, REPEAT_FACTOR, EPS)
    ):
        issue("rounding_margin", state)


def _pair_info(summary, load, issue):
    _paired(summary, load)
    entries = summary["sweeps"]
    label = "LOAD" if load else "board"
    if summary["max_gap_mhz"] > MAX_GAP + 1e-9:
        issue("coarse", label)
    if summary["interpolated_edges_mhz"]:
        issue("edge", label)
    for row in entries:
        if abs(row["worst_db"] - summary["limit_db"]) <= EPS:
            issue("boundary", row["state"])
        elif row.get("printed_bounds_db"):
            lo, hi = row["printed_bounds_db"]
            if lo <= summary["limit_db"] + EPS and hi >= summary["limit_db"] - EPS:
                issue("rounding", row["state"])
    pairs = []
    for i, r in enumerate(summary["repeat"]):
        a, b = entries[2 * i : 2 * i + 2]
        check_repeat(a, b, r, load, summary["limit_db"], issue)
        state = a["state"]
        values = [a["worst_db"], b["worst_db"]]
        limit = summary["limit_db"]
        spread = abs(values[0] - values[1])
        peak = r["max_delta_gamma"]
        pairs.append(
            dict(
                state=state,
                passes_all=max(values) <= limit,
                median_db=median(values),
                worst_db=max(values),
                margin_db=limit - max(values),
                spread_db=spread,
                max_delta_gamma=peak,
                peak_mhz=r.get("peak_mhz"),
                printed_delta_upper=r.get("printed_delta_upper"),
                upper_mhz=r.get("upper_mhz"),
            )
        )
    return pairs


def decide(board, load=None, facts=None, *, synthetic=False):
    """Summaries are built from raw S1P by bench_check, never imported JSON results."""
    if board is None and load is None:
        raise ValueError("Supply board or load sweeps")
    facts = {} if facts is None else facts
    if not isinstance(facts, dict) or not isinstance(facts.get("support", {}), dict):
        raise ValueError("Invalid measurement record")
    source = board if board else load
    issues = []

    def issue(code, where="setup", level="retest"):
        row = {"code": code, "where": where, "level": level}
        if row not in issues:
            issues.append(row)

    pairs = _pair_info(board, False, issue) if board else []
    stage = pairs[-1]["state"] if board else "LOAD"
    loads = _pair_info(load, True, issue) if load else []
    if load:
        if load["load_role"] != "independent":
            issue("load_identity", "LOAD", "missing")
        if len(load["sweeps"]) != 2:
            issue("load_count", "LOAD", "missing")
        if any(not item["passes"] for item in load["sweeps"]):
            issue("load_mismatch", "LOAD")
        if board:
            if board["plane"] != load["plane"]:
                issue("plane", "LOAD")
            if not board.get("same_load_grid", False):
                issue("grid", "LOAD")
    else:
        issue("load_count", "LOAD", "missing")
    if board and facts.get("plane") not in (None, board["plane"]):
        issue("plane")
    if board and load and facts.get("load_plane") != source["plane"]:
        if facts.get("load_plane"):
            issue("plane", "LOAD")
        else:
            issue("load_setup", "LOAD", "missing")
    if load and facts.get("load_role", load["load_role"]) != load["load_role"]:
        issue("load_changed", "LOAD")
    if (
        board
        and load
        and facts.get("load_calibration_id") != facts.get("calibration_id")
    ):
        if filled(facts.get("load_calibration_id")) and filled(
            facts.get("calibration_id")
        ):
            issue("calibration_changed", "LOAD")
        else:
            issue("load_setup", "LOAD", "missing")
    if (
        board
        and load
        and not all(filled(facts.get(k)) for k in ("load_id", "load_calibration_id"))
    ):
        issue("load_setup", "LOAD", "missing")
    if board:
        if not all(filled(facts.get(k)) for k in METADATA):
            issue("metadata", "setup", "missing")
        if facts.get("manual_revb") is not True:
            issue("assembly", "setup", "missing")
        if facts.get("setup_unchanged") is not True:
            issue(
                "changed" if facts.get("setup_unchanged") is False else "unconfirmed",
                "setup",
                "retest" if facts.get("setup_unchanged") is False else "missing",
            )
        count = facts.get("ufl_mating_count")
        if type(count) is not int or count < 0:
            issue("count", "setup", "missing")
        elif count > 20:
            issue("wear", "setup", "note")
        if len(pairs) >= 2:
            _check_part(facts.get("replacement"), issue)
    synthetic = bool(
        synthetic
        or facts.get("kind") == "synthetic"
        or any(s and s.get("kind") == "synthetic" for s in (board, load))
    )
    if not synthetic and board:
        if facts.get("kind") != "measurement":
            issue("provenance", "setup", "missing")
        if any(
            not bound_digest(row["sha256"])
            for s in (board, load)
            if s
            for row in s["sweeps"]
        ):
            issue("hash", "setup", "missing")
    if source["plane"] == "SMA":
        issue("sma", "setup", "note")
    else:
        issue("j1", "setup", "note")
    if board and not all(
        bound_digest(facts.get("support", {}).get(k)) for k in SUPPORT
    ):
        issue("attachments", "setup", "note")
    comparison = None
    printed_excess_db = None
    if len(pairs) == 3:
        comparison = distinguish(
            *[[x["worst_db"] for x in board["sweeps"][i : i + 2]] for i in (0, 2, 4)]
        )
        if pairs[0]["passes_all"] != pairs[2]["passes_all"]:
            issue("recovery_flip", "A2")
        if board["recovery_gamma"]["max_delta_gamma"] > MAX_DELTA_GAMMA + EPS:
            issue("recovery_phase", "A2")
        elif (
            board["recovery_gamma"].get("printed_delta_upper") or 0
        ) > MAX_DELTA_GAMMA + EPS:
            issue("rounding_recovery", "A2")
        if comparison["state"] in ("improved", "worse"):
            direction = 1 if comparison["state"] == "improved" else -1
            printed_excess_db = minimum_excess(
                board["sweeps"], direction, REPEAT_FACTOR
            )
            if printed_excess_db is not None and printed_excess_db <= EPS:
                issue("rounding_change", "board")
        if comparison["recovery_drift_db"] > EPS and comparison[
            "recovery_drift_db"
        ] * REPEAT_FACTOR + EPS >= abs(comparison["improvement_db"]):
            issue("drift", "A2", "note")
    block = any(i["level"] == "retest" for i in issues)
    missing = any(i["level"] == "missing" for i in issues)
    confidence = "retest" if block else "incomplete" if missing else "consistent"
    a_ok = pairs[0]["passes_all"] if board else None
    b_ok = pairs[1]["passes_all"] if len(pairs) > 1 else None
    verdict = (
        "pending"
        if not comparison
        else comparison["state"]
        if confidence == "consistent"
        else "withheld"
    )
    if not board:
        finding = "load"
    elif len(pairs) == 1:
        finding = "direct_pass" if a_ok else "direct_fail"
    elif len(pairs) == 2:
        finding = "trial_pass" if b_ok else "trial_fail"
    else:
        finding = "complete_pass" if b_ok else "complete_fail"
    if block:
        action = "retest"
    elif missing:
        action = "hold_link" if len(pairs) == 1 and a_ok else "complete_record"
    elif not board:
        action = "measure_direct"
    elif len(pairs) == 1:
        action = "keep_link" if a_ok else "try_series"
    elif len(pairs) == 2:
        action = "restore_link"
    elif a_ok:
        action = "keep_link"
    elif verdict == "improved":
        action = "confirm_trial" if b_ok else "review_match"
    elif verdict == "worse":
        action = "reject_trial"
    else:
        action = "inconclusive"
    result = dict(
        schema=VERSION,
        source="synthetic"
        if synthetic
        else "declared_measurement"
        if facts.get("kind") == "measurement"
        else "file_check",
        stage=stage,
        action=action,
        confidence=confidence,
        finding=finding,
        groups=pairs,
        load_groups=loads,
        issues=issues,
        baseline_pass=a_ok,
        trial_pass=b_ok,
        comparison=verdict,
        observed_change=comparison,
        printed_excess_db=printed_excess_db,
        candidate=None,
        assignment={},
        calibration_verified=False,
        model_compared=False,
        policy=dict(
            target_db=TARGET,
            load_limit_db=LOAD_LIMIT,
            max_gap_mhz=MAX_GAP,
            max_delta_gamma=MAX_DELTA_GAMMA,
            repeat_factor=REPEAT_FACTOR,
        ),
    )
    if action == "try_series" and not synthetic:
        # The connector measurement gates a trial. The archived study ranks it.
        try:
            result["candidate"] = bench_parts.candidate(TARGET)
        except (OSError, ValueError):
            issue("catalog", "setup", "missing")
            result.update(action="complete_record", confidence="incomplete")
    return result
