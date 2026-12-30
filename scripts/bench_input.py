"""Read a local RevB acquisition set or a verified six-sweep ledger without writing inputs."""

from hashlib import sha256
import json
from pathlib import Path
import tempfile
from typing import NamedTuple

from bench_check import LOAD_ROLES, SweepSet, assessment, read_group
from bench_decision import COMPONENT, METADATA, SLOTS, SUPPORT, bound_digest
from bench_session import SCENARIOS, demo_curve, digest

EVIDENCE = "revb-evidence.json"
FORMAT = "revb-evidence/1"
LOADS = ("L1", "L2")
MAX_SWEEP = 4 * 1024**2
MAX_IMAGE = 16 * 1024**2
FIELDS = (
    *METADATA,
    "plane",
    "kind",
    "ufl_mating_count",
    "manual_revb",
    "setup_unchanged",
    "load_role",
    "load_id",
    "load_plane",
    "load_calibration_id",
    "replacement",
    "support",
)


class Capture(NamedTuple):
    board: SweepSet
    load: SweepSet | None
    facts: dict
    decision: dict
    project_verified: bool = False
    ledger_verified: bool = False


def record(capture):
    """Prepare a local sidecar. No raw samples, absolute paths or image data."""
    marks = {}
    for group, slots in ((capture.board, SLOTS), (capture.load, LOADS)):
        if group:
            for k, row in zip(slots, group.summary["sweeps"]):
                marks[k] = row["sha256"]
    return dict(schema=FORMAT, facts=capture.facts, digests=marks)


def _ordinary(path, limit):
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= limit
        or path.resolve().parent != path.parent.resolve()
    ):
        raise ValueError("Expected a local file within the size limit: " + path.name)
    return path


