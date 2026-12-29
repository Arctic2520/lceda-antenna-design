"""Local charge reconciliation. No guessed tariffs, currency conversion, or API use."""

from decimal import Decimal
import hashlib
import json
import re


def load_bills(path, version):
    if path is None:
        return {}
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        set(obj) != {"snapshot", "charges"}
        or obj["snapshot"] != version
        or not isinstance(obj["charges"], list)
    ):
        raise ValueError("Wrong bill snapshot or invalid charge list")
    rows = {}
    receipts = set()
    for row in obj["charges"]:
        if (
            not isinstance(row, dict)
            or set(row) != {"folder", "record_sha256", "receipt", "currency", "amount"}
            or not all(
                isinstance(v, str) and v.strip() == v and v for v in row.values()
            )
        ):
            raise ValueError("Expected one charge per run, using strings")
        if (
            row["folder"] in rows
            or row["receipt"] in receipts
            or not re.fullmatch("[0-9a-f]{64}", row["record_sha256"])
            or not re.fullmatch("[A-Z]{3}", row["currency"])
            or not re.fullmatch(
                r"(0|[1-9]\d{0,9})(\.\d{1,12})?", row["amount"], re.ASCII
            )
        ):
            raise ValueError(
                "Duplicate or invalid charge. Supply a nonnegative decimal amount and currency code"
            )
        rows[row["folder"]] = row
        receipts.add(row["receipt"])
    return rows


def reconciliation(attempts, rows):
    """Bind each user-entered charge to its exact completed or failed record."""
    totals = {}
    linked = 0
    for name, path in attempts.items():
        item = rows.pop(name, None)
        if item is None:
            continue
        stamp = hashlib.sha256(path.read_bytes()).hexdigest()
        if item["record_sha256"] != stamp:
            raise ValueError("Charge belongs to a different attempt")
        currency = item["currency"]
        totals[currency] = totals.get(currency, Decimal(0)) + Decimal(item["amount"])
        linked += 1
    covered = {k: format(v, "f") for k, v in sorted(totals.items())}
    return dict(
        attempts_with_requests=len(attempts),
        linked_charges=linked,
        charges_pending=len(attempts) - linked,
        known_charges=covered or None,
        totals=covered if attempts and linked == len(attempts) else None,
    )
