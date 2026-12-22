"""Optional nominal comparison with bounded continuous L / pi component values."""

import itertools


def search(rows, z0):
    import numpy as np
    from scipy.optimize import differential_evolution

    w = 2 * np.pi * np.array([f * 1e6 for f, z in rows])
    load = np.array([z for f, z in rows])
    best = dict(
        score_db=float(20 * np.log10(max(1e-12, max(abs((load - z0) / (load + z0)))))),
        network=[],
    )
    for form in ("SP", "PS", "PSP"):
        for kinds in itertools.product("LC", repeat=len(form)):

            def objective(logs):
                z = load
                for branch, k, v in reversed(list(zip(form, kinds, 10**logs))):
                    x = 1j * w * v * 1e-9 if k == "L" else 1 / (1j * w * v * 1e-12)
                    z = z + x if branch == "S" else z * x / (z + x)
                return float(20 * np.log10(max(1e-12, max(abs((z - z0) / (z + z0))))))

            fit = differential_evolution(
                objective,
                [(-1, 2)] * len(form),
                seed=16,
                maxiter=100,
                tol=1e-5,
                popsize=10,
            )
            if fit.fun < best["score_db"]:
                best = dict(
                    score_db=float(fit.fun),
                    network=[
                        ("series" if b == "S" else "shunt", k, float(v))
                        for b, k, v in zip(form, kinds, 10**fit.x)
                    ],
                )
    return best
