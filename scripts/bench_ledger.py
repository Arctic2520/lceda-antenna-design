"""Import raw one-port sessions without editing source files. Keep evidence separate."""

import argparse
import csv
from pathlib import Path
import re
import shutil
import tempfile

from antenna import read, save
from bench_session import compare, digest
from product import documents, project_digest
from tune import touchstone
from outcome import outcome


def field(record, key):
    value = record.get(key)
    if (
        not isinstance(value, str)
        or not value.strip()
        or value.strip().startswith(("RECORD_", "REPLACE_"))
    ):
        raise ValueError("Fill in " + key)
    return value.strip()


def snapshot(project, *, demo):
    """Verify that a folder project includes its declared PCB documents."""
    if not project.is_file() or not project.stat().st_size:
        raise ValueError("Missing engineering snapshot")
    if project.suffix.lower() == ".eprj3":
        boards = read(project).get("profile", {}).get("pcbs")
        if not isinstance(boards, dict) or not boards:
            raise ValueError("Missing PCB list in folder project")
        actual = []
        for pcb in sorted((project.parent / "pcb").glob("*.epcb2")):
            records = documents(pcb.read_text(encoding="utf-8-sig"))
            ids = {
                h.get("uuid")
                for h, rows in records
                if h.get("docType") == "PCB" and rows
            }
            if len(ids) != 1 or not next(iter(ids)):
                raise ValueError("Cannot identify PCB document")
            actual.extend(ids)
        if len(actual) != len(boards) or set(actual) != set(boards):
            raise ValueError("Missing or mismatched PCB documents")
    elif not demo and project.suffix.lower() in (".s1p", ".json"):
        raise ValueError("Use the board project, not a sweep or session template")
    return project_digest(project)


def validate_preflight(session, manifests):
    """Keep the optional browser handoff tied to the original file contents."""
    if "preflight" not in session:
        return
    proof = session["preflight"]
    if len(manifests) != 6 or session.get("kind") != "measurement":
        raise ValueError("The RevB preflight covers six declared measurements")
    records = []
    for path, stem, state in zip(
        manifests,
        ("a1", "a2", "b1", "b2", "r1", "r2"),
        ("A", "A", "B", "B", "A2", "A2"),
        strict=True,
    ):
        m = read(path)
        if m["original_file"].lower() != stem + ".s1p" or m["assembly_id"] != state:
            raise ValueError("Changed RevB preflight order or file name")
        records.append(dict(file=m["original_file"], state=state, sha256=m["sha256"]))
    if proof != {"plane": session["plane"], "records": records}:
        raise ValueError("Sweep, name or plane changed after the file preflight")


def capture(plan, project, out, *, demo=False):
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    if out.resolve().is_relative_to(plan.resolve().parent) or (
        project.suffix.lower() == ".eprj3"
        and out.resolve().is_relative_to(project.resolve().parent)
    ):
        raise ValueError("Use a new directory outside the inputs")
    plan_digest = digest(plan)
    p = read(plan)
    kind = "synthetic" if demo else "measurement"
    if p.get("kind") != kind:
        raise ValueError("Keep demonstrations separate from measurements")
    if not demo and (
        field(p, "instrument").lower() == "synthetic"
        or field(p, "board_id").upper().startswith("DEMO-")
    ):
        raise ValueError("Synthetic metadata is reserved for the example")
    source_hash = snapshot(project, demo=demo)
    if p.get("plane") not in ("J1", "SMA"):
        raise ValueError("Use calibrated J1 or SMA sweeps")
    base = {
        k: field(p, k)
        for k in (
            "board_id",
            "instrument",
            "fixture",
            "calibration_id",
            "posture",
            "plane",
        )
    }
    p.update(base)
    base.update(
        kind=kind, project_sha256=source_hash, ufl_mating_count=p["ufl_mating_count"]
    )
    site = p["replacement"]["site"]
    if site not in ("P1", "S1", "P2"):
        raise ValueError("Change one site")
    fitted = {
        k: field(p["replacement"], k)
        for k in ("part_number", "lot", "tolerance", "value")
    }
    p["replacement"].update(fitted)
    baseline = {"J1": "U.FL", "P1": "DNP", "S1": "0 ohm", "P2": "DNP"}
    files = []

    index = []
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)
        raw = stage / "sweeps"
        raw.mkdir()
        for n, entry in enumerate(p["sweeps"], 1):
            if not isinstance(entry, dict) or set(entry) != {"file", "state"}:
                raise ValueError(
                    "Each sweep only accepts file and state. Use separate sessions for different setups"
                )
            state = entry["state"]
            name = field(entry, "file")
            entry["file"] = name
            if not re.fullmatch(r"[^/\\:]+\.[sS]1[pP]", name) or not (
                plan.parent / name
            ).resolve().is_relative_to(plan.parent.resolve()):
                raise ValueError("Use sibling S1P files")
            src = plan.parent / name
            key = f"{n:02d}-{state}"
            if state not in ("A", "B", "A2"):
                raise ValueError("Unknown assembly state")
            dest = raw / (key + ".s1p")
            shutil.copyfile(src, dest)
            _, points = touchstone(dest)
            m = dict(
                base,
                assembly_id=state,
                assembly=baseline.copy(),
                sha256=digest(dest),
                original_file=name,
            )
            if state == "B":
                m["assembly"][site] = fitted["value"]
                m.update(fitted)
            if m["sha256"] != digest(src):
                raise ValueError("Input changed during copy")
            path = dest.with_suffix(".json")
            save(path, m)
            files.append(path)
            index.append(
                [key, state, len(points), points[0][0], points[-1][0], m["sha256"]]
            )
        validate_preflight(p, files)
        result = compare(files, stage / "comparison")
        if source_hash != project_digest(project) or digest(plan) != plan_digest:
            raise ValueError("Inputs changed during import")
        save(stage / "session.json", p)
        with (stage / "index.csv").open("w", newline="", encoding="utf-8-sig") as f:
            table = csv.writer(f)
            table.writerow(
                ["id", "state", "samples", "start_MHz", "stop_MHz", "sha256"]
            )
            table.writerows(index)
        sums = {
            f.relative_to(stage).as_posix(): digest(f)
            for f in sorted(stage.rglob("*"))
            if f.is_file()
        }
        save(stage / "checksums.json", sums)
        stage.rename(out)
    return result