def _image(path):
    data = _ordinary(path, MAX_IMAGE).read_bytes()
    if not (data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")):
        raise ValueError("Expected a PNG or JPEG evidence image")
    return sha256(data).hexdigest()


def _scan(folder):
    if (
        not folder.is_dir()
        or folder.is_symlink()
        or getattr(folder, "is_junction", lambda: False)()
    ):
        raise ValueError("Choose a local folder of original sweeps")
    scans, images, docs = {}, {}, {}
    for p in folder.iterdir():
        stem, suffix = p.stem.upper(), p.suffix.lower()
        if suffix == ".s1p":
            if stem not in (*SLOTS, *LOADS) or stem in scans:
                raise ValueError(
                    "Use unique A1, A2, B1, B2, R1, R2 and L1, L2 file names"
                )
            scans[stem] = _ordinary(p, MAX_SWEEP)
        elif p.name.lower() in (EVIDENCE, "session.json"):
            if p.name.lower() in docs:
                raise ValueError("Duplicate session file")
            docs[p.name.lower()] = _ordinary(p, 128 * 1024)
        elif suffix in (".png", ".jpg", ".jpeg") and stem.lower() in SUPPORT:
            if stem.lower() in images:
                raise ValueError("Supply at most one photo per role")
            images[stem.lower()] = _image(p)
    return scans, images, docs


def _unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("Duplicate key in the acquisition record")
    return d


def _read(path):
    try:
        raw = json.loads(path.read_text("utf-8-sig"), object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("Invalid nesting in the acquisition record") from exc
    if not isinstance(raw, dict):
        raise ValueError("Expected one measurement object")
    return raw


def _check_fields(facts):
    if not isinstance(facts, dict) or not facts.keys() <= set(FIELDS):
        raise ValueError("Unexpected fields in RevB evidence")
    if facts.get("kind") not in ("measurement", "file_check") or facts.get(
        "plane"
    ) not in ("J1", "SMA"):
        raise ValueError("Expected measurement or file check and an explicit plane")
    if facts.get("load_role", "unknown") not in LOAD_ROLES or facts.get(
        "load_plane"
    ) not in (None, "SMA", "J1", ""):
        raise ValueError("Unknown load type or calibration plane")
    if any(
        type(facts.get(k)) not in (bool, type(None))
        for k in ("manual_revb", "setup_unchanged")
    ):
        raise ValueError("Invalid setup confirmation")
    times = facts.get("ufl_mating_count")
    if times is not None and (type(times) is not int or not 0 <= times <= 99999):
        raise ValueError("Check the U.FL mating count")
    part = facts.get("replacement", {})
    if not isinstance(part, dict) or not set(part) <= set(COMPONENT) | {"site"}:
        raise ValueError("Invalid replacement")
    for group, fields in (
        (facts, (*METADATA, "load_id", "load_calibration_id")),
        (part, (*COMPONENT, "site")),
    ):
        for k in fields:
            value = group.get(k, "")
            if (
                not isinstance(value, str)
                or len(value) > 120
                or any(
                    ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF
                    for c in value
                )
            ):
                raise ValueError("Unexpected text field: " + k)
    support = facts.get("support", {})
    if (
        not isinstance(support, dict)
        or not support.keys() <= set(SUPPORT)
        or not all(bound_digest(v) for v in support.values())
    ):
        raise ValueError("Invalid photo digest")
    return facts


def _record_fields(sidecar):
    if (
        set(sidecar) != {"schema", "facts", "digests"}
        or sidecar["schema"] != FORMAT
        or not isinstance(sidecar["digests"], dict)
    ):
        raise ValueError("Expected revb-evidence/1")
    return _check_fields(sidecar["facts"])


def _bind(sidecar, hashes, support):
    facts = _record_fields(sidecar)
    if sidecar["digests"] != hashes:
        raise ValueError(
            "The list of sweeps or their original bytes changed. Recheck the raw files"
        )
    if facts.get("support", {}) != support:
        raise ValueError("Calibration or assembly image changed or missing")
    return facts


def _merge(facts, other):
    for key, value in other.items():
        if key in facts and facts[key] != value:
            raise ValueError("Inconsistent measurement metadata: " + key)
        facts[key] = value


def _manifest(session, entries):
    names = [
        {"file": entries[k].name, "state": s}
        for k, s in zip(SLOTS, ("A", "A", "B", "B", "A2", "A2"))
        if k in entries
    ]
    if (
        len(names) != 6
        or session.get("kind") != "measurement"
        or session.get("sweeps") != names
        or not set((*METADATA, "plane", "ufl_mating_count", "replacement"))
        <= session.keys()
    ):
        raise ValueError("The session must describe these six raw files in order")
    if "preflight" in session:
        proof = dict(
            plane=session["plane"],
            records=[
                dict(row, sha256=digest(entries[k]))
                for k, row in zip(SLOTS, names, strict=True)
            ],
        )
        if session["preflight"] != proof:
            raise ValueError("Changed file, order or reference plane after preflight")
    return {
        k: session[k]
        for k in (*METADATA, "kind", "plane", "ufl_mating_count", "replacement")
    }


def _ordered(scans, allowed):
    group = [k for k in allowed if k in scans]
    if tuple(group) != allowed[: len(group)]:
        raise ValueError("Missing a sweep in the acquisition order")
    return [scans[k] for k in group]


def _assemble(scans, facts, *, project_ok=False, ledger_ok=False, synthetic=False):
    order = _ordered(scans, SLOTS)
    if len(order) not in (2, 4, 6):
        raise ValueError("Start with A1 and A2. Add B1/B2 and R1/R2 in complete pairs")
    loads = _ordered(scans, LOADS)
    plane = facts.get("plane")
    group = read_group(order, plane, synthetic=synthetic, ledger_order=ledger_ok)
    load = None
    if loads:
        load = read_group(
            loads,
            facts.get("load_plane") or plane,
            load=facts.get("load_role", "unknown"),
            synthetic=synthetic,
        )
    decision = assessment(group, load, facts, synthetic=synthetic)
    return Capture(group, load, facts, decision, project_ok, ledger_ok)


def capture(folder=None, *, plane=None, project=None, ledger=None):
    """Read the canonical named exports, optionally cross-checking the P1 session."""
    if folder is None and ledger is None:
        raise ValueError("Supply a folder or a verified ledger")
    scans, images, docs = _scan(folder) if folder is not None else ({}, {}, {})
    initial = (scans.copy(), images, docs)
    facts = {}
    ledger_ok = project_ok = synthetic = False
    if plane is not None:
        facts["plane"] = plane
    records = {}
    if ledger:
        if not project:
            raise ValueError("Supply the matching board project to verify the ledger")
        if set(scans).intersection(SLOTS) or "session.json" in docs:
            raise ValueError(
                "Keep board sweeps in the ledger and load checks in a separate folder"
            )
        from bench_ledger import verify

        if ledger.is_symlink() or getattr(ledger, "is_junction", lambda: False)():
            raise ValueError("Use the original local ledger")
        ledger_mark = digest(_ordinary(ledger / "checksums.json", 128 * 1024))
        _ordinary(ledger / "session.json", 128 * 1024)
        result = verify(ledger, project)
        entries = result["evidence"]
        states = [row["manifest"]["assembly_id"] for row in entries]
        if states != ["A", "A", "B", "B", "A2", "A2"]:
            raise ValueError(
                "The RevB report requires exactly two sweeps per state. Keep all raw records in the original ledger"
            )
        for i, (slot, state, row) in enumerate(
            zip(SLOTS, states, entries, strict=True), 1
        ):
            path = ledger / "sweeps" / f"{i:02d}-{state}.s1p"
            scans[slot] = _ordinary(path, MAX_SWEEP)
            records[slot] = row["manifest"]["sha256"]
        session = _read(ledger / "session.json")
        synthetic = result["kind"] == "synthetic"
        _merge(
            facts,
            {
                k: session[k]
                for k in (*METADATA, "kind", "plane", "ufl_mating_count", "replacement")
            },
        )
        ledger_ok = True
    marks = {k: digest(v) for k, v in scans.items()}
    docmarks = {k: digest(v) for k, v in docs.items()}
    if any(marks[k] != v for k, v in records.items()):
        raise ValueError("Ledger input changed while reading")
    if EVIDENCE in docs:
        _merge(facts, _bind(_read(docs[EVIDENCE]), marks, images))
    if "session.json" in docs:
        _merge(facts, _manifest(_read(docs["session.json"]), scans))
    if project and not synthetic:
        from pi_bench import manual_project
        from bench_ledger import snapshot

        board_mark = snapshot(project, demo=False)
        if manual_project(project) != "RevB":
            raise ValueError("Use the reviewed manual RevB fixture")
        project_ok = True
        if "session.json" in docs:
            from bench_ledger import capture as import_ledger, verify

            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "ledger"
                import_ledger(docs["session.json"], project, path)
                result = verify(path, project)
                if [marks[k] for k in SLOTS] != [
                    row["manifest"]["sha256"] for row in result["evidence"]
                ]:
                    raise ValueError("Session changed while checking originals")
                ledger_ok = True
    if not facts.get("plane"):
        raise ValueError(
            "Select the actual reference plane with --plane SMA or --plane J1"
        )
    facts["support"] = images
    facts.setdefault("kind", "file_check")
    if not synthetic:
        _check_fields(facts)
    result = _assemble(
        scans, facts, project_ok=project_ok, ledger_ok=ledger_ok, synthetic=synthetic
    )
    if (
        marks != {k: digest(v) for k, v in scans.items()}
        or docmarks != {k: digest(v) for k, v in docs.items()}
        or (folder is not None and initial != _scan(folder))
        or (ledger and ledger_mark != digest(ledger / "checksums.json"))
        or (project_ok and board_mark != snapshot(project, demo=False))
    ):
        raise ValueError("Inputs changed while checking the report")
    if record(result)["digests"] != marks:
        raise ValueError("Sweep content changed while checking the report")
    return result


def example(scenario="complete"):
    """Known analytical curves, marked synthetic in both the files and the report."""
    with tempfile.TemporaryDirectory() as tmp:
        files, facts = example_files(Path(tmp), scenario)
        return _assemble(files, facts, synthetic=True)


def example_files(folder, scenario="complete", *, scale=1.0):
    """Build the same marked files for offline preflight and cross-interface checks."""
    if scenario not in SCENARIOS:
        raise ValueError("Unknown synthetic scenario")
    files = {}
    for k, key in enumerate((*SLOTS, *LOADS)):
        if SCENARIOS[scenario] <= k < 6:
            continue
        lines = ["! SYNTHETIC DEMO", "# MHz S RI R 50"]
        for f, g in demo_curve(k, scenario):
            g *= scale
            # Keep the declared precision identical to the generated page
            # even for exactly zero imaginary values in the synthetic data.
            lines.append(f"{f} {g.real:.15f} {g.imag:.15f}")
        files[key] = folder / (key + ".s1p")
        with files[key].open("x", encoding="ascii", newline="\n") as stream:
            stream.write("\n".join(lines) + "\n")
    return files, dict(
        kind="synthetic",
        board_id="合成样板",
        instrument="数学示例",
        calibration_id="示例校准",
        plane="SMA",
        fixture="示例夹具",
        posture="固定示例",
        ufl_mating_count=1,
        manual_revb=True,
        setup_unchanged=True,
        load_role="calibration" if scenario == "calibration" else "independent",
        load_plane="SMA",
        load_id="合成负载",
        load_calibration_id="示例校准",
        replacement=dict(
            site="S1",
            value="1.1 pF",
            part_number="示例器件",
            lot="合成记录",
            tolerance="±0.1 pF",
        ),
        support={},
    )
