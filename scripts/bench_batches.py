"""Review 2–8 independent RevB acquisitions without pooling sweeps or estimating a cross-batch gain."""

import argparse
from itertools import combinations
from pathlib import Path
import tempfile
import unicodedata

from bench_archive import MAX_ARCHIVE, archive, unpack
from bench_decision import COMPONENT, METADATA, SLOTS, SUPPORT, filled
from bench_input import (
    EVIDENCE,
    LOADS,
    _assemble,
    _ordinary,
    _scan,
    capture,
    example,
    example_files,
    record,
)
from bench_preflight import ERRORS, ORDER
from bench_review import conclusion, publish
from bench_session import digest

MAX_BATCHES = 8
CONDITIONS = (
    *METADATA,
    "plane",
    "ufl_mating_count",
    "manual_revb",
    "setup_unchanged",
    "load_role",
    "load_id",
    "load_plane",
    "load_calibration_id",
)


def calibration_id(value):
    """Whitespace, case and full-width variants are not independent calibrations."""
    return " ".join(unicodedata.normalize("NFKC", value).lower().split())


def differences(first, other):
    a, b = first.facts, other.facts
    changed = [key for key in CONDITIONS if a.get(key) != b.get(key)]
    if first.board.grid != other.board.grid:
        changed.append("grid")
    if first.decision["stage"] != other.decision["stage"]:
        changed.append("stage")

    def part(batch):
        return batch.facts.get("replacement", {}) if len(batch.board.gamma) >= 4 else {}

    changed.extend(
        k for k in ("site", *COMPONENT) if part(first).get(k) != part(other).get(k)
    )
    changed.extend(
        k for k in SUPPORT if a.get("support", {}).get(k) != b.get("support", {}).get(k)
    )
    return changed


def traces(batch):
    for group, slots in ((batch.board, SLOTS), (batch.load, LOADS)):
        if group:
            for k, values in zip(slots, group.gamma):
                yield k, group.band, values


def reused(first, other):
    shared = set()
    for key, band, points in traces(first):
        for second, axis, values in traces(other):
            if band == axis and all(
                abs(a - b) < 1e-11 for a, b in zip(points, values, strict=True)
            ):
                shared.update([key, second])
    return [k for k in ORDER if k in shared]


def compare(runs, *, demo=False, invalid=None):
    """Each conclusion comes from a whole, locally recomputed capture."""
    if not 2 <= len(runs) <= MAX_BATCHES:
        raise ValueError("Choose 2–8 original batches")
    issues = []

    def flag(code, batches, slots=()):
        issues.append(dict(code=code, batches=batches, slots=list(slots)))

    batches = []
    usable = {}
    for i, run in enumerate(runs, 1):
        row = dict(number=i, plane=None, decision=None)
        batches.append(row)
        if run is None:
            flag((invalid or {}).get(i, "invalid"), [i])
            continue
        if (run.decision["source"] == "synthetic") != demo:
            flag("source", [i])
            continue
        f = run.facts
        if (not demo and f["kind"] != "measurement") or not all(
            filled(f.get(k)) for k in ("board_id", "calibration_id")
        ):
            flag("unbound", [i])
            continue
        usable[i] = run
        row.update(plane=f["plane"], decision=conclusion(run))
        if run.decision["confidence"] != "consistent":
            flag("retest", [i])
    changes = []
    for i, k in combinations(usable, 2):
        first, other = usable[i], usable[k]
        a, b = first.facts, other.facts
        same = a["board_id"].strip() == b["board_id"].strip()
        if not same:
            flag("board", [i, k])
        if calibration_id(a["calibration_id"]) == calibration_id(b["calibration_id"]):
            flag("calibration", [i, k])
        shared = reused(first, other)
        if shared:
            flag("reuse", [i, k], shared)
        if i == 1 and same:
            changes.append(dict(batch=k, fields=differences(first, other)))
    # Suppress otherwise actionable recommendations for conflicting provenance.
    for item in issues:
        if item["code"] in ("board", "calibration", "reuse", "changed", "source"):
            for i in item["batches"]:
                batches[i - 1]["decision"] = None
    return dict(
        schema="revb-batches/1",
        source="synthetic"
        if demo
        else "declared_measurement"
        if usable
        else "file_check",
        status="blocked" if issues else "separate",
        batches=batches,
        differences=changes,
        issues=issues,
        merged=False,
        assignment={},
        calibration_verified=False,
    )


