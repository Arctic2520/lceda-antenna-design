"""Apply a reviewed copper delta to a new local project and verify it with EDA."""

import hashlib
import json
import os
import shutil
import stat
import time
import uuid
from pathlib import Path

from antenna import save
from draw import cli, overlap, verify
from pcb_source import Board, EDGES, mil, rotate_box, equal, supported_version


def snapshot(root):
    files = {}

    def check(p):
        attrs = p.lstat()
        if (
            p.is_symlink()
            or getattr(attrs, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("工程目录不能含符号链接或目录联接。")

    def fail(error):
        raise error

    for folder, dirs, names in os.walk(root, onerror=fail):
        base = Path(folder)
        check(base)
        for name in dirs + names:
            f = base / name
            check(f)
            if name in names:
                if not f.is_file():
                    raise ValueError("发现特殊文件。")
                with f.open("rb") as stream:
                    files[f.relative_to(root).as_posix()] = hashlib.file_digest(
                        stream, "sha256"
                    ).hexdigest()
    return files


def fingerprint(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def pad(num, x, y, d):
    return dict(
        partitionId="",
        groupId=0,
        netName="GND",
        layerId=1,
        num=num,
        centerX=mil(x),
        centerY=mil(-y),
        padAngle=0,
        hole=None,
        defaultPad={"padType": "ELLIPSE", "width": mil(d), "height": mil(d)},
        specialPad=[],
        padOffsetX=0,
        padOffsetY=0,
        relativeAngle=None,
        plated=False,
        padType="NORMAL",
        topSolderExpansion=None,
        bottomSolderExpansion=None,
        topPasteExpansion=None,
        bottomPasteExpansion=None,
        locked=False,
        zIndex=-1,
        connectMode=None,
        spokeSpace=None,
        spokeWidth=None,
        spokeAngle=None,
        unusedInnerLayers=[],
        padLen=0,
        propagationDelay=0,
        attrsMap={},
    )


def proposed(board, plan, g):
    """Exact primitives used by both the preview and writer, before assigning IDs."""
    i = EDGES.index(plan["edge"])
    w, h = board.dimensions(i)

    def world(box):
        x, y, a, b = rotate_box(box, w, h, (-i) % 4)
        return x + board.x, y + board.y, a, b

    if g["board_mm"] != [w, h] or g["topology"] not in ("ifa", "mifa"):
        raise ValueError("仿真尺寸或结构与工程不符。")
    records = []

    def new(kind, data):
        records.append([kind, data])

    for layer, net, *box in overlap(g["fills"])[1:]:
        if layer != 1 or net != "GND":
            raise ValueError("仅支持顶层倒 F 结构。")
        x, y, a, b = world(box)
        new(
            "FILL",
            dict(
                partitionId="",
                groupId=0,
                netName="GND",
                layerId=1,
                width=0.2,
                fillStyle="SOLID",
                path=[["R", mil(x), mil(-y), mil(a), mil(b), 0, 0]],
                locked=False,
                zIndex=-1,
                isBridgingCopper=False,
                networkList=[],
                preNet="",
                refs=[None],
                specialColor=None,
            ),
        )
    if not plan["reuse_pads"]:
        nums = {v.get("num") for m, v, _ in board.raw.values() if m["type"] == "PAD"}
        for n, (_, _, x, y, d) in enumerate(g["pads"], 1):
            X, Y, _, _ = world([x, y, 0, 0])
            num = f"ANT{n}"
            if num in nums:
                raise ValueError("测试焊盘编号已占用。")
            new("PAD", pad(num, X, Y, d))
    return records


def patch(board, plan, g, target):
    added = []
    lines = [s for key, (_, _, s) in board.raw.items() if key not in plan["remove"]]
    ticket = max(m.get("ticket", 0) for m, _, _ in board.raw.values())

    for kind, data in proposed(board, plan, g):
        key = uuid.uuid4().hex[:16]
        added.append(key)
        meta = dict(type=kind, id=key, ticket=ticket + len(added))
        lines.append(
            "||".join(
                json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                for v in [meta, data]
            )
        )

    target.write_text("|\n".join(lines), encoding="utf8", newline="\n")
    return added


def _read_once(board):
    opened = cli("open", "--path", board.project, "--headless", "true")
    sid = opened["sessionId"]
    try:
        if not opened.get("path") or Path(opened["path"]).resolve() != board.project:
            raise RuntimeError("工程路径不符。")
        data = cli(
            "invoke",
            "--session",
            sid,
            "--code-file",
            Path(__file__).with_name("draw.js").resolve(),
            "--args",
            json.dumps(dict(id=board.pid, write=False, geometry={}, inspectOnly=True)),
            "--timeout",
            100000,
        )
    finally:
        cli("session", "close", "--session", sid, "--destroy")
    data.pop("gerber", None)
    return data


def readback(board):
    """Retry only an empty editor list, in a fresh read-only session on identical files."""
    if not cli("format", "validate", "--file", board.pcb)["ok"]:
        raise ValueError("副本格式校验失败。")
    original = snapshot(board.project.parent)
    for attempt in (1, 2):
        try:
            data = _read_once(board)
        except RuntimeError as exc:
            error = exc.args[0] if len(exc.args) == 1 else None
            if (
                attempt != 1
                or not isinstance(error, dict)
                or error.get("code") != "EXECUTION_ERROR"
                or error.get("message") != "Missing expected PCB []"
            ):
                raise
            time.sleep(0.6)
            if snapshot(board.project.parent) != original:
                raise ValueError("副本内容已变化，停止重新打开。") from exc
        else:
            data["readback_attempts"] = attempt
            data["empty_board_lists"] = attempt - 1
            return data


def verify_readback(board, data):
    g = dict(board_mm=[board.w, board.h], fills=[], lines=[], pads=[])
    for k, (layer, net, x, y, w, h) in board.copper.items():
        meta, r, _ = board.raw[k]
        if meta["type"] == "FILL":
            g["fills"].append([layer, net, x, y, w, h])
        elif meta["type"] == "PAD":
            g["pads"].append([layer, net, x + w / 2, y + h / 2, w])
        elif meta["type"] == "LINE":
            g["lines"].append(
                [
                    net,
                    layer,
                    r["startX"] * 0.0254 - board.x,
                    -r["startY"] * 0.0254 - board.y,
                    r["endX"] * 0.0254 - board.x,
                    -r["endY"] * 0.0254 - board.y,
                    r["width"] * 0.0254,
                ]
            )
        else:
            raise ValueError("无法核对图元。")
    import copy

    a = copy.deepcopy(data)
    for item in a["outlines"] + [v[2] for v in a["fills"]]:
        item[1] -= mil(board.x)
        item[2] += mil(board.y)
    for item in a["pads"] + a["lines"]:
        for j in [2, 4] if len(item) == 7 else [2]:
            item[j] -= mil(board.x)
            item[j + 1] += mil(board.y)
    verify(g, a)
    if data["pass"] is not True:
        raise ValueError("副本 DRC 未通过，请查看 readback.json。")


def confirm_geometry(board, plan, g, added):
    items = board.local(EDGES.index(plan["edge"]))
    fills = overlap(g["fills"])
    if not equal(items[plan["ground"]], fills[0]):
        raise ValueError("原参考地与仿真不符。")
    expected = list(fills[1:])
    for layer, net, x, y, d in g["pads"]:
        expected.append([layer, net, x - d / 2, y - d / 2, d, d])
    for key, shape in zip(added + plan["reuse_pads"], expected, strict=True):
        if not equal(items[key], shape):
            raise ValueError("副本铜形或测试端子与仿真不一致。")


def apply(board, plan, g, out, before):
    if not supported_version(board.format_version) or board.blockers:
        raise ValueError("Missing PCB format version")
    origin = board.project.parent
    if out.resolve().is_relative_to(origin) or snapshot(origin) != before:
        raise ValueError("原工程发生变化，或输出位于原目录中。")
    stage = out / "unverified"
    shutil.copytree(origin, stage, symlinks=True)
    if snapshot(stage) != before:
        raise ValueError("工程复制不完整。")
    pcb_key = board.pcb.relative_to(origin).as_posix()
    added = patch(board, plan, g, stage / pcb_key)
    result = Board(stage / board.project.name)
    confirm_geometry(result, plan, g, added)
    data = readback(result)
    save(out / "readback.json", data)
    after = Board(result.project)
    if after.blockers or after.raw != result.raw:
        raise ValueError("重开时发生意外改写。")
    verify_readback(after, data)
    removed = set(plan["remove"])
    if (
        set(board.raw) - set(after.raw) != removed
        or set(after.raw) - set(board.raw) != set(added)
        or any(board.raw[k] != after.raw[k] for k in set(board.raw) - removed)
    ):
        raise ValueError("副本包含计划外图元变化。")
    if snapshot(origin) != before:
        raise ValueError("源工程已变化，结果不可用。")
    updated = snapshot(stage)
    if {
        k for k in before.keys() | updated.keys() if before.get(k) != updated.get(k)
    } != {pcb_key}:
        raise ValueError("副本包含计划外文件变化。")
    changes = dict(
        added=added,
        removed=sorted(removed),
        preserved_records=len(board.raw) - len(removed),
        preserved_copper=len(board.copper) - len(removed),
        preserved_lines=sum(m["type"] == "LINE" for m, _, _ in board.raw.values()),
        source_before=fingerprint(before),
        source_after=fingerprint(snapshot(origin)),
        pcb_before=before[pcb_key],
        pcb_after=updated[pcb_key],
        drc=True,
    )
    # Windows can keep a handle to the folder briefly after closing the session.
    final = out / "project"
    for attempt in range(10):
        try:
            stage.rename(final)
            break
        except PermissionError:
            time.sleep(0.35)
    else:
        delivery = out / "delivery"
        shutil.copytree(stage, delivery, symlinks=True)
        if snapshot(delivery) != updated:
            raise ValueError("无法交付完整副本。")
        delivery.rename(final)
    if snapshot(final) != updated or snapshot(origin) != before:
        raise ValueError("交付时文件发生变化，请重新核对。")
    save(out / "diff.json", changes)
    return changes
