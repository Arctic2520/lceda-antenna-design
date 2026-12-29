"""Local-only circuit model for one verified series-mode 0603 MLCC."""

import hashlib
from io import StringIO

import numpy as np
from pi_extract import HOLDOUT, Z0, STATES
from pi_network import (
    FREQ,
    MAX_CONDITION,
    checked_load,
    db,
    ideal,
    require_shape,
    quality,
)

# Re-review the source and reference plane before changing this identifier.
PART = "GRM1885C1H1R5BA01"
SHA256 = "30187f79ee6ec37124e92d667f55161940d88ee7043ce9bf5c09583aa02b775e"
SOURCE = "https://www.murata.com/en-global/tool/data/sparameterdata/sparameter-mlcc"
PLANE = SOURCE + "/condition"


def as_floating(hz, s, z0):
    """Convert a pure series-through S2P to a two-terminal load at a single gap."""
    require_shape(hz, (len(hz),))
    require_shape(s, (len(hz), 2, 2))
    if (
        len(hz) < 2
        or np.iscomplexobj(hz)
        or np.shape(z0) not in ((), (len(hz), 2))
        or not np.all(np.asarray(z0) == Z0)
        or hz[0] > FREQ[0]
        or hz[-1] < FREQ[-1]
        or np.any(np.diff(hz) <= 0)
        or np.diff(hz).max() > 25e6
    ):
        raise ValueError("Need ordered, dense, bracketing 50 ohm samples")
    if (
        abs(s - s.swapaxes(1, 2)).max() >= 1e-6
        or np.linalg.svd(s, compute_uv=False).max() > 1 + 1e-7
        or abs(s.sum(axis=2) - 1).max() > 1e-6
    ):
        raise ValueError(
            "Expected passive reciprocal series-only data without a ground path"
        )

    # Interpolate complex data, never phase angles. Odd mode has a 2*Z0
    # reference; the board gap is one floating port referenced to Z0.
    def interp(x):
        return np.interp(FREQ, hz, x)

    odd = interp((s[:, 0, 0] + s[:, 1, 1] - s[:, 0, 1] - s[:, 1, 0]) / 2)
    gamma = (1 + 3 * odd) / (3 + odd)
    # Independent series-through ABCD relation, Z = 2 Z0 (1-S21) / S21.
    t = interp(s[:, 1, 0])
    if min(abs(t)) < 1e-6:
        raise ValueError("Transmission too small for impedance conversion")
    z = 2 * Z0 * (1 - t) / t
    if max(abs((z - Z0) / (z + Z0) - gamma)) > 1e-6:
        raise ValueError("Reference-plane transforms disagree")
    return gamma


def component(path):
    return series_load(path, PART, SHA256)


def series_load(path, model, expected_sha256):
    if path.suffix.lower() != ".s2p" or path.stat().st_size > 1000000:
        raise ValueError("Expected a local series S2P file")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError(
            "Expected the reviewed Murata GRM archive member, see references/four-port.md"
        )
    # Check identity first, including in NumPy-only replay environments.
    import skrf as rf

    stream = StringIO(raw.decode("ascii"))
    stream.name = model + ".s2p"
    data = rf.Network()
    data.read_touchstone(stream)
    if data.nports != 2 or not np.array_equal(data.f, 100e6 + np.arange(401) * 21e6):
        raise ValueError("Unexpected part model")
    return as_floating(data.f, data.s, data.z0)


def metadata():
    return dict(
        kind="component_simulation",
        site="S1",
        model=PART,
        ordering_code=PART + "D",
        input_sha256=SHA256,
        source=SOURCE,
        reference=PLANE,
        model_conditions=dict(temp_C=25, bias_V=0),
        data_grid=dict(points=401, start_mhz=100, end_mhz=8500, step_mhz=21),
        reference_ohm_per_port=50,
        mode="series_through",
        package_in_model=True,
        p1="DNP",
        p2="DNP",
        measured=False,
        independent_assembly_validation=False,
    )


def predict(path, s, comparison):
    from pi_replay import check_numeric

    check_numeric(comparison.get("quality"), quality(s))
    required = {
        "reciprocal",
        "passive",
        "order",
        "verdicts",
        "worst_error",
        "sheet",
        "holdout",
    }
    gates = comparison.get("gates", {})
    if (
        comparison.get("method") != "circuit"
        or not required.issubset(gates)
        or comparison.get("holdout", {}).get("passed") is not True
        or comparison.get("holdout", {}).get("assembly") != HOLDOUT
        or not all(v is True for v in gates.values())
        or set(comparison.get("cases", {})) != set(STATES)
        or comparison.get("cell") is None
    ):
        raise ValueError("Need passing four-state and independent holdout comparisons")
    gamma = ideal({}, comparison["cell"])
    gamma[:, 1] = component(path)
    g, check = checked_load(s, gamma)
    score = db(g)
    return dict(
        **metadata(),
        board_worst_db=float(max(score)),
        worst_mhz=float(FREQ[score.argmax()] / 1e6),
        center_db=float(score[len(score) // 2]),
        circuit_check=check,
    )


def predictions(part, *, controls_pass, groups=("sheet-base", "sheet-fine")):
    """Check stored simulation metadata. A replay cannot recover the vendor's S2P."""
    if part is None or part.get("kind") == "blocked":
        return None
    if (
        part.get("kind") != "component_simulation"
        or part.get("measured") is not False
        or controls_pass is not True
        or set(groups)
        not in (
            {"sheet-base", "sheet-fine"},
            {"sheet-base", "sheet-fine", "sheet-confirm"},
        )
        or set(part["predictions"]) != set(groups)
    ):
        raise ValueError("Incompatible part prediction")
    scores = {}
    for k, model in part["predictions"].items():
        identity = metadata()
        if any(
            model.get(key) != value or type(model[key]) is not type(value)
            for key, value in identity.items()
        ):
            raise ValueError("Different ordering code, reference or assembly")
        q = model["circuit_check"]
        values = (
            model["center_db"],
            model["board_worst_db"],
            model["worst_mhz"],
            q["max_condition"],
            q["max_delta_gamma"],
        )
        if (
            not all(type(v) in (int, float) and np.isfinite(v) for v in values)
            or not -240 <= model["center_db"] <= model["board_worst_db"] <= 0
            or model["worst_mhz"] not in FREQ / 1e6
            or not 1 <= q["max_condition"] <= MAX_CONDITION
            or not 0 <= q["max_delta_gamma"] <= 1e-8
        ):
            raise ValueError("Invalid component result")
        scores[k] = model["board_worst_db"]
    if not np.isclose(
        scores["sheet-fine"] - scores["sheet-base"],
        part["mesh_delta_db"],
        rtol=0,
        atol=1e-8,
    ):
        raise ValueError("Part sensitivity changed")
    return scores
