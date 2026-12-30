"""Check the installed resources against a local checkout and an optional release ZIP."""

from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import re
import stat
from zipfile import ZipFile

from setup_windows import SKILL_FILES, SKILL_FOLDERS


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


class PackageError(ValueError):
    """Safe error detail with no local paths, identifiers or imported strings."""


def stream_hash(stream):
    h = sha256()
    for part in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(part)
    return h.hexdigest()


def identity(path):
    with path.open("rb") as stream:
        return stream_hash(stream)


def manifest(root):
    """Only the self-contained Skill. No working directories or local test output."""

    def walk(name):
        path = root / name
        if linked(path):
            raise PackageError("安装资源包含链接，请从同一版源码重新解压。")
        if path.is_dir():
            for p in sorted(path.iterdir()):
                if p.name != "__pycache__" and p.suffix not in (".pyc", ".pyo"):
                    yield from walk(name / p.name)
        elif path.is_file():
            yield (name.as_posix(), identity(path))
        else:
            raise PackageError("安装资源缺失，或包含非常规文件。")

    return dict(
        item for name in (*SKILL_FILES, *SKILL_FOLDERS) for item in walk(Path(name))
    )


def fingerprint(files):
    return sha256(
        "".join(f"{files[k]}  {k}\n" for k in sorted(files)).encode("utf8")
    ).hexdigest()


def expected_digest(archive, checksums):
    if (
        linked(checksums)
        or not checksums.is_file()
        or not 0 < checksums.stat().st_size <= 131072
    ):
        raise PackageError("找不到可用的 SHA256SUMS.txt 校验表。")
    digests = {}
    for line in checksums.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *]([^/\\:\x00-\x1f]+)", line)
        if not match or match[2].casefold() in digests:
            raise PackageError("校验表格式有误，或文件名重复。")
        digests[match[2].casefold()] = match[1].lower()
    if archive.name.casefold() not in digests:
        raise PackageError("校验表中没有对应的 ZIP 文件名。")
    return digests[archive.name.casefold()]


def validate_package(archive, checksums, local):
    """Read ZIP entries as bytes. Never run code or extract paths from the supplied ZIP."""
    if (
        linked(archive)
        or not archive.is_file()
        or not 0 < archive.stat().st_size <= 64 * 1024 * 1024
    ):
        raise PackageError("请选择本机的完整源码 ZIP，大小上限为 64 MiB。")
    expected = expected_digest(archive, checksums)
    with archive.open("rb") as stream:
        mark = os.fstat(stream.fileno())
        if stream_hash(stream) != expected:
            raise PackageError("源码 ZIP 的 SHA-256 与校验表不符。")
        stream.seek(0)
        with ZipFile(stream) as bundle:
            infos = bundle.infolist()
            if len(infos) > 4000 or sum(i.file_size for i in infos) > 128 * 1024 * 1024:
                raise PackageError("源码 ZIP 的条目数或解压大小超过上限。")
            found = {}
            seen = set()
            for info in infos:
                raw = info.filename
                part = PurePosixPath(raw)
                key = part.as_posix().casefold()
                if (
                    info.orig_filename != raw
                    or part.is_absolute()
                    or not part.parts
                    or part.parts[0] != "lceda-antenna-design"
                    or ".." in part.parts
                    or any(x.endswith((" ", ".")) for x in part.parts)
                    or raw.endswith("//")
                    or (len(part.parts) == 1 and not info.is_dir())
                    or raw.rstrip("/") != part.as_posix()
                    or re.search(r"[\\:\x00-\x1f]", raw)
                    or key in seen
                    or stat.S_ISLNK(info.external_attr >> 16)
                    or (info.flag_bits & 1)
                ):
                    raise PackageError("源码 ZIP 内含不规范、重复或不安全的路径。")
                seen.add(key)
                if info.is_dir():
                    continue
                name = part.relative_to("lceda-antenna-design").as_posix()
                data = bundle.read(info)
                if name in SKILL_FILES or name.split("/")[0] in SKILL_FOLDERS:
                    found[name] = sha256(data).hexdigest()
            commit = bundle.comment.decode("ascii", "ignore")
        if not os.path.samestat(mark, archive.stat()) or identity(archive) != expected:
            raise PackageError("检查期间源码 ZIP 发生变化。")
    if local != found:
        raise PackageError("安装资源和源码 ZIP 中的文件不一致。")
    return dict(
        sha256=expected,
        files=len(found),
        commit=commit if re.fullmatch(r"[a-f0-9]{40}", commit) else None,
    )