def fingerprint(path):
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError("Choose the original folder or archive")
    if path.is_file():
        if path.suffix.lower() != ".zip":
            raise ValueError("Expected an original RevB ZIP")
        return digest(_ordinary(path, MAX_ARCHIVE))
    scans, images, docs = _scan(path)
    if EVIDENCE not in docs or "session.json" in docs:
        raise ValueError("Each batch needs its own RevB evidence and original files")
    return ({k: digest(p) for k, p in scans.items()}, images, digest(docs[EVIDENCE]))


def _review(paths, private=None):
    paths = [Path(p) for p in paths]
    if not 2 <= len(paths) <= MAX_BATCHES:
        raise ValueError("Choose 2–8 original batches")
    initial = {}
    runs = [None] * len(paths)
    errors = {}
    for i, p in enumerate(paths, 1):
        try:
            initial[i] = fingerprint(p)
        except ERRORS:
            errors[i] = "invalid"
    for i, p in enumerate(paths, 1):
        if i in errors:
            continue
        try:
            with unpack(p) as folder:
                runs[i - 1] = capture(folder)
        except ERRORS:
            errors[i] = "invalid"
    for i, p in enumerate(paths, 1):
        if i not in initial:
            continue
        try:
            if initial[i] == fingerprint(p):
                continue
        except ERRORS:
            pass
        errors[i] = "changed"
        runs[i - 1] = None
    result = compare(runs, invalid=errors)
    if private is not None:
        if result["status"] != "separate":
            raise ValueError("Resolve the batch checks before copying originals")
        private.mkdir()
        for i, (p, run) in enumerate(zip(paths, runs, strict=True), 1):
            dest = private / f"batch-{i:02d}.zip"
            with unpack(p) as folder:
                archive(dest, run, folder)
            with unpack(dest) as copy:
                reread = capture(copy)
                if record(reread) != record(run) or conclusion(reread) != conclusion(
                    run
                ):
                    raise ValueError("Local batch did not reproduce its own record")
        if any(initial[i] != fingerprint(p) for i, p in enumerate(paths, 1)):
            raise ValueError("Originals changed during the private export")
    return result


def demo_runs():
    """Two labelled acquisition histories with distinct curves and lab conditions."""
    with tempfile.TemporaryDirectory() as tmp:
        files, facts = example_files(Path(tmp), scale=0.992)
        facts.update(
            calibration_id="示例校准二",
            load_calibration_id="示例校准二",
            fixture="另一条示例转接线",
            posture="示例夹具旋转",
            ufl_mating_count=3,
        )
        return [example("keep"), _assemble(files, facts, synthetic=True)]


def review(paths=(), *, demo=False):
    if demo:
        if paths:
            raise ValueError("Do not mix demo and original files")
        return compare(demo_runs(), demo=True)
    return _review(paths)


def build(out, paths=(), *, demo=False, archive_raw=False):
    if not archive_raw:
        result = review(paths, demo=demo)
        publish(out, result, "batches", *paths)
        return result
    if demo:
        raise ValueError("Do not create a private archive from a demonstration")
    from bench_report import separate

    separate(out, *paths)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp)
        result = _review(paths, folder / "private")
        publish(folder / "summary", result, "batches", *paths)
        (folder / "private").rename(folder / "summary" / "private")
        separate(out, *paths)
        (folder / "summary").rename(out)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument(
        "inputs", nargs="*", type=Path, help="One original directory or ZIP per batch"
    )
    p.add_argument("--demo", action="store_true")
    p.add_argument(
        "--archive-raw",
        action="store_true",
        help="Also save each batch as a separate private ZIP",
    )
    a = p.parse_args()
    try:
        result = build(a.output, a.inputs, demo=a.demo, archive_raw=a.archive_raw)
        print(
            result["status"], "·", len(result["batches"]), "batches · no merged sweeps"
        )
    except ERRORS as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
