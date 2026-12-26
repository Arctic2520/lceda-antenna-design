"""Export and replay the public routed fixture using complex input impedances."""

import argparse
import csv
from itertools import product
import hashlib
import json
import math
from pathlib import Path
from types import SimpleNamespace

from antenna import read, verified_case
from demo_project import routed
from draw import overlap, verify
from joint import assess, variations, sort_rows
from matching import db
from metrics import sample_margin
from placement_review import digest, evidence_digest, preview_record
from pcb_copy import proposed
from product import edge_summary, SIDES
from planar import geometry
from screening import converged

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "assets/joint_auto_23mm.json"
EXAMPLE = ROOT / "examples/v2.0/selection"
COLUMNS = ["candidate", "trial", "MHz", "R_ohm", "X_ohm"]


def fingerprint(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def fixture_model(label, cfg):
    """Only the simple fixed demo at its original top edge is admitted here."""
    i = int(label["id"][1:])
    offset, shape = list(product(cfg["offsets_mm"], cfg["structures"]))[i]
    p = cfg["common"] | shape
    for key in ("feed_mm", "short_mm"):
        p[key] = round(p[key] + offset, 7)
    if label != dict(
        id=f"c{i:02d}",
        edge="top",
        offset_mm=offset,
        type=shape["type"],
        feed_mm=p["feed_mm"],
    ):
        raise ValueError("Different position, offset or radiator")
    return p | dict(
        board_mm=[23.0, 45.0],
        margin_mm=1.0,
        clearance_mm=8.0,
        existing_copper=[[2, "TEST", 4.0, 29.5, 15.0, 1.0]],
    )


def export(solved, checked, output):
    """Require a real approved placement. Publish no project, local paths or raw log."""
    cfg = read(CONFIG)
    plan = read(solved / "plan.json")
    decision = read(checked / "decision.json")
    preview = read(solved / "preview.json")
    inspection = read(checked / "board.json")
    rows = read(solved / "ranking.json")
    if (
        cfg != plan["config"]
        or not decision["copy_verified"]
        or decision["stage"] != "verified"
        or decision["source_sha256"] != plan["source_hash"]
        or decision["edges"] != inspection["edges"]
        or decision["project_sha256"] != inspection["project_sha256"]
        or read(checked / "plan.json") != plan
        or decision["changes"] != read(checked / "placement/diff.json")
        or preview != read(checked / "preview.json")
        or preview["plan_sha256"] != digest(plan)
        or preview["ranking_sha256"] != digest(rows)
        or preview["candidate"] != rows[0]
        or digest(evidence_digest(solved, rows)) != preview["evidence_sha256"]
        or len(plan["viable"]) != 6
        or len(plan["rejected"]) != 18
        or read(checked / "ranking.json") != rows
    ):
        raise ValueError(
            "Need the reviewed public demonstration, its sweeps and confirmed copy"
        )
    diff = read(checked / "placement/diff.json")
    record = dict(
        kind="simulation",
        measured=False,
        config_sha256=digest(cfg),
        config_file_sha256=preview["config_file_sha256"],
        inspection=inspection,
        inspection_sha256=digest(inspection),
        rejected_positions=plan["rejected"],
        source_sha256=plan["source_hash"],
        approval_sha256=preview["approval_sha256"],
        copper_sha256=preview["copper_sha256"],
        evidence_sha256=preview["evidence_sha256"],
        readback=read(checked / "placement/readback.json"),
        diff=diff,
        viable=plan["viable"],
        rejected=len(plan["rejected"]),
        ranking=rows,
        checks={},
        fine_power={},
    )
    output.mkdir(parents=True)
    with (output / "ports.csv").open("x", encoding="ascii", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(COLUMNS)
        for label in record["viable"]:
            ident = label["id"]
            model = fixture_model(label, cfg)
            checks, more = variations(model, cfg)
            for name, expected in (checks | more).items():
                folder = solved / ident / name
                _, actual, _, results = verified_case(folder)
                log = (folder / "run.log").read_text(encoding="utf8", errors="replace")
                if (
                    actual != expected
                    or not converged(log)
                    or "Unused primitive" in log
                ):
                    raise ValueError("Unverified solver case")
                record["checks"][ident + "/" + name] = digest(expected)
                if name == "fine":
                    record["fine_power"][ident] = [
                        results[k] for k in ("radiated_W", "accepted_W")
                    ]
                with (folder / "sweep.csv").open(encoding="ascii") as f:
                    for r in csv.DictReader(f):
                        writer.writerow([ident, name, r["MHz"], r["R_ohm"], r["X_ohm"]])
                if name == "base" and results["score"] > expected["s11_limit_db"]:
                    break
    record["ports_sha256"] = fingerprint(output / "ports.csv")
    (output / "record.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf8",
        newline="\n",
    )
    return replay(output)


def verify_review(record, cfg, g):
    """Rebuild the original 8 mm inspection, copper commands and approval digest."""
    from pi_replay import valid_digest

    board = record["inspection"]
    geom = board["geometry_check"]
    if (
        not valid_digest(board["project_sha256"])
        or digest(board) != record["inspection_sha256"]
        or board["size_mm"] != [23, 45]
        or board["frame"] != "rectangle"
        or board["depth_mm"] != 8
        or board["unresolved"]
        or board["unresolved_items"]
        or not geom["available"]
        or not geom["complete"]
        or geom["blockers"]
        or geom["origin_mm"] != [0, 0]
        or geom["size_mm"] != board["size_mm"]
        or len(board["items"]) != 5
        or len({v["id"] for v in board["items"]}) != 5
    ):
        raise ValueError("Expected an unmodified routed demo inspection")
    expected = [
        ("LINE", 2, "TEST", [4, 29.5, 19, 30.5]),
        ("FILL", 1, "GND", [1, 8, 22, 44]),
        ("PAD", 2, "TEST", [4, 29.5, 5, 30.5]),
        ("PAD", 2, "TEST", [18, 29.5, 19, 30.5]),
        ("PAD", 1, "GND", [10, 35, 11, 36]),
    ]
    for item in board["items"]:
        expected.remove((item["kind"], item["layer"], item["net"], item["box"]))
        x, y, a, b = item["box"]
        if item["edges"] != [
            e for e, gap in zip(SIDES, (y, 23 - a, 45 - b, x)) if gap < 8
        ]:
            raise ValueError("A copper envelope changed sides")
    [ground] = [v["id"] for v in board["items"] if v["kind"] == "FILL"]
    if board["edges"] != edge_summary(board) or geom["edges"] != {
        k: dict(strip_mm=width, nearest_id=ground)
        for k, width in zip(SIDES, (8, 1, 1, 1))
    }:
        raise ValueError("Unexpected four-edge inspection or copper clearances")
    design = dict(
        source_hash=record["source_sha256"],
        config=cfg,
        viable=record["viable"],
        rejected=record["rejected_positions"],
    )
    if len(design["rejected"]) != record["rejected"]:
        raise ValueError("Missing geometric rejection")
    plan = dict(
        edge="top",
        ground=ground,
        available_mm=8.0,
        margin_mm=1.0,
        remove=[],
        reuse_pads=[],
        existing_boxes=1,
    )
    fixture = SimpleNamespace(
        raw={}, dimensions=lambda i: board["size_mm"], x=0.0, y=0.0
    )
    changes = proposed(fixture, plan, g)
    raw = CONFIG.read_bytes().replace(b"\r\n", b"\n")
    if not any(
        hashlib.sha256(data).hexdigest() == record["config_file_sha256"]
        for data in (raw, raw.replace(b"\n", b"\r\n"))
    ):
        raise ValueError("Different configuration file")
    preview = preview_record(
        design,
        record["ranking"][0],
        plan,
        g,
        record["evidence_sha256"],
        record["config_file_sha256"],
        changes,
        record["ranking"],
    )
    if any(preview[k] != record[k] for k in ("copper_sha256", "approval_sha256")):
        raise ValueError("Confirmation differs from the rebuilt copper or design")
    return {edge: board["edges"][edge]["count"] for edge in SIDES}


def sample(points, cfg):
    band = cfg["band_mhz"]
    f = cfg["target_mhz"]
    span = f * cfg["span_fraction"]
    expected = sorted(
        {round(f - span + span * i / 200, 8) for i in range(401)}
        | {round(band[0] + (band[1] - band[0]) * i / 80, 8) for i in range(81)}
        | {f}
    )
    if len(points) != len(expected) or any(
        not math.isfinite(value) or abs(freq - true) > 1e-7 or not math.isfinite(freq)
        for (freq, value), true in zip(points, expected)
    ):
        raise ValueError("Incomplete or reordered complex sweep")
    k = min(range(len(points)), key=lambda j: points[j][1])
    return dict(
        min_mhz=points[k][0],
        edge_min=k in (0, len(points) - 1),
        score=max(y for x, y in points if band[0] - 1e-7 <= x <= band[1] + 1e-7),
        detune_margin_mhz=sample_margin(points, band, cfg["s11_limit_db"]),
    )


def replay(folder=EXAMPLE, *, traces=None):
    from pi_replay import check_numeric, valid_digest

    cfg = read(CONFIG)
    record = read(folder / "record.json")
    if (
        record["kind"] != "simulation"
        or record["measured"] is not False
        or record["config_sha256"] != digest(cfg)
        or record["ports_sha256"] != fingerprint(folder / "ports.csv")
        or any(
            not valid_digest(record[tag + "_sha256"])
            for tag in ("source", "approval", "copper", "evidence")
        )
        or [v["id"] for v in record["viable"]] != [f"c{i:02d}" for i in range(6)]
        or record["rejected"] != 18
    ):
        raise ValueError("Changed automatic selection record")
    samples = {}
    with (folder / "ports.csv").open(encoding="ascii", newline="") as fh:
        reader = csv.reader(fh)
        if next(reader, None) != COLUMNS:
            raise ValueError("Unexpected impedance table")
        for ident, case, freq, r, x in reader:
            z = complex(float(r), float(x))
            if not math.isfinite(abs(z)) or z.real <= 0:
                raise ValueError("Invalid fixture impedance")
            samples.setdefault((ident, case), []).append(
                (float(freq), db(z, cfg["common"]["port_ohm"]))
            )
    rows, checksums, efficiency = [], {}, set()
    for label in record["viable"]:
        ident = label["id"]
        model = fixture_model(label, cfg)
        checks, more = variations(model, cfg)
        results = {}
        for name, p in (checks | more).items():
            key = ident, name
            if key not in samples:
                raise ValueError("Missing assembly or numerical check")
            pts = samples.pop(key)
            checksums[ident + "/" + name] = digest(p)
            results[name] = sample(pts, p)
            if traces is not None:
                traces.setdefault(ident, {})[name] = [
                    [f, round(value, 6)] for f, value in pts if 2290 <= f <= 2590
                ]
            if name == "fine":
                rad, accepted = record["fine_power"][ident]
                if not 0 < rad <= accepted or not math.isfinite(accepted):
                    raise ValueError("Invalid simulated power")
                loss = next(y for f, y in pts if abs(f - p["target_mhz"]) < 1e-7)
                results[name]["total_efficiency"] = (
                    rad / accepted * (1 - 10 ** (loss / 10))
                )
                efficiency.add(ident)
            if name == "base" and results[name]["score"] > p["s11_limit_db"]:
                break
        rows.append(assess(label, model, results, checks))
    if (
        samples
        or record["checks"] != checksums
        or efficiency != set(record["fine_power"])
    ):
        raise ValueError("Unexpected runs or changed trial settings")
    ranked = sort_rows(rows)
    for archived, recomputed in zip(record["ranking"], ranked, strict=True):
        check_numeric(archived, recomputed)
    best = ranked[0]
    if not best["passed"] or not best["stability"]["converged"]:
        raise ValueError("This record has no verified winner")
    label = next(item for item in record["viable"] if item["id"] == best["id"])
    g = geometry(fixture_model(label, cfg))
    counts = verify_review(record, cfg, g)
    original = routed()
    extra = overlap(g["fills"])[1:]
    actual = original | dict(
        fills=original["fills"] + extra, pads=original["pads"] + g["pads"]
    )
    verify(actual, record["readback"])
    changes = record["diff"]
    if (
        record["readback"]["pass"] is not True
        or changes["drc"] is not True
        or changes["removed"]
        or changes["preserved_lines"] != len(original["lines"])
        or not changes["source_before"]
        == changes["source_after"]
        == record["source_sha256"]
        or len(set(changes["added"])) != len(changes["added"])
        or len(changes["added"]) != len(extra) + len(g["pads"])
    ):
        raise ValueError("Unexpected change, unverified copy or DRC failure")
    return dict(
        kind="simulation",
        measured=False,
        mode="robust",
        replay=True,
        source_unchanged=True,
        edge_counts=counts,
        approval_matches=True,
        drc=True,
        readback=True,
        verified_cases=len(checksums),
        geometric_rejections=record["rejected"],
        ranking=ranked,
        selected=best["id"],
        type=best["type"],
        edge=best["edge"],
        worst_db=best["worst_db"],
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group()
    group.add_argument(
        "--export", nargs=3, type=Path, metavar=("SOLVED", "CHECKED", "OUTPUT")
    )
    group.add_argument("--reference", type=Path, default=EXAMPLE)
    args = ap.parse_args()
    try:
        print(
            json.dumps(
                export(*args.export) if args.export else replay(args.reference),
                indent=2,
            )
        )
    except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
        ap.error(str(exc))
