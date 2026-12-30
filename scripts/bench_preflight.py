"""Read every available RevB sweep before deciding which files to collect again."""

import argparse
from contextlib import contextmanager
from hashlib import sha256
from itertools import combinations, zip_longest
from pathlib import Path
import tempfile

from bench_archive import unpack
from bench_check import band_peak, complex_peak
from bench_decision import (
    COMPONENT,
    EPS,
    LOAD_LIMIT,
    MAX_GAP,
    METADATA,
    SLOTS,
    TARGET,
    filled,
    check_repeat,
)
from bench_input import (
    EVIDENCE,
    LOADS,
    MAX_SWEEP,
    _assemble,
    _bind,
    record,
    _ordinary,
    _read,
    _record_fields,
    _scan,
    capture,
    example_files,
)
from bench_precision import PeakInterval
from bench_review import conclusion, disposition, publish, terms
from bench_session import SCENARIOS, _example_traces, digest, simulation_text, trace_id
from tune import parse_touchstone, reflection_window

ORDER = (*LOADS, *SLOTS)
ROLE = dict(zip(ORDER, ("LOAD", "LOAD", "A", "A", "B", "B", "A2", "A2"), strict=True))
UNITS = {"HZ": 1, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}
ERRORS = (ValueError, OSError, TypeError, KeyError, OverflowError, RecursionError)


def needed(slots):
    return ORDER[
        : 8
        if {"R1", "R2"}.intersection(slots)
        else 6
        if {"B1", "B2"}.intersection(slots)
        else 4
    ]


def missing_fields(facts, slots):
    gaps = [k for k in METADATA if not filled(facts.get(k))]
    if facts.get("plane") not in ("SMA", "J1"):
        gaps.append("plane")
    if facts.get("kind") not in ("measurement", "synthetic"):
        gaps.append("kind")
    for k in ("manual_revb", "setup_unchanged"):
        if facts.get(k) is not True:
            gaps.append(k)
    if facts.get("ufl_mating_count") is None:
        gaps.append("ufl_mating_count")
    for k in ("load_id", "load_plane", "load_calibration_id", "load_role"):
        if not filled(facts.get(k)):
            gaps.append(k)
    if "B1" in slots:
        gaps.extend(
            k
            for k in ("site", *COMPONENT)
            if not filled(facts.get("replacement", {}).get(k))
        )
    return gaps


def first_difference(a, b):
    for first, second in zip_longest(a, b):
        if first != second:
            return [v for v in (first, second) if v is not None]
    return []


def band_problem(start, stop, unit):
    if start <= 2402 and stop >= 2480:
        return None
    # A different prefix could explain the extent. Never use this as a correction.
    for scale in UNITS.values():
        factor = scale / UNITS[unit]
        if start * factor <= 2402 and stop * factor >= 2480:
            return "unit"
    return "band"


