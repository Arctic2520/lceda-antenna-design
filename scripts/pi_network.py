"""50-ohm floating lumped ports. Keep the raw waves and the controls independent."""

import numpy as np
from pi_extract import PORTS, STATES, Z0

FREQ = np.linspace(2402e6, 2480e6, 81)
LIMIT_DB = -10.0
MAX_ERROR_DB = 1.0
RECIPROCITY_LIMIT = 0.001
PASSIVITY_LIMIT = 1.005
MAX_CONDITION = 1e8


def require_shape(a, shape):
    if np.shape(a) != shape or not np.isfinite(a).all():
        raise ValueError(f"Expected finite samples with shape {shape}")


def solve(a, b):
    cond = np.linalg.cond(a)
    if not np.isfinite(cond).all() or cond.max() >= MAX_CONDITION:
        raise ValueError("Ill-conditioned excitation or load system")
    return np.linalg.solve(a, b), float(cond.max())


def fullwave_reflection(voltage, current):
    """One driven J1 port in an independent loaded solve."""
    for a in (voltage, current):
        require_shape(a, (len(FREQ), 1))
    incident = voltage + Z0 * current
    if np.any(incident == 0):
        raise ValueError("Missing incident wave at J1")
    g = ((voltage - Z0 * current) / incident)[:, 0]
    require_shape(g, FREQ.shape)
    if np.max(abs(g)) > PASSIVITY_LIMIT:
        raise ValueError("Loaded fixture is not passive")
    return g


def scattering(voltage, current):
    """Each column is an independent drive. Allow residual incident waves on every port."""
    for a in voltage, current:
        require_shape(a, (len(FREQ), 4, 4))
    inc = (voltage + Z0 * current) / (2 * np.sqrt(Z0))
    ref = (voltage - Z0 * current) / (2 * np.sqrt(Z0))
    # B = S A. Right division, not a conjugated transpose or a columnwise ratio.
    s, condition = solve(inc.swapaxes(1, 2), ref.swapaxes(1, 2))
    s = s.swapaxes(1, 2)
    require_shape(s, (len(FREQ), 4, 4))
    return s, condition


def quality(s):
    require_shape(s, (len(FREQ), 4, 4))
    delta = abs(s - s.swapaxes(1, 2))
    sigma = np.linalg.svd(s, compute_uv=False)[:, 0]
    k, i, j = np.unravel_index(delta.argmax(), delta.shape)
    return dict(
        max_reciprocity_error=float(delta[k, i, j]),
        worst_pair=[PORTS[i], PORTS[j]],
        reciprocity_mhz=float(FREQ[k] / 1e6),
        max_singular_value=float(sigma.max()),
        passivity_mhz=float(FREQ[sigma.argmax()] / 1e6),
        reciprocity_ok=bool(delta.max() < RECIPROCITY_LIMIT),
        passivity_ok=bool(sigma.max() <= PASSIVITY_LIMIT),
    )


def ideal(state, cell=None):
    """Open by default, PEC for a link, ideal shunt admittance at each gap."""
    if not set(state) <= set(PORTS[1:]):
        raise ValueError("Unknown matching site")
    gamma = np.ones((len(FREQ), 3), complex)
    for i, site in enumerate(PORTS[1:]):
        if site not in state:
            # A missing element restores the dielectric displaced by the lumped
            # port. The enclosing H contour also counts displacement current.
            if cell is not None:
                y = (
                    cell[site]["cell_uS"] * 1e-6
                    + 2j * np.pi * FREQ * cell[site]["cell_fF"] * 1e-15
                )
                gamma[:, i] = (1 - Z0 * y) / (1 + Z0 * y)
            continue
        value = state[site]
        if value == "link" and site == "S1":
            gamma[:, i] = -1
        elif type(value) in (int, float) and 0.1 <= value <= 100:
            yz = 2j * np.pi * FREQ * value * 1e-12 * Z0
            gamma[:, i] = (1 - yz) / (1 + yz)
        else:
            raise ValueError("Expected an ideal capacitor in pF or an S1 link")
    return gamma


