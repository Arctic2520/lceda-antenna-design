"""Allowlisted operations shared by the local MCP server and evaluation runner."""

import os
from pathlib import Path
import subprocess
import sys
import math
from antenna import read
from tune import touchstone
from screening import plan
from product import load, analyze


def inspect_data(path):
    docs = load(path)
    library = {
        d["uuid"]: (
            next((v.get("title", "") for k, i, v in rows if k == "META"), ""),
            [v for k, i, v in rows if k == "PAD"],
        )
        for d, rows in docs
        if d["docType"] in ("DEVICE", "FOOTPRINT")
    }
    return [analyze(rows, library, 8) for d, rows in docs if d["docType"] == "PCB"]


def execute(root, op, file, confirm=False, plane="", lo=2402, hi=2480, legacy=False):
    root = Path(root).resolve(strict=True)
    p = (root / file).resolve(strict=True)
    if not p.is_relative_to(root) or not p.is_file():
        raise ValueError("Outside workspace")
    if op in ("inspect", "trace", "place"):
        if p.suffix.lower() not in (".epro", ".epro2", ".eprj3"):
            raise ValueError("Unsupported board")
        if p.suffix.lower() == ".eprj3" and any(
            q.is_symlink() or getattr(q, "is_junction", lambda: False)()
            for q in p.parent.rglob("*")
        ):
            raise ValueError("Linked project")
        if op != "place":
            boards = inspect_data(p)
            if not boards:
                raise ValueError("Empty project")
            if op == "trace":
                return [d["rf_paths"] for d in boards]
            return [
                dict(
                    size_mm=d["size_mm"],
                    modules=d["modules"],
                    conflicts=[x["id"] for x in d["items"] if "top" in x["edges"]],
                )
                for d in boards
            ]
    if op in ("screen", "solve"):
        if p.suffix.lower() != ".json":
            raise ValueError("Expected configuration")
        cfg = read(p)
        if cfg.get("type") == "nfc":
            raise ValueError("RF only")
        if op == "screen":
            return plan(cfg, cfg.pop("scan", {}))
    if op in ("sweep", "tune"):
        if p.suffix.lower() != ".s1p":
            raise ValueError("Expected s1p")
        ref, points = touchstone(p)
        if op == "sweep":
            return dict(
                reference_ohm=ref,
                first_mhz=points[0][0],
                last_mhz=points[-1][0],
                samples=len(points),
            )
    if op not in ("solve", "place", "tune") or confirm is not True:
        raise ValueError("Explicit confirmation required")
    if op == "tune" and (not plane.strip() or not 0 < lo < hi or not math.isfinite(hi)):
        raise ValueError("Missing plane or band")
    dest = root / "results"
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Use a fresh workspace")
    if op == "place" and (p.suffix.lower() != ".eprj3" or p.parent == root):
        raise ValueError("Use a nested, supported project")
    script = {"solve": "antenna", "tune": "tune", "place": "select_antenna"}[op]
    extra = {
        "tune": ["--band", str(lo), str(hi), "--plane", plane, "--kind", "measurement"],
        "place": ["--draw"] + (["--rank", "legacy"] if legacy else []),
        "solve": [],
    }[op]
    proc = subprocess.run(
        [
            os.environ.get("ANTENNA_PY", sys.executable),
            "-B",
            str(Path(__file__).with_name(script + ".py")),
            str(p),
            str(dest),
            *extra,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=7200,
    )
    answer = (
        read(dest / "status.json")
        if (dest / "status.json").is_file()
        else dict(status="tool_error", exit_code=proc.returncode)
    )
    for key in ("tuning", "ranking", "selection"):
        if (dest / (key + ".json")).is_file():
            answer[key] = read(dest / (key + ".json"))
    return answer