def verify(folder, project):
    sums = read(folder / "checksums.json")
    session = read(folder / "session.json")
    files = []
    for i, entry in enumerate(session["sweeps"], 1):
        if entry["state"] not in ("A", "B", "A2"):
            raise ValueError("Bad state in session")
        files.append(folder / "sweeps" / f"{i:02d}-{entry['state']}.json")
    expected = {
        "comparison/report.html",
        "comparison/comparison.json",
        "index.csv",
        "session.json",
    }
    expected.update(f"sweeps/{p.stem}.{ext}" for p in files for ext in ("json", "s1p"))
    actual = {
        p.relative_to(folder).as_posix()
        for name in ("sweeps", "comparison")
        for p in (folder / name).iterdir()
    }
    if (
        any(p.suffix.lower() == ".s1p" for p in folder.iterdir())
        or actual != expected - {"session.json", "index.csv"}
        or set(sums) != expected
        or any(
            (folder / n).resolve() != folder.resolve() / n or digest(folder / n) != h
            for n, h in sums.items()
        )
    ):
        raise ValueError("Session file set or checksum changed")
    meta = read(folder / "comparison/comparison.json")
    for m, entry in zip(files, session["sweeps"]):
        stored = read(m)
        if stored["assembly_id"] == "B":
            change = session["replacement"]
            if (
                change["site"] not in ("P1", "S1", "P2")
                or stored["assembly"][change["site"]] != change["value"]
                or any(
                    stored[k] != change[k]
                    for k in ("value", "part_number", "lot", "tolerance")
                )
            ):
                raise ValueError("Recorded component differs from the plan")
        if (
            stored["original_file"] != entry["file"]
            or stored["assembly_id"] != entry["state"]
            or any(
                stored[k] != session[k]
                for k in (
                    "board_id",
                    "plane",
                    "fixture",
                    "posture",
                    "calibration_id",
                    "instrument",
                    "kind",
                    "ufl_mating_count",
                )
            )
        ):
            raise ValueError("Session does not match sweep manifests")
    validate_preflight(session, files)
    source_hash = snapshot(project, demo=session.get("kind") == "synthetic")
    if any(v["manifest"]["project_sha256"] != source_hash for v in meta["evidence"]):
        raise ValueError("Wrong project snapshot")
    with tempfile.TemporaryDirectory() as tmp:
        rebuilt = compare(files, Path(tmp) / "repeat")
        if rebuilt != meta:
            raise ValueError("Cannot reproduce the comparison")
    return meta


def demo_source(folder):
    folder.mkdir(parents=True)
    p = dict(
        board_id="DEMO-01",
        instrument="synthetic",
        kind="synthetic",
        calibration_id="DEMO",
        fixture="model",
        posture="fixed",
        plane="SMA",
        ufl_mating_count=1,
        replacement=dict(
            site="S1",
            part_number="demo",
            value="1.5 pF",
            tolerance="0.1 pF",
            lot="demo",
        ),
        sweeps=[],
    )
    for i, state in enumerate(("A", "A", "B", "B", "A2", "A2")):
        name = f"trial-{i + 1}.s1p"
        p["sweeps"].append(dict(state=state, file=name))
        rows = ["! SYNTHETIC DEMO", "# MHz S RI R 50"]
        for freq in range(2300, 2601):
            g = complex(
                (0.18 if state == "B" else 0.42) + 0.001 * i, (freq - 2441) * 0.0018
            )
            rows.append(f"{freq} {g.real:.8f} {g.imag:.8f}")
        (folder / name).write_text("\n".join(rows) + "\n", encoding="utf8")
    save(folder / "session.json", p)
    return folder / "session.json"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--plan", type=Path)
    mode.add_argument("--verify", action="store_true")
    ap.add_argument("--project", type=Path)
    a = ap.parse_args()
    if a.verify and not a.project:
        ap.error("Provide the original --project snapshot")
    with outcome(None if a.verify else a.out):
        try:
            if a.demo:
                project = a.project or (
                    Path(__file__).resolve().parents[1] / "assets/session-example.json"
                )
                with tempfile.TemporaryDirectory() as td:
                    r = capture(
                        demo_source(Path(td) / "demo"), project, a.out, demo=True
                    )
            elif a.verify:
                r = verify(a.out, a.project)
            else:
                if not a.project:
                    raise ValueError("Missing --project")
                r = capture(a.plan, a.project, a.out)
            print(r["kind"], r["state"])
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OSError,
            ArithmeticError,
        ) as exc:
            ap.error(str(exc))
