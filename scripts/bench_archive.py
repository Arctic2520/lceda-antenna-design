"""Portable RevB originals. Keep private bytes out of the shareable report."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import stat
import tempfile
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from bench_input import EVIDENCE, LOADS, MAX_IMAGE, MAX_SWEEP, record
from bench_decision import SLOTS

NAME = "RevB-local-raw.zip"
MAX_ARCHIVE = 65 * 1024**2
PHOTO = re.compile(r"(assembly|calibration)\.(png|jpe?g)", re.I | re.ASCII)


def limit(name):
    if name == EVIDENCE:
        return 128 * 1024
    if PHOTO.fullmatch(name):
        return MAX_IMAGE
    if name.lower() in {k.lower() + ".s1p" for k in (*SLOTS, *LOADS)}:
        return MAX_SWEEP
    raise ValueError("Unexpected archive entry. Supply the flat original RevB export")


def _verified(path, mark, maximum):
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= maximum
    ):
        raise ValueError("The original file is missing or outside the size limit")
    data = path.read_bytes()
    if len(data) > maximum or sha256(data).hexdigest() != mark:
        raise ValueError("Source file changed before local export")
    return data


def _put(z, name, data):
    item = ZipInfo(name)
    item.external_attr = 0o100600 << 16
    z.writestr(item, data, compress_type=ZIP_STORED)


def archive(output, data, folder=None, ledger=None):
    """Serialize the exact inputs bound to this decision. Never copy an entire directory."""
    if data.decision["source"] == "synthetic":
        raise ValueError("Keep synthetic reports separate from private originals")
    doc = record(data)
    with ZipFile(output, "x", compression=ZIP_STORED) as z:
        for raw, slots, base in (
            (data.board, SLOTS, ledger / "sweeps" if ledger else folder),
            (data.load, LOADS, folder),
        ):
            if not raw:
                continue
            for slot, row in zip(slots, raw.summary["sweeps"]):
                name = slot + ".s1p"
                if base is None or Path(row["file"]).name != row["file"]:
                    raise ValueError("Original export unavailable")
                _put(
                    z,
                    name,
                    _verified(base / row["file"], doc["digests"][slot], limit(name)),
                )
        for role, mark in doc["facts"].get("support", {}).items():
            options = [
                p
                for p in folder.iterdir()
                if PHOTO.fullmatch(p.name) and p.stem.lower() == role
            ]
            if len(options) != 1:
                raise ValueError("Missing or duplicate support image")
            original = options[0]
            _put(z, original.name.lower(), _verified(original, mark, MAX_IMAGE))
        _put(
            z,
            EVIDENCE,
            (
                json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            ).encode("utf8"),
        )


@contextmanager
def unpack(folder):
    """Read only the flat, uncompressed ZIP32 subset emitted by this tool and the viewer."""
    if folder is None or folder.is_dir() or folder.suffix.lower() != ".zip":
        yield folder
        return
    if (
        folder.is_symlink()
        or not folder.is_file()
        or not 0 < folder.stat().st_size <= MAX_ARCHIVE
    ):
        raise ValueError("Select the original RevB ZIP, at most 65 MiB")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        try:
            with ZipFile(folder, "r") as z:
                if not 3 <= len(z.infolist()) <= 11:
                    raise ValueError(
                        "Expected 2–8 sweeps, the record, and up to two images"
                    )
                names = set()
                for item in z.infolist():
                    name = item.filename
                    maximum = limit(name)
                    if (
                        item.orig_filename != name
                        or name.lower() in names
                        or item.flag_bits & 1
                        or item.compress_type != ZIP_STORED
                        or item.file_size != item.compress_size
                        or not 0 < item.file_size <= maximum
                        or stat.S_ISLNK(item.external_attr >> 16)
                    ):
                        raise ValueError("Invalid entry in the original RevB archive")
                    names.add(name.lower())
                    raw = z.read(item)
                    if len(raw) != item.file_size:
                        raise ValueError("Truncated RevB file")
                    with (root / name).open("xb") as f:
                        f.write(raw)
                if EVIDENCE not in names:
                    raise ValueError("Missing acquisition record")
        except (BadZipFile, NotImplementedError, RuntimeError, EOFError) as exc:
            raise ValueError("Invalid RevB archive") from exc
        yield root