class Review:
    def __init__(self, slots, plane=None, synthetic=False):
        self.expected = needed(slots)
        self.rows = {
            k: dict(slot=k, role=ROLE[k], status="keep") for k in self.expected
        }
        self.findings = []
        self.traces = {}
        self.hashes = {}
        self.bound_facts = None
        self.plane = plane
        self.synthetic = synthetic

    def flag(self, code, slots=(), at=(), line=None):
        slots = [k for k in self.expected if k in slots]
        action = disposition(code)
        issue = dict(
            code=code,
            slots=slots,
            mhz=list(dict.fromkeys(x for x in at if x is not None)),
            line=line,
        )
        if issue not in self.findings:
            self.findings.append(issue)
        priority = list(terms()["state"])
        for k in slots:
            current = self.rows[k]["status"]
            if priority.index(current) < priority.index(action):
                self.rows[k]["status"] = action

    def inspect(self, k, path):
        row = self.rows[k]
        try:
            raw = _ordinary(path, MAX_SWEEP).read_bytes()
            self.hashes[k] = sha256(raw).hexdigest()
            text = raw.decode("utf-8-sig")
        except ERRORS:
            self.flag("unreadable", [k])
            return
        if not self.synthetic and simulation_text(text):
            self.flag("sample", [k])
            return
        detail = {}
        precision = PeakInterval()
        try:
            ref, full = parse_touchstone(
                text, observe=precision.observe, details=detail
            )
        except (ValueError, ArithmeticError):
            self.flag(
                detail.get("error") or "number",
                [k],
                [detail.get("mhz")],
                detail.get("line"),
            )
            return
        finally:
            row.update(
                {
                    key: detail[key]
                    for key in (
                        "unit",
                        "format",
                        "version",
                        "points",
                        "range_mhz",
                        "reference_ohm",
                    )
                    if key in detail
                }
            )
        if ref != 50:
            row.pop("points", None)
            row.pop("range_mhz", None)
            self.flag("reference", [k], line=detail["header_line"])
            return
        mismatch = band_problem(*detail["range_mhz"], detail["unit"])
        if mismatch:
            self.flag(mismatch, [k], detail["range_mhz"], detail["header_line"])
            return
        try:
            band = reflection_window(full, 2402, 2480)
        except ValueError:
            self.flag("short", [k])
            return
        if not self.synthetic and trace_id(band) in _example_traces(2402, 2480):
            self.flag("sample", [k])
            return
        grid = [p[0] for p in full]
        edges = [f for f in (2402, 2480) if f not in grid]
        gap, a, b = max(
            ((b - a, a, b) for a, b in zip(grid, grid[1:]) if b > 2402 and a < 2480),
            key=lambda x: x[0],
        )
        if edges:
            self.flag("edge", [k], edges)
        if gap > MAX_GAP + 1e-9:
            self.flag("coarse", [k], [a, b])
        limit = LOAD_LIMIT if k in LOADS else TARGET
        peak, frequency = band_peak(band, limit)
        interval = None if edges else precision.peak_db()
        if interval and interval[1] - interval[0] <= 2 * EPS:
            interval = [peak, peak]
        row.update(
            worst_db=peak,
            worst_mhz=frequency,
            printed_bounds_db=interval,
            printed_step=precision.printed_step,
            max_gap_mhz=gap,
        )
        if abs(peak - limit) <= EPS:
            self.flag("boundary", [k], [frequency])
        elif interval and interval[0] <= limit + EPS and interval[1] >= limit - EPS:
            self.flag("rounding", [k], [frequency, precision.upper_mhz])
        if k in LOADS and peak > limit:
            self.flag("load_mismatch", [k], [frequency])
        self.traces[k] = (grid, band, None if edges else precision.radii)

    def pairs(self):
        # Compare each valid pair even when a file in another group is damaged.
        for k, h in combinations(self.traces, 2):
            _, x, _ = self.traces[k]
            _, y, _ = self.traces[h]
            if len(x) == len(y) and all(
                f == g and abs(a - b) < 1e-11 for (f, a), (g, b) in zip(x, y)
            ):
                self.flag("duplicate", [k, h])
        # A minority grid cannot be assumed wrong. Show the first discrepancy
        # with each distinct grid, and keep all originals until the operator checks.
        variants = {}
        for k, (grid, _, _) in self.traces.items():
            variants.setdefault(tuple(grid), []).append(k)
        if len(variants) > 1:
            first = next(iter(variants))
            for grid in list(variants)[1:]:
                self.flag(
                    "file_grid",
                    variants[first] + variants[grid],
                    first_difference(first, grid),
                )
        for k, h in zip(self.expected[::2], self.expected[1::2], strict=True):
            if k not in self.traces or h not in self.traces:
                continue
            grid, x, r = self.traces[k]
            other, y, s = self.traces[h]
            if grid != other:
                continue
            load = k in LOADS
            limit = LOAD_LIMIT if load else TARGET
            state = ROLE[k]
            delta = complex_peak(
                [f for f, _ in x], [v for _, v in x], [v for _, v in y], r, s
            )
            entries = [
                dict(
                    self.rows[a], state=state, passes=self.rows[a]["worst_db"] <= limit
                )
                for a in (k, h)
            ]

            def risk(code, _state):
                at = [e["worst_mhz"] for e in entries]
                if code == "phase_repeat":
                    at = [delta["peak_mhz"]]
                elif code == "rounding_phase":
                    at = [delta["upper_mhz"]]
                self.flag(code, [k, h], at)

            check_repeat(*entries, dict(delta, state=state), load, limit, risk)

    def can_capture(self, scans):
        return (
            set(scans) == set(self.traces)
            and all(k in scans for k in self.expected if k not in LOADS)
            and ("L2" not in scans or "L1" in scans)
            and not any(
                i["code"] in ("extra", "duplicate", "file_grid", "ambiguous")
                for i in self.findings
            )
        )

    def finish(self, data=None):
        f = data.facts if data else self.bound_facts or dict(plane=self.plane)
        desc = conclusion(data) if data else None
        if not f.get("plane"):
            self.flag("plane_required")
        if data:
            for info in desc["issues"]:
                code = info["code"]
                if code in (
                    "load_count",
                    "grid",
                    "coarse",
                    "edge",
                    "boundary",
                    "rounding",
                    "load_mismatch",
                    "split",
                    "phase_repeat",
                    "rounding_phase",
                    "margin",
                    "load_margin",
                    "rounding_margin",
                ):
                    continue
                if code == "load_identity" and f.get("load_role") != "calibration":
                    code = "load_unknown"
                where = info["where"]
                assigned = [
                    k for k in self.expected if ROLE[k] == where and k in self.traces
                ]
                at = []
                if code in ("recovery_phase", "rounding_recovery", "recovery_flip"):
                    assigned = ["A1", "A2", "R1", "R2"]
                    recovery = data.board.summary["recovery_gamma"]
                    at = (
                        [
                            recovery[
                                "peak_mhz" if code == "recovery_phase" else "upper_mhz"
                            ]
                        ]
                        if code != "recovery_flip"
                        else [self.rows[k]["worst_mhz"] for k in assigned]
                    )
                elif code == "rounding_change":
                    assigned = list(SLOTS)
                    at = [self.rows[k]["worst_mhz"] for k in assigned]
                elif code in ("changed", "plane", "calibration_changed"):
                    assigned = list(self.traces)
                elif info["level"] == "missing" and code not in (
                    "load_identity",
                    "load_unknown",
                    "hash",
                ):
                    assigned = []
                self.flag(code, assigned, at)
        for k, row in self.rows.items():
            row["plane"] = f.get("load_plane") if k in LOADS else f.get("plane")
        # Keep the decision blocked while a re-export may avoid another acquisition.
        blockers = [
            i["code"] for i in (desc or {}).get("issues", []) if i["level"] == "retest"
        ]
        only_export = bool(blockers) and all(
            disposition(code) == "export" for code in blockers
        )
        state = (
            "retest"
            if (desc and desc["confidence"] == "retest" and not only_export)
            or any(x["status"] == "repeat" for x in self.rows.values())
            else "reexport"
            if any(x["status"] == "export" for x in self.rows.values())
            else "incomplete"
            if self.findings or not data or desc["confidence"] != "consistent"
            else "ready"
        )
        if state != "ready" and desc and desc["confidence"] == "consistent":
            desc = None
        return dict(
            schema="revb-preflight/1",
            source=desc["source"]
            if desc
            else "synthetic"
            if self.synthetic
            else "file_check",
            status=state,
            plane=f.get("plane"),
            files=list(self.rows.values()),
            issues=self.findings,
            missing_fields=missing_fields(f, self.expected),
            decision=desc,
            assignment={},
            calibration_verified=False,
        )


