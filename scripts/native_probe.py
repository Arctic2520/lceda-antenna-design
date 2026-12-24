"""Place three unconnected native 0603 components on a new disposable PCB only."""

import argparse
import json
from pathlib import Path
import time

from antenna import save
from draw import cli, blank
from outcome import outcome

EXPECTED = {
    "R1": ("R0603", 7.5, 11.9, 90, True),
    "C1": ("C0603", 8.4, 14.3, 0, False),
    "C2": ("C0603", 8.4, 9.5, 0, False),
}


def verify(data):
    rows = data["readback"]
    if len(rows) != 3 or {r["ref"] for r in rows} != set(EXPECTED):
        raise ValueError("Expected exactly R1, C1, C2")
    evidence = []
    for r in rows:
        ref = r["ref"]
        pkg, x, y, angle, bom = EXPECTED[ref]
        if not (
            r["footprint"]["name"] == pkg
            and r["layer"] == 2
            and r["bom"] is bom
            and r["angle"] == angle
            and abs(r["x"] * 0.0254 - x) < 0.001
            and abs(r["y"] * 0.0254 + y) < 0.001
        ):
            raise ValueError("Unexpected footprint, pose or BOM setting for " + ref)
        evidence.append(
            dict(
                ref=ref,
                footprint=pkg,
                x_mm=round(r["x"] * 0.0254, 4),
                y_mm=round(-r["y"] * 0.0254, 4),
                rotation_deg=angle,
                bom=bom,
                layer=2,
            )
        )
    if data["pass"] is not True:
        raise ValueError("Inspect the trial PCB DRC before proceeding")
    return dict(
        scope="isolated_footprints_only", connected=False, components=evidence, drc=True
    )


def trial(out):
    out = out.resolve()
    if out.exists():
        raise FileExistsError("Use a new directory")
    status = cli("doctor")
    if status.get("connected") and not status.get("versionMatch"):
        raise RuntimeError("EDA bridge version mismatch")
    pid, pr, pcb = blank(out / "project")
    size = pcb.stat().st_size
    for mode in ["place", "read"]:
        opened = cli("open", "--path", pr, "--headless", "true")
        sid = opened["sessionId"]
        try:
            if not opened.get("path") or Path(opened["path"]).resolve() != pr:
                raise RuntimeError("Unexpected project")
            res = cli(
                "invoke",
                "--session",
                sid,
                "--code-file",
                Path(__file__).with_suffix(".js").resolve(),
                "--args",
                json.dumps(dict(id=pid, mode=mode)),
                "--timeout",
                95000,
            )
            if mode == "place":
                if res.get("saved") is not True:
                    raise RuntimeError("Save failed")
                for _ in range(100):
                    if pcb.stat().st_size > size:
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Component records did not persist")
            else:
                save(out / "readback.json", res)
        finally:
            cli("session", "close", "--session", sid, "--destroy")
    save(out / "verified.json", verify(res))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument(
        "--system-library",
        action="store_true",
        required=True,
        help="Allow catalog lookup for C21189 and C77029",
    )
    args = ap.parse_args()
    with outcome(args.out):
        trial(args.out)
