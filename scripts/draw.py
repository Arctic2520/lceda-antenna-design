"""Create an independent .eprj3 antenna coupon, reopen, verify and export."""

import argparse
import base64
import io
import json
import os
import shutil
import subprocess
import time
import uuid
import zipfile
from pathlib import Path

from antenna import save, verified_case


def cli(*args):
    exe = (
        os.getenv("LCEDA_CLI")
        or shutil.which("lceda-pro")
        or shutil.which("easyeda-pro")
    )
    if not exe:
        raise FileNotFoundError("Set LCEDA_CLI to the Pro executable")
    run = subprocess.run(
        [exe, *map(str, args)],
        capture_output=True,
        timeout=150,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        data = json.loads(run.stdout.decode("utf8").strip())
    except ValueError:
        raise RuntimeError(run.stderr[:500], run.stdout[:500])
    if not data["ok"]:
        raise RuntimeError(data.get("error"))
    return data["value"]


def blank(dest):
    dest.mkdir(parents=True)
    name = "Antenna"
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    ts = int(time.time() * 1000)
    bid, pid, cid = [uuid.uuid4().hex[:16] for _ in range(3)]
    profile = {
        k: {}
        for k in "schematics sheets panels blockSymbols simSchematics simulations".split()
    }
    profile.update(
        boards={bid: dict(uuid=bid, title="Board1", zIndex=1)},
        pcbs={
            pid: dict(
                uuid=pid,
                title="PCB1",
                board=bid,
                parent_uuid="",
                source="",
                version=str(ts),
                updateTime=ts,
            )
        },
        owner=dict(uuid=""),
    )
    project = dest / (name + ".eprj3")
    save(
        project,
        dict(
            name=name,
            format="folder",
            profile=profile,
            created_at=now,
            updated_at=now,
            owner_uuid="",
            creator_uuid="",
            modifier_uuid="",
            content="Geometry only - verify feed, stackup and matching",
            archive=False,
            cbb_project=0,
            thumb="",
            ticket=1,
            g_ticket=1,
            boards=[],
            block_symbol_attrs_groups={},
            default_sheet=pid,
            branch_uuid="",
            pcb_count=1,
            config=dict(defaultSheet=pid),
        ),
    )
    pcb = dest / "pcb/PCB1.epcb2"
    pcb.parent.mkdir()
    header = dict(
        docType="PCB",
        client=cid,
        uuid=pid,
        updateTime=ts,
        version=str(ts),
        editVersion="4.1.128",
        user={},
    )
    meta = dict(title="PCB1", parent="", source="", board=bid, zIndex=None)
    pcb.write_text(
        '{"type":"DOCHEAD"}||'
        + json.dumps(header)
        + '|\n{"type":"META","ticket":4,"id":"META"}||'
        + json.dumps(meta)
        + "|\n",
        encoding="utf8",
    )
    return pid, project, pcb


def verify(g, a):
    def compare(expected, actual):
        def match(u, v):
            return len(u) == len(v) and all(
                x == y if isinstance(x, str) else abs(x - y) < 0.003
                for x, y in zip(u, v)
            )

        left = list(expected)
        for row in actual:
            for i, test in enumerate(left):
                if match(test, row):
                    left.pop(i)
                    break
            else:
                raise ValueError("Unexpected readback", row)
        if left:
            raise ValueError("Missing readback", left[:2])

    compare(
        g["pads"],
        [
            [k, n, x * 0.0254, -y * 0.0254, *[v * 0.0254 for v in sizes]]
            for k, n, x, y, *sizes in a["pads"]
        ],
    )

    if g.get("legend"):
        compare(
            [
                [layer, x, y, label, int(layer == 4)]
                for layer, x, y, label in g["legend"]
            ],
            [
                [layer, x * 0.0254, -y * 0.0254, label, int(mirror)]
                for layer, x, y, label, mirror in a["legend"]
            ],
        )

    def rect(v):
        if v[0] != "R" or any(v[5:]):
            raise ValueError("Unexpected rectangle", v)
        return [v[1] * 0.0254, -v[2] * 0.0254, v[3] * 0.0254, v[4] * 0.0254]

    compare([[0, 0, *g["board_mm"]]], [rect(o) for o in a["outlines"]])
    compare(g.get("fills", []), [[k, n, *rect(v)] for k, n, v in a["fills"]])
    compare(
        g.get("vias", []),
        [
            [n, x * 0.0254, -y * 0.0254, h * 0.0254, d * 0.0254]
            for n, x, y, h, d in a["vias"]
        ],
    )

    def norm(n, k, x, y, u, v, w):
        return [
            n,
            k,
            *sum(sorted([[round(x, 4), round(y, 4)], [round(u, 4), round(v, 4)]]), []),
            w,
        ]

    compare(
        [norm(*q) for q in g.get("lines", [])],
        [
            norm(n, k, x * 0.0254, -y * 0.0254, u * 0.0254, -v * 0.0254, w * 0.0254)
            for n, k, x, y, u, v, w in a["lines"]
        ],
    )


def overlap(fills):
    """Extend a shared edge only inside its neighbour to survive mil rounding."""
    out = []
    for layer, net, x, y, w, h in fills:
        left = right = down = 0.0
        for k, n, a, b, u, v in fills:
            if k != layer or n != net:
                continue
            if b <= y + 1e-7 and b + v >= y + h - 1e-7:
                if abs(a + u - x) < 1e-7:
                    left = min(0.03, u / 3)
                if abs(x + w - a) < 1e-7:
                    right = min(0.03, u / 3)
            if a <= x + 1e-7 and a + u >= x + w - 1e-7 and abs(y + h - b) < 1e-7:
                down = min(0.03, v / 3)
        out.append([layer, net, x - left, y, w + left + right, h + down])
    return out


def draw(src, dest):
    src, params, g, _ = verified_case(src)
    if params.get("existing_copper"):
        raise ValueError("此模型含已有走线，请用 project.py 在工程副本中生成。")
    write_new(dest, params, g)


def write_new(dest, params, g):
    """Create an independent board, including the routed integration fixture."""
    if dest.exists():
        raise FileExistsError(dest)
    if not g.get("lines") and not g.get("fills"):
        raise ValueError("Empty geometry")
    if "topology" in g:
        g["fills"] = overlap(g["fills"])
    if "pads" in g:
        if len(g["pads"]) != 2 and params.get("fixture") not in ("routed", "coupon"):
            raise ValueError("Two terminals required")
    elif "port_mm" in g:
        g["pads"] = [[1, "ANT", *g["port_mm"], 1.0], [2, "GND", *g["port_mm"], 1.0]]
    else:
        a, b = g["lines"][0], g["lines"][-1]
        g["pads"] = [[a[1], a[0], a[2], a[3], a[-1]], [b[1], b[0], b[4], b[5], b[-1]]]
    if len(json.dumps(g)) > 18000:
        raise ValueError("Use code-file for large geometry")
    status = cli("doctor")
    if status.get("connected") and not status.get("versionMatch"):
        raise RuntimeError(status)
    mode = cli("mode", "query")
    if mode["mode"] not in {"ONLINE", "OFFLINE", "HALF_OFFLINE"}:
        raise RuntimeError("Unsupported EDA mode")
    pid, pr, pcb = blank(dest / "project")
    save(dest / "input.json", params)
    save(dest / "geometry.json", g)
    pre = cli("format", "validate", "--file", pcb)
    if not pre["ok"]:
        raise ValueError(pre)
    size = pcb.stat().st_size
    for write in [True, False]:
        opened = cli("open", "--path", pr, "--headless", "true")
        sid = opened["sessionId"]
        try:
            if not opened.get("path") or Path(opened["path"]).resolve() != pr.resolve():
                raise RuntimeError("Unexpected project path. Refusing to edit.")
            args = json.dumps(
                dict(id=pid, geometry=g, write=write), separators=(",", ":")
            )
            a = cli(
                "invoke",
                "--session",
                sid,
                "--code-file",
                Path(__file__).with_name("draw.js").resolve(),
                "--args",
                args,
                "--timeout",
                100000,
            )
            if write:
                for _ in range(100):
                    if pcb.stat().st_size > size:
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Save not persisted")
        finally:
            cli("session", "close", "--session", sid, "--destroy")
        if write:
            # JLCEDA 4.1.128 writes four optional UI defaults that its validator requires.
            records = pcb.read_text(encoding="utf8").splitlines()
            for i, line in enumerate(records):
                head, body = line.split("||", 1)
                kind = json.loads(head)["type"]
                if kind not in ("PREFERENCE", "PRIMITIVE") or body == "|":
                    continue
                value = json.loads(body.removesuffix("|"))
                key, default = (
                    ("display", True)
                    if kind == "PRIMITIVE"
                    else ("preferenceConfig", "")
                )
                if key not in value:
                    value[key] = default
                    records[i] = (
                        head
                        + "||"
                        + json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                        + "|"
                    )
            pcb.write_text("\n".join(records), encoding="utf8", newline="\n")
            checked = cli("format", "validate", "--file", pcb)
            if not checked["ok"]:
                raise ValueError(checked)
    z = a.pop("gerber", None)
    save(dest / "readback.json", a)
    verify(g, a)
    if a["pass"] is not True or not z:
        raise ValueError("Check DRC in readback.json")
    post = cli("format", "validate", "--file", pcb)
    if not post["ok"]:
        raise ValueError(post)
    archive = dest / "geometry-only.zip"
    data = base64.b64decode(z, validate=True)
    with zipfile.ZipFile(io.BytesIO(data)) as f:
        if f.testzip() or not {".GTL", ".GKO"} <= {
            Path(s).suffix.upper() for s in f.namelist()
        }:
            raise ValueError("Bad archive")
    archive.write_bytes(data)
    print("Verified geometry and DRC:", pr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("simulation", type=Path)
    ap.add_argument("destination", type=Path)
    args = ap.parse_args()
    from outcome import outcome

    with outcome(args.destination):
        try:
            draw(args.simulation.resolve(), args.destination.resolve())
        except (ValueError, OSError, zipfile.BadZipFile) as exc:
            ap.error(str(exc))