def terminate(s, gamma):
    """Close P1, S1 and P2 with diagonal reflection coefficients."""
    require_shape(s, (len(FREQ), 4, 4))
    require_shape(gamma, (len(FREQ), 3))
    if np.max(abs(gamma)) > 1 + 1e-9:
        raise ValueError("Expected passive loads")
    closed, cond = solve(np.eye(3) - s[:, 1:, 1:] * gamma[:, None, :], s[:, 1:, 0:1])
    g = s[:, 0, 0] + np.sum(s[:, 0, 1:] * gamma * closed[:, :, 0], axis=1)
    require_shape(g, FREQ.shape)
    return g, cond


def circuit(s, gamma):
    """Build a separate scikit-rf Circuit graph with three one-port terminations."""
    import skrf as rf
    from skrf.circuit import Circuit

    f = rf.Frequency.from_f(FREQ, unit="hz")
    board = rf.Network(frequency=f, s=s, z0=Z0, name="board")
    pairs = [[(Circuit.Port(f, "J1", z0=Z0), 0), (board, 0)]]
    for i, site in enumerate(PORTS[1:]):
        part = rf.Network(frequency=f, s=gamma[:, i, None, None], z0=Z0, name=site)
        pairs.append([(board, i + 1), (part, 0)])
    data = Circuit(pairs, auto_reduce=False).network
    if not np.array_equal(data.f, FREQ) or not np.all(data.z0 == Z0):
        raise ValueError("Circuit frequency grid or reference mismatch")
    return data.s[:, 0, 0]


def checked_load(s, gamma):
    g, condition = terminate(s, gamma)
    alt = circuit(s, gamma)
    require_shape(alt, FREQ.shape)
    difference = float(max(abs(alt - g)))
    if difference > 1e-8:
        raise ValueError("Circuit and matrix reduction disagree")
    return alt, dict(max_delta_gamma=difference, max_condition=condition)


def db(gamma):
    require_shape(gamma, FREQ.shape)
    return 20 * np.log10(np.maximum(abs(gamma), 1e-12))


def compare(s, fast, controls):
    q = quality(s)
    if set(fast) != set(STATES) or set(controls) != set(STATES):
        raise ValueError("Provide all four separate controls")
    cases = {}
    for key in STATES:
        x, y = db(fast[key]), db(controls[key])
        a, b = float(max(x)), float(max(y))
        cases[key] = dict(
            circuit_db=a,
            fullwave_db=b,
            error_db=abs(a - b),
            circuit_worst_mhz=float(FREQ[x.argmax()] / 1e6),
            fullwave_worst_mhz=float(FREQ[y.argmax()] / 1e6),
            max_pointwise_db=float(max(abs(x - y))),
            max_delta_gamma=float(max(abs(fast[key] - controls[key]))),
            circuit_pass=a <= LIMIT_DB,
            fullwave_pass=b <= LIMIT_DB,
            verdict_agrees=(a <= LIMIT_DB) == (b <= LIMIT_DB),
        )

    def order(name):
        return sorted(cases, key=lambda k: cases[k][name])

    a, b = order("circuit_db"), order("fullwave_db")
    # A tie is not a distinct rank; do not use dictionary order to resolve it.
    ordered = a == b and all(
        len({v[n] for v in cases.values()}) == len(STATES)
        for n in ("circuit_db", "fullwave_db")
    )
    gates = dict(
        reciprocal=q["reciprocity_ok"],
        passive=q["passivity_ok"],
        order=ordered,
        verdicts=all(c["verdict_agrees"] for c in cases.values()),
        worst_error=all(c["error_db"] <= MAX_ERROR_DB for c in cases.values()),
    )
    return dict(
        quality=q,
        cases=cases,
        circuit_order=a,
        fullwave_order=b,
        gates=gates,
        method="circuit" if all(gates.values()) else "per_assembly_fullwave",
    )
