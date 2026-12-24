"""Offline numeric replay of the 23 mm examples. Does not run a field solver."""

import argparse
import csv
import math
import re
from pathlib import Path

import numpy as np

from antenna import read
from pi_extract import HOLDOUT, JOBS, PORTS, STATES, Z0, digest, valid_resolution
from pi_network import (
    FREQ,
    LIMIT_DB,
    MAX_ERROR_DB,
    MAX_CONDITION,
    PASSIVITY_LIMIT,
    compare,
    db,
    ideal,
    require_shape,
    terminate,
)


def s4p(path):
    """Read the exact RI four-port dialect produced by pi_review_em."""
    lines = path.read_text(encoding="ascii").splitlines()
    if lines[:2] != [
        "! 23 mm pi fixture. Floating P1, S1 and P2. Ports: J1 P1 S1 P2",
        "# Hz S RI R 50",
    ]:
        raise ValueError("Unexpected matrix order, units or port reference")
    rows = [line.split() for line in lines[2:]]
    if len(rows) != 4 * len(FREQ) or any(
        len(row) != (9 if j % 4 == 0 else 8) for j, row in enumerate(rows)
    ):
        raise ValueError("Expected four rows per frequency")
    if [float(v[0]) for v in rows[::4]] != list(FREQ):
        raise ValueError("S4P band or frequency mismatch")
    ri = np.array([v[-8:] for v in rows], float).reshape(len(FREQ), 4, 4, 2)
    s = ri[:, :, :, 0] + 1j * ri[:, :, :, 1]
    require_shape(s, (len(FREQ), 4, 4))
    return s


def check_numeric(actual, expected):
    if isinstance(expected, dict):
        if not isinstance(actual, dict) or set(actual) != set(expected):
            raise ValueError("Unexpected summary fields")
        for key, value in expected.items():
            check_numeric(actual[key], value)
    elif isinstance(expected, float):
        if type(actual) not in (float, int) or not np.isclose(
            actual, expected, atol=1e-8, rtol=1e-9
        ):
            raise ValueError("Numerical result differs from the summary")
    elif type(actual) is not type(expected) or actual != expected:
        raise ValueError("Classification or state differs from the summary")


def load_traces(root, states):
    with (root / "comparison.csv").open(encoding="ascii", newline="") as fh:
        rows = list(csv.reader(fh))
    if not rows or rows[0] != [
        "case",
        "MHz",
        "circuit_dB",
        "fullwave_dB",
        "circuit_re",
        "circuit_im",
        "fullwave_re",
        "fullwave_im",
    ]:
        raise ValueError("Unexpected comparison columns")
    n = len(FREQ)
    if len(rows) != 1 + n * len(states):
        raise ValueError("Missing or extra control")
    results = {}
    for j, name in enumerate(states):
        block = rows[1 + j * n : 1 + (j + 1) * n]
        if any(len(r) != 8 or r[0] != name for r in block):
            raise ValueError("Control order mismatch")
        data = np.array([r[1:] for r in block], float)
        require_shape(data, (n, 7))
        if not np.array_equal(data[:, 0], FREQ / 1e6):
            raise ValueError("Control frequency mismatch")
        fast = data[:, 3] + 1j * data[:, 4]
        control = data[:, 5] + 1j * data[:, 6]
        if max(abs(control)) > PASSIVITY_LIMIT:
            raise ValueError("Loaded fixture is not passive")
        if not np.allclose(
            np.column_stack([db(fast), db(control)]), data[:, 1:3], rtol=0, atol=1e-8
        ):
            raise ValueError("Complex S11 and decibels disagree")
        results[name] = (fast, control)
    return results


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def probe_checks(item, face=True, driven_network=False):
    """Check reported thresholds only. Rebuilding them requires the raw waveforms."""
    end, steps, error = item["end_db"], item["steps"], item["relative_fourier_error"]
    if (
        not finite(end)
        or end > (-80 if face else -60)
        or type(steps) is not int
        or not 0 < steps <= 100000
        or not finite(error)
        or not 0 <= error < 1e-7
    ):
        raise ValueError("Review decay or probe transform")
    if face and driven_network:
        err = item.get("max_termination_error_S")
        if not finite(err) or not 0 <= err < 1e-6:
            raise ValueError("Review passive termination current")


def circuit_checks(item):
    delta, condition = item["max_delta_gamma"], item["max_condition"]
    if (
        not finite(delta)
        or not 0 <= delta <= 1e-8
        or not finite(condition)
        or not 1 <= condition <= MAX_CONDITION
    ):
        raise ValueError("Invalid circuit closure checks")


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


def solver_metadata(record):
    if (
        set(record["checks"]) != set(JOBS)
        or set(record["circuit_check"]) != set(STATES)
        or record["sampling"] not in ("face", "center")
        or type(record["local_refine"]) is not bool
        or not valid_resolution(
            record["mesh"],
            record["width_mm"],
            record["sampling"],
            record["local_refine"],
            record.get("mesh_control"),
        )
        or type(record["mesh"]) is not int
        or not 16 <= record["mesh"] <= 48
        or not finite(record["width_mm"])
        or record["width_mm"] not in (0, 0.6, 0.7, 0.8)
        or len(record["grid"]) != 3
        or any(type(n) is not int or n < 2 for n in record["grid"])
        or not finite(record["max_condition"])
        or not 1 <= record["max_condition"] <= MAX_CONDITION
        or any(not valid_digest(record[k]) for k in ("batch_sha256", "mesh_sha256"))
    ):
        raise ValueError("Inconsistent solver metadata")
    for k, v in record["checks"].items():
        probe_checks(v, record["sampling"] == "face", k in PORTS)
    for v in record["circuit_check"].values():
        circuit_checks(v)
    if "holdout" in record:
        extra = record["holdout"]
        if (
            not valid_digest(extra["batch_sha256"])
            or extra["batch_sha256"] == record["batch_sha256"]
        ):
            raise ValueError("Invalid holdout identity")
        probe_checks(extra["checks"])
        circuit_checks(extra["circuit_check"])


