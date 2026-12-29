"""Small, standard-library projection of the reviewed RevB series-capacitor archive."""

from hashlib import sha256
import json
from pathlib import Path

PARTS = Path(__file__).resolve().parents[1] / "examples/v2.0/parts"
CATALOG_ID = "8ec270265610fd85c62bf159c66bf66b4ba5f7919f367d031b8793c7ae14b5d8"
REFERENCE_ID = "92581fa18373fbfbf20e3cd418175547485729a6965d8209aa87a9c5795920bf"
ARCHIVE_ID = "27932e735aa35afd6973ac6f3d9eea0f7648c539f80fda4257a49e1463206298"
DELTA_PF = 0.1
SPREAD_DB = 1.0


def _checked(name, expected):
    b = (PARTS / name).read_bytes()
    if sha256(b).hexdigest() != expected:
        raise ValueError("Changed RevB component archive")
    return json.loads(b)


def table():
    """Read only pinned catalog results. Device models and NumPy are unnecessary here."""
    parts = _checked("catalog.json", CATALOG_ID)
    _checked("nominal.json", REFERENCE_ID)
    sensitivity = _checked("sensitivity.json", ARCHIVE_ID)
    if (
        sensitivity["nominal_sha256"] != REFERENCE_ID
        or sensitivity["catalog_sha256"] != CATALOG_ID
        or sensitivity["method"] != "fixed_series_residual"
        or sensitivity["plane"] != "J1"
        or sensitivity["assembly"] != {"S1": "series", "P1": "DNP", "P2": "DNP"}
        or sensitivity["measured"] is not False
        or sensitivity["delta_pf"] != DELTA_PF
        or sensitivity["frequencies_mhz"] != [2402, 2480]
        or sensitivity["models"].keys() != parts.keys()
    ):
        raise ValueError("Mismatched RevB sensitivity study")
    result = []
    for part, rec in parts.items():
        s = sensitivity["models"][part]
        worst = max(s["grids"].values(), key=lambda g: g["worst_db"])
        result.append(
            {
                "part": part + "D",
                "nominal_pf": rec["nominal_pf"],
                "worst_db": worst["worst_db"],
                "worst_pf": worst["worst_pf"],
                "worst_mhz": worst["worst_mhz"],
                "spread_bound_db": s["spread_bound_db"],
            }
        )
    return result


def candidate(target):
    parts = table()
    eligible = [
        r
        for r in parts
        if r["worst_db"] <= target and r["spread_bound_db"] <= SPREAD_DB
    ]
    if not eligible:
        raise ValueError("No series trial passed the archived screening criteria")
    best = min(eligible, key=lambda r: (r["worst_db"], r["part"]))
    return dict(
        **best,
        source="revb_fixed_series_residual",
        trial_only=True,
        site="S1",
        absolute_pf=DELTA_PF,
        checked=len(parts),
        eligible=len(eligible),
        mesh_limit_db=SPREAD_DB,
        measured=False,
        tolerance_verified=False,
        study_sha256=ARCHIVE_ID,
    )


def lookup(order):
    key = order.strip().upper()
    if not key.startswith("GRM1885C1H"):
        return None
    return next((r for r in table() if r["part"] == key), None)
