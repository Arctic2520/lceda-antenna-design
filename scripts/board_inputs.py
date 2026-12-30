"""Bounded, read-only JLCEDA Pro imports for the product-board review."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import stat
import zipfile

from product import documents

MAX_BYTES = 160_000_000
MAX_FILES = 2048
MAX_ROWS = 350_000


def require(test, reason):
    if not test:
        raise ValueError(reason)


def number(n):
    require(
        type(n) in (int, float) and math.isfinite(n) and abs(n) <= 1e8,
        "invalid_coordinate",
    )
    return float(n)


def text(s):
    return (
        str(s).strip() if isinstance(s, (str, int)) and not isinstance(s, bool) else ""
    )


def unlinked(path):
    p = Path(path).absolute()
    for item in (*p.parents, p):
        require(
            not item.is_symlink() and not getattr(item, "is_junction", lambda: False)(),
            "linked_path",
        )
    return p.resolve(strict=True)


def _files(file):
    file = unlinked(file)
    suffix = file.suffix.lower()
    require(
        file.is_file() and suffix in (".eprj3", ".epro2"), "expected_eprj3_or_epro2"
    )
    yield file
    if suffix == ".eprj3":
        for name in ("pcb", "sch"):
            folder = file.parent / name
            if folder.is_symlink() or folder.exists():
                unlinked(folder)
                require(folder.is_dir(), "invalid_project_folder")
                queue = [folder]
                count = 0
                while queue:
                    current = queue.pop()
                    for path in sorted(current.iterdir()):
                        count += 1
                        require(count <= MAX_FILES * 4, "project_too_large")
                        unlinked(path)
                        if path.is_dir():
                            queue.append(path)
                        elif path.suffix.lower() in (".epcb2", ".esch2", ".ecfg"):
                            require(path.is_file(), "invalid_project_file")
                            yield path


def snapshot(file):
    """Hash relative names, sizes and the exact bytes parsed, including sheet config."""
    file = unlinked(file)
    records = {}
    size = 0
    h = hashlib.sha256()
    for path in _files(file):
        name = path.relative_to(file.parent).as_posix()
        size += path.stat().st_size
        require(size <= MAX_BYTES and len(records) < MAX_FILES, "project_too_large")
        with path.open("rb") as f:
            b = f.read(min(path.stat().st_size, MAX_BYTES) + 1)
        require(
            len(b) == path.stat().st_size and len(b) <= MAX_BYTES, "project_changed"
        )
        h.update(
            json.dumps(
                [name, len(b), hashlib.sha256(b).hexdigest()], ensure_ascii=False
            ).encode("utf8")
        )
        records[name] = b
    return h.hexdigest(), records


def _archive(raw):
    import io

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members = z.infolist()
        require(
            len(members) <= MAX_FILES
            and sum(f.file_size for f in members) <= MAX_BYTES,
            "archive_too_large",
        )
        seen = set()
        for f in members:
            name = f.filename
            require(
                name
                and not name.startswith("/")
                and "\\" not in name
                and ":" not in name
                and ".." not in PurePosixPath(name).parts
                and not stat.S_ISLNK(f.external_attr >> 16)
                and not f.flag_bits & 1
                and name.casefold() not in seen,
                "invalid_archive_member",
            )
            seen.add(name.casefold())
            if name.lower().endswith((".epru", ".epcb2", ".esch2")):
                yield name, z.read(f)


def meta(rows):
    return next((r for k, _, r in rows if k == "META"), {})


def attributes(rows):
    attrs = {}
    for k, i, r in rows:
        if k != "ATTR":
            continue
        part = attrs.setdefault(text(r.get("parentId")), {})
        key = r.get("key")
        val = r.get("value")
        if key in (
            "Pin Number",
            "Pin Name",
            "Global Net Name",
            "Unique ID",
            "Device",
            "Symbol",
            "Designator",
            "Footprint",
            "Manufacturer Part",
        ):
            require(key not in part or val == part[key], "conflicting_attributes")
        part[key] = val
    return attrs


def record_id(i, kind):
    a = json.loads(i)
    require(isinstance(a, list) and len(a) >= 2 and a[0] == kind, "invalid_compound_id")
    return a[1:]


@dataclass
class Board:
    uid: str
    title: str
    version: str
    rows: list
    pages: list
    symbols: dict
    devices: dict
    footprints: dict
    notes: list
    synthetic: bool


def _match(profile, group, uid, name, observed, notes):
    if not profile:
        return observed
    tree = profile.get(group, {})
    record = tree.get(uid, {})
    if not record or record.get("uuid", uid) != uid or record.get(name) != observed:
        notes.append("project_index_conflict")
    return observed


def parse(file, files):
    """Associate by board and schematic UUIDs. Never pair by title or file order."""
    profile = {}
    if file.suffix.lower() == ".eprj3":
        info = json.loads(files[file.name].decode("utf-8-sig"))
        require(
            isinstance(info, dict)
            and isinstance(info.get("profile"), dict)
            and info["profile"],
            "project_index_missing",
        )
        profile = info["profile"]
        parts = (
            (k, b) for k, b in files.items() if k.lower().endswith((".epcb2", ".esch2"))
        )
    else:
        parts = _archive(files[file.name])
    libs = {k: {} for k in ("SYMBOL", "DEVICE", "FOOTPRINT")}
    trees = {k: {} for k in ("PCB", "SCH", "SCH_PAGE", "BOARD")}
    total = 0
    for _, buf in parts:
        for d, rs in documents(buf.decode("utf-8-sig")):
            total += len(rs)
            require(total <= MAX_ROWS, "project_too_large")
            kind = d.get("docType")
            uid = text(d.get("uuid"))
            if kind in libs:
                require(uid, "missing_library_id")
                prev = libs[kind].get(uid)
                if prev is not None:
                    # A folder project can embed identical libraries in both documents.
                    require(prev == rs, "conflicting_library")
                libs[kind][uid] = rs
            if kind in trees:
                require(uid and uid not in trees[kind], "duplicate_document")
                trees[kind][uid] = (d, rs, meta(rs))
    require(trees["PCB"] and len(trees["PCB"]) <= 32, "pcb_not_found_or_too_many")
    for board_id, (d, rows, m) in trees["PCB"].items():
        notes = []
        defined = _match(profile, "pcbs", board_id, "board", m.get("board"), notes)
        if not defined or defined not in (
            profile.get("boards", {}) if profile else trees["BOARD"]
        ):
            notes.append("board_id_missing")
        if profile:
            schemes = {
                i
                for i, r in profile.get("schematics", {}).items()
                if r.get("board") == defined and defined
            }
        else:
            schemes = {
                i
                for i, (_, _, s) in trees["SCH"].items()
                if s.get("board") == defined and defined
            }
        pages = []
        for uid, (header, items, sm) in trees["SCH_PAGE"].items():
            scheme = sm.get("schematic")
            if scheme not in schemes:
                continue
            _match(profile, "sheets", uid, "schematic_uuid", scheme, notes)
            pages.append((uid, text(sm.get("title")) or uid, items))
        if profile:
            expected = {
                uid
                for uid, r in profile.get("sheets", {}).items()
                if r.get("schematic_uuid") in schemes
            }
            if expected != {uid for uid, _, _ in pages}:
                notes.append("missing_project_sheet")
        if not pages:
            notes.append("schematic_missing")
        if profile and set(profile.get("pcbs", {})) != set(trees["PCB"]):
            notes.append("project_index_conflict")
        version = text(d.get("editVersion"))
        if not version.startswith(("3.2.", "4.1.")):
            notes.append("version_unverified")
        yield Board(
            board_id,
            text(m.get("title")) or "PCB",
            version,
            rows,
            pages,
            libs["SYMBOL"],
            libs["DEVICE"],
            libs["FOOTPRINT"],
            sorted(set(notes)),
            m.get("synthetic") is True,
        )


def device(attrs, devices):
    row = meta(devices.get(attrs.get("Device"), []))
    props = row.get("attributes") or {}
    return text(
        attrs.get("Manufacturer Part")
        or attrs.get("Model")
        or props.get("Manufacturer Part")
        or row.get("title")
        or attrs.get("Value")
    )


def pcb_parts(board):
    a = attributes(board.rows)
    nets = {}
    for k, i, r in board.rows:
        if k != "PAD_NET":
            continue
        owner, pin, *_ = record_id(i, k)
        n = text(r.get("padNet"))
        if not n:
            continue
        mapping = nets.setdefault(text(owner), {})
        key = text(pin)
        require(key and mapping.setdefault(key, n) == n, "ambiguous_pad_net")
    parts = {}
    for k, i, r in board.rows:
        if k != "COMPONENT":
            continue
        i = text(i)
        at = a.get(i, {})
        ref = text(at.get("Designator")) or "@" + i
        require(ref not in parts, "duplicate_pcb_designator")
        fp = at.get("Footprint")
        foot = board.footprints.get(fp, [])
        pads = [(text(pid), p) for kind, pid, p in foot if kind == "PAD"]
        part = dict(
            ref=ref,
            id=i,
            model=device(at, board.devices),
            package=text(meta(foot).get("title")),
            uid=text((r.get("attrs") or {}).get("Unique ID") or at.get("Unique ID")),
            device=text(at.get("Device")),
            footprint=text(fp),
            pins=nets.get(i, {}),
            position=r,
            pads=pads,
        )
        parts[ref] = part
    keys = [p["uid"] for p in parts.values() if p["uid"]]
    if len(keys) != len(set(keys)):
        board.notes.append("duplicate_instance_id")
    if set(nets) - {p["id"] for p in parts.values()}:
        board.notes.append("orphan_pad_net")
    return parts
