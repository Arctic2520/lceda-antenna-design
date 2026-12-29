"""One local, printable RevB report from raw sweeps, a P1 ledger, or a marked demo."""

import argparse
import csv
from html import escape
import json
import math
from pathlib import Path
import re
import tempfile

from bench_decision import SLOTS
from bench_session import SCENARIOS
from bench_archive import NAME as BUNDLE, archive, unpack
from bench_input import EVIDENCE, LOADS, capture, example, record
from outcome import outcome, notice

VIEWER = Path(__file__).resolve().parents[1] / "assets/sweep.html"


def section(tag, key):
    """Share the report layout and visible terminology with the standalone viewer."""
    page = VIEWER.read_text(encoding="utf8")
    pattern = rf'<{tag} id="{key}"[^>]*>(.*?)</{tag}>'
    parts = re.findall(pattern, page, re.S)
    if len(parts) != 1:
        raise ValueError(f"Missing or duplicate {key} template")
    return parts[0]


def language():
    return json.loads(section("script", "bench-labels"))


def _chart(raw, slots, local):
    s = raw.summary
    rows = []
    for k, row, z in zip(slots[: len(raw.gamma)], s["sweeps"], raw.gamma, strict=True):
        r = dict(
            slot=k,
            state=row["state"],
            worst_db=row["worst_db"],
            worst_mhz=row["worst_mhz"],
            printed_bounds_db=row["printed_bounds_db"],
            passes=row["passes"],
            db=[round(20 * math.log10(max(abs(x), 1e-12)), 7) for x in z],
        )
        if local:
            r["sha256"] = row["sha256"]
        rows.append(r)
    return {
        k: s[k]
        for k in (
            "points",
            "range_mhz",
            "in_band",
            "max_gap_mhz",
            "interpolated_edges_mhz",
            "recovery_gamma",
            "limit_db",
            "plane",
            "load_role",
        )
    } | dict(axis=raw.band, series=rows)


def report(data, *, local=False):
    """Public exports include band magnitudes but exclude identifiers and raw phase."""
    demo = data.decision["source"] == "synthetic"
    local = bool(local and not demo)
    facts = data.facts
    payload = dict(
        schema="revb-report/1",
        redacted=not local,
        plane=data.board.summary["plane"],
        reference_ohm=50,
        band_mhz=[2402, 2480],
        project_verified=data.project_verified,
        ledger_verified=data.ledger_verified,
        decision=data.decision,
        board=_chart(data.board, SLOTS, local),
        load=_chart(data.load, LOADS, local) if data.load else None,
        support={k: True for k in facts.get("support", {})},
    )
    if local:
        payload["facts"] = facts
    return payload


def _safe(value):
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return re.sub(r"[<>&\u2028\u2029]", lambda m: f"\\u{ord(m[0]):04x}", text)


def html(data):
    words = language()
    d = data["decision"]
    headline = escape(
        words["source"][d["source"]] + " · " + words["action"][d["action"]]
    )
    fragment = section("template", "report-page")
    if fragment.count("__PAYLOAD__") != 1:
        raise ValueError("Bad report template")
    fragment = fragment.replace("__SUMMARY__", headline).replace(
        "__PAYLOAD__", _safe(dict(payload=data, words=words))
    )
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        f"<title>RevB · {headline}</title></head><body>" + fragment + "</body></html>"
    )


def write_json(path, value):
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf8",
        newline="\n",
    )


def write_csv(path, source, origin):
    with path.open("x", newline="", encoding="utf-8-sig") as stream:
        table = csv.writer(stream, lineterminator="\n")
        prefix = {
            "synthetic": "synthetic_",
            "file_check": "unchecked_",
            "declared_measurement": "",
        }[origin]
        labels = [
            prefix + "frequency_MHz",
            *[r["slot"] + "_dB" for r in source["series"]],
        ]
        columns = [source["axis"], *[r["db"] for r in source["series"]]]
        edges = source["interpolated_edges_mhz"]
        if edges:
            labels.append("interpolated_edge")
            columns.append([int(f in edges) for f in source["axis"]])
        table.writerow(labels)
        table.writerows(zip(*columns, strict=True))


def separate(output, *sources):
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    if any(output.resolve().is_relative_to(p.resolve()) for p in sources if p):
        raise ValueError(
            "Keep the report directory outside raw sweeps, ledger and project"
        )