def replay(root):
    """Independently load the exported S4P and re-terminate each port with NumPy."""
    record = read(root / "review.json")
    for key, file in [
        ("s4p", "fixture.s4p"),
        ("comparison", "comparison.csv"),
        ("quality", "quality.csv"),
    ]:
        if digest(root / file) != record[key + "_sha256"]:
            raise ValueError("Changed numerical evidence: " + file)
    if (
        record["kind"] != "simulation"
        or record["measured"] is not False
        or record["reference_ohm"] != Z0
        or record["points"] != len(FREQ)
        or record["assembly_states"] != STATES
        or record["band_mhz"] != [2402, 2480]
        or record["ports"] != list(PORTS)
    ):
        raise ValueError("Unexpected source, frequency band, or port convention")
    solver_metadata(record)
    s = s4p(root / "fixture.s4p")
    states = dict(STATES)
    if "holdout" in record:
        if record["holdout"]["assembly"] != HOLDOUT:
            raise ValueError("Incorrect holdout assembly")
        states["holdout"] = HOLDOUT
    traces = load_traces(root, states)
    common = record["cell"]
    if record["sampling"] not in ("face", "center") or (
        record["sampling"] == "face"
    ) != (common is not None):
        raise ValueError("Sampling and dielectric data disagree")
    if common is not None:
        if not isinstance(common, dict) or set(common) != set(PORTS):
            raise ValueError("Missing dielectric section")
        for k, section in common.items():
            if (
                set(section) != {"cell_fF", "cell_uS"}
                or not all(finite(v) for v in section.values())
                or section["cell_fF"] <= 0
                or (section["cell_uS"] != 0 if k == "J1" else section["cell_uS"] <= 0)
            ):
                raise ValueError("Invalid dielectric section")
    fast, controls = {}, {}
    for k, state in states.items():
        g, _ = terminate(s, ideal(state, common))
        if not np.allclose(g, traces[k][0], atol=1e-8, rtol=0):
            raise ValueError("Port closure failed for " + k)
        fast[k] = g
        controls[k] = traces[k][1]
    held = None
    if "holdout" in states:
        a, b = db(fast.pop("holdout")), db(controls.pop("holdout"))
        error = float(abs(a.max() - b.max()))
        agrees = bool((a.max() <= LIMIT_DB) == (b.max() <= LIMIT_DB))
        held = dict(
            circuit_db=float(a.max()),
            fullwave_db=float(b.max()),
            error_db=error,
            max_pointwise_db=float(max(abs(a - b))),
            verdict_agrees=agrees,
            passed=agrees and error <= MAX_ERROR_DB,
        )
        check_numeric({k: record["holdout"][k] for k in held}, held)
    if common is not None:
        ideal_open = {k: terminate(s, ideal(v))[0] for k, v in STATES.items()}
        check_numeric(record["ideal_open_control"], compare(s, ideal_open, controls))
    results = compare(s, fast, controls)
    results["gates"]["sheet"] = (
        record["sampling"] == "face" and 0.6 <= record["width_mm"] <= 0.8
    )
    if held:
        results["gates"]["holdout"] = held["passed"]
    if not all(results["gates"].values()):
        results["method"] = "per_assembly_fullwave"
    check_numeric({k: record[k] for k in results}, results)
    with (root / "quality.csv").open(encoding="ascii", newline="") as fh:
        lines = list(csv.reader(fh))
    if not lines or lines[0] != ["MHz", "max_reciprocity_error", "max_singular_value"]:
        raise ValueError("Unexpected frequency check columns")
    table = np.array(lines[1:], float)
    require_shape(table, (len(FREQ), 3))
    checks = np.column_stack(
        (
            FREQ / 1e6,
            abs(s - s.swapaxes(1, 2)).max((1, 2)),
            np.linalg.svd(s, compute_uv=False)[:, 0],
        )
    )
    if not np.allclose(table, checks, rtol=0, atol=1e-10):
        raise ValueError("Per-frequency quality evidence differs")
    # This is strictly a replay of the ideal states. The vendor file and its
    # prediction cannot be validated by these public traces alone.
    return {"numeric_replay": True, **results, "holdout": held}


def replay_circuits(root):
    """Cross-check exported Touchstone files and ideal closures without running FDTD."""
    import skrf as rf
    from pi_network import checked_load

    record = read(root / "review.json")
    source = root / "fixture.s4p"
    data = rf.Network()
    data.read_touchstone(str(source))
    if (
        not np.array_equal(data.f, FREQ)
        or not np.all(data.z0 == Z0)
        or not np.array_equal(data.s, s4p(source))
    ):
        raise ValueError("Exported port convention or frequency mismatch")
    states = dict(STATES)
    if "holdout" in record:
        states["holdout"] = HOLDOUT
    traces = load_traces(root, states)
    deltas = {}
    for key, parts in states.items():
        g, checks = checked_load(data.s, ideal(parts, record["cell"]))
        error = float(max(abs(g - traces[key][0])))
        if error > 1e-8:
            raise ValueError("Circuit differs from archived closure for " + key)
        deltas[key] = max(error, checks["max_delta_gamma"])
    return dict(
        scikit_rf=rf.__version__,
        cases=len(deltas),
        max_delta_gamma=max(deltas.values()),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("examples", type=Path, nargs="+")
    for root in parser.parse_args().examples:
        result = replay(root)
        print(
            root.name,
            result["method"],
            max(v["error_db"] for v in result["cases"].values()),
        )