@contextmanager
def source(folder, scenario):
    if scenario is not None:
        if folder is not None:
            raise ValueError("Use only one source")
        with tempfile.TemporaryDirectory() as tmp:
            paths, facts = example_files(Path(tmp), scenario)
            yield Path(tmp), _assemble(paths, facts, synthetic=True)
    else:
        if folder is None:
            raise ValueError("Choose a folder or an original archive")
        with unpack(Path(folder)) as root:
            if (
                not root.is_dir()
                or root.is_symlink()
                or getattr(root, "is_junction", lambda: False)()
            ):
                raise ValueError("Use a local folder")
            yield root, None


def preflight(folder=None, *, plane=None, scenario=None):
    if plane not in (None, "SMA", "J1") or scenario and plane:
        raise ValueError("Choose a reference plane only for original files")
    with source(folder, scenario) as (root, demo):
        entries = {}
        extra = False
        for p in root.iterdir():
            if p.suffix.lower() != ".s1p":
                continue
            k = p.stem.upper()
            if k not in ORDER:
                extra = True
                continue
            entries.setdefault(k, []).append(p)
        # Also list missing tail pairs when their raw files disappeared but a
        # sidecar still declares them. A declaration never supplies samples.
        declared = {}
        for file in root.iterdir():
            if file.name.lower() == EVIDENCE:
                try:
                    keys = _read(_ordinary(file, 128 * 1024)).get("digests")
                    declared = keys if isinstance(keys, dict) else {}
                except ERRORS:
                    pass
                break
        review = Review(
            set(entries) | set(declared),
            plane if demo is None else demo.facts["plane"],
            demo is not None,
        )
        if extra:
            review.flag("extra")
        for k in review.expected:
            if k not in entries:
                review.flag("missing", [k])
            elif len(entries[k]) != 1:
                review.flag("ambiguous", [k])
            else:
                review.inspect(k, entries[k][0])
        review.pairs()
        if demo:
            return review.finish(demo)
        try:
            scans, images, docs = _scan(root)
        except ERRORS:
            if not any(
                x["code"] in ("extra", "ambiguous", "unreadable")
                for x in review.findings
            ):
                review.flag("record_invalid")
            return review.finish()
        try:
            initial_docs = {k: digest(v) for k, v in docs.items()}
            unchanged = {k: digest(p) for k, p in scans.items()} == review.hashes
        except ERRORS:
            unchanged = False
        if not unchanged:
            review.flag("changed_input")
            return review.finish()
        if EVIDENCE in docs:
            try:
                raw = _read(docs[EVIDENCE])
                _record_fields(raw)
            except ERRORS:
                review.flag("record_invalid")
                return review.finish()
            try:
                facts = _bind(raw, review.hashes, images)
            except ERRORS:
                failed = [
                    k
                    for k in review.expected
                    if raw["digests"].get(k) != review.hashes.get(k)
                ]
                review.flag("binding", failed)
                return review.finish()
            if plane and facts["plane"] != plane:
                review.flag("binding", scans)
                return review.finish()
            review.plane = facts["plane"]
            review.bound_facts = facts
        if not review.plane and "session.json" not in docs:
            return review.finish()
        if not review.can_capture(scans):
            return review.finish()
        try:
            data = capture(root, plane=plane)
        except ERRORS:
            review.flag("record_invalid" if docs else "not_checked")
            return review.finish()

        try:
            unchanged = (
                record(data)["digests"] == review.hashes
                and initial_docs == {k: digest(v) for k, v in docs.items()}
                and (scans, images, docs) == _scan(root)
                and review.hashes == {k: digest(p) for k, p in scans.items()}
            )
        except ERRORS:
            unchanged = False
        if not unchanged:
            review.flag("changed_input")
            return review.finish()
        return review.finish(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    origin = p.add_mutually_exclusive_group(required=True)
    origin.add_argument(
        "--folder", type=Path, help="Original sweep directory or private RevB ZIP"
    )
    origin.add_argument("--demo", choices=SCENARIOS)
    p.add_argument("--plane", choices=["SMA", "J1"])
    a = p.parse_args()
    try:
        report = preflight(a.folder, plane=a.plane, scenario=a.demo)
        publish(a.output, report, "preflight", a.folder)
        print(
            report["status"],
            "·",
            len(report["files"]),
            "files ·",
            len(report["issues"]),
            "checks",
        )
    except ERRORS as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