def build(
    output,
    *,
    folder=None,
    project=None,
    ledger=None,
    plane=None,
    demo=False,
    local=False,
    archive_raw=False,
    compare_j1=False,
    scenario=None,
):
    separate(output, folder, ledger, project.parent if project else None)
    if scenario is not None and not demo:
        raise ValueError("Use --scenario only with --demo")
    if demo and compare_j1:
        raise ValueError("Do not compare the synthetic demonstration to a board model")
    if archive_raw and (demo or not local):
        raise ValueError("Use --local with --archive-raw to include private originals")
    if folder is not None and folder.is_file() and ledger:
        raise ValueError("Use either a raw archive or a verified ledger")
    with unpack(folder) as inputs:
        return _build(
            output,
            folder=inputs,
            project=project,
            ledger=ledger,
            plane=plane,
            demo=demo,
            local=local,
            archive_raw=archive_raw,
            compare_j1=compare_j1,
            scenario=scenario,
        )


def recompute(
    *,
    folder=None,
    project=None,
    ledger=None,
    plane=None,
    demo=False,
    local=False,
    compare_j1=False,
    scenario=None,
):
    """Read new inputs only. A saved report cannot supply measurements or settings."""
    if demo and any((folder, ledger, project, plane, local, compare_j1)):
        raise ValueError("Use the synthetic example by itself")
    if scenario is not None and not demo:
        raise ValueError("Use --scenario only with --demo")
    data = (
        example(scenario or "complete")
        if demo
        else capture(folder, plane=plane, project=project, ledger=ledger)
    )
    payload = report(data, local=local)
    if compare_j1:
        from bench_reference import compare

        review = compare(data, folder, project, ledger)
        payload["reference"] = review
        payload["decision"] = data.decision | {
            "model_compared": review["status"] == "compared"
        }
    return data, payload


def _build(output, *, archive_raw=False, **options):
    project, folder, ledger = (options.get(k) for k in ("project", "folder", "ledger"))
    separate(output, folder, ledger, project.parent if project else None)
    data, payload = recompute(**options)
    body = html(payload)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)
        (stage / "index.html").write_text(body, encoding="utf8", newline="\n")
        write_json(stage / "report.json", payload)
        if not payload["redacted"]:
            write_json(stage / EVIDENCE, record(data))
        if archive_raw:
            archive(stage / BUNDLE, data, folder, ledger)
        origin = payload["decision"]["source"]
        write_csv(stage / "board-db.csv", payload["board"], origin)
        if payload["load"]:
            write_csv(stage / "load-db.csv", payload["load"], origin)
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        stage.rename(output)
    return payload


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path)
    ap.add_argument(
        "--folder",
        type=Path,
        help="Raw A/B/R folder with optional L files and revb-evidence.json, or RevB-local-raw.zip",
    )
    ap.add_argument(
        "--plane", choices=("SMA", "J1"), help="Required when no metadata is available"
    )
    ap.add_argument("--project", type=Path, help="Read-only RevB engineering snapshot")
    ap.add_argument(
        "--compare-j1",
        action="store_true",
        help="After checking J1 calibration evidence yourself, compare an eligible RevB run with the archived terminal models",
    )
    ap.add_argument(
        "--ledger", type=Path, help="Verified P1 ledger (also supply --project)"
    )
    ap.add_argument(
        "--demo",
        action="store_true",
        help="Marked synthetic board and load examples",
    )
    ap.add_argument(
        "--scenario", choices=tuple(SCENARIOS), help="Demonstration case for --demo"
    )
    ap.add_argument(
        "--local",
        action="store_true",
        help="Retain bench identifiers, SHA-256s and a private sidecar",
    )
    ap.add_argument(
        "--archive-raw",
        action="store_true",
        help="With --local, include a private ZIP of the original S1P files, photos and acquisition record",
    )
    a = ap.parse_args()
    try:
        separate(a.output, a.folder, a.ledger, a.project.parent if a.project else None)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    with outcome(a.output) as status:
        try:
            model = build(**vars(a))
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            ArithmeticError,
            RecursionError,
            ImportError,
        ) as exc:
            ap.error(str(exc))
        d = model["decision"]
        status["message"] = " / ".join(d[k] for k in ("source", "confidence", "action"))
        words = language()
        if model.get("reference"):
            ref = model["reference"]
            print("J1", words["reference"][ref["status"]])
            if ref["status"] != "compared":
                notice(words["reference"][ref["status"]])
            for code in ref.get("flags", []):
                notice(words["reference"][code])
        for item in d["issues"]:
            if item["level"] != "note":
                notice(words["issue"][item["code"]])
        print(d["source"], d["confidence"], d["action"], words["action"][d["action"]])
        print("Report:", a.output / "index.html")


if __name__ == "__main__":
    main()
