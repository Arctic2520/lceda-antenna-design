"""Recompute an exported RevB report from independent inputs. Never run its HTML."""

import argparse
import json
import math
from pathlib import Path

from bench_archive import unpack
from bench_input import _ordinary, _unique
from bench_report import recompute, language
from bench_session import SCENARIOS

MAX_REPORT = 64 * 1024**2
OPEN = '<script id="report-data" type="application/json">'
CLOSE = "</script>"
SECTIONS = ("board", "load", "decision", "facts", "support", "reference")


def _invalid(_):
    raise ValueError("Invalid report number")


def load_report(path):
    """Select only the data envelope, without evaluating scripts or loading URLs."""
    if path.suffix.lower() not in (".html", ".json"):
        raise ValueError("Choose a generated report HTML or report.json")
    raw = _ordinary(path, MAX_REPORT).read_bytes()
    if len(raw) > MAX_REPORT:
        raise ValueError("Report exceeds 64 MiB")
    text = raw.decode("utf-8-sig")
    html = path.suffix.lower() == ".html"
    if html:
        if text.count(OPEN) != 1:
            raise ValueError("Expected one report data block")
        text, closing, _ = text.partition(OPEN)[2].partition(CLOSE)
        if not closing:
            raise ValueError("Missing end of report data")
    saved = json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid)
    if html:
        if not isinstance(saved, dict) or set(saved) != {"payload", "words"}:
            raise ValueError("Invalid HTML report envelope")
        saved = saved["payload"]
    if (
        not isinstance(saved, dict)
        or saved.get("schema") != "revb-report/1"
        or type(saved.get("redacted")) is not bool
    ):
        raise ValueError("Unrecognized report format")
    return saved


def equivalent(a, b, field=""):
    """Allow the final digit of seven-decimal plot data to round either way."""
    if type(a) in (int, float) and type(b) in (int, float):
        if field == "db":
            eps = 1.01e-7
        elif field in {"max_delta_gamma", "printed_delta_upper"}:
            eps = 1e-11
        elif field.endswith(("_db", "_mhz")) or field in {"A", "B", "A2"}:
            eps = 1e-9
        else:
            eps = 0
        return math.isfinite(a) and math.isfinite(b) and abs(a - b) <= eps
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(
            equivalent(x, y, field) for x, y in zip(a, b, strict=True)
        )
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(equivalent(a[k], b[k], k) for k in a)
    return a == b


def compare(saved, current):
    """Report differences only by fixed group name, never by untrusted field or value."""
    changed = [
        k
        for k in SECTIONS
        if (k in saved) != (k in current)
        or not equivalent(saved.get(k), current.get(k), k)
    ]

    def rest(p):
        return {k: v for k, v in p.items() if k not in SECTIONS}

    if not equivalent(rest(saved), rest(current)):
        changed.append("setup")
    scope = "share" if saved["redacted"] else "local"
    if current["decision"]["source"] == "synthetic":
        scope = "synthetic"
    return dict(matches=not changed, scope=scope, changed=changed)


def verify(path, *, folder=None, ledger=None, **options):
    saved = load_report(path)
    if ledger and folder is not None and folder.is_file():
        raise ValueError("Use either a raw archive or a verified ledger")
    # The old file selects only which public or private fields to compare. It
    # never supplies a measurement source, a reference plane or an approval.
    with unpack(folder) as raw:
        _, current = recompute(
            folder=raw, ledger=ledger, local=not saved["redacted"], **options
        )
    return compare(saved, current)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path", type=Path, help="Previously exported HTML or report.json"
    )
    parser.add_argument(
        "--folder", type=Path, help="Original sweeps and evidence or the original ZIP"
    )
    parser.add_argument("--plane", choices=("SMA", "J1"))
    parser.add_argument("--project", type=Path)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument(
        "--compare-j1",
        action="store_true",
        help="Repeat a J1 comparison after checking calibration evidence",
    )
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--scenario", choices=tuple(SCENARIOS))
    args = parser.parse_args()
    try:
        result = verify(**vars(args))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        ArithmeticError,
        ImportError,
    ) as exc:
        parser.error(str(exc))
    words = language()["verify"]
    if result["matches"]:
        print(words[result["scope"]])
    else:
        print(words["changed"] + "、".join(words[k] for k in result["changed"]))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
