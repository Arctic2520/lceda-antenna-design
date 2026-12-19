"""Check a completed optimization and its local PCB before exporting review data."""

import argparse
import csv
import json
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from antenna import read, verified_case
from draw import overlap, verify
from screening import converged


def checked(path):
    data = path.read_bytes()
    if not data.strip() or b"\x00" in data:
        raise ValueError(f"文件为空或含空字节，请重新生成 {path.name}")
    return data.decode("utf-8-sig")


def archive(root, board, dest):
    if dest.exists():
        raise FileExistsError(dest)
    case, params, geometry, _ = verified_case(root)
    summary = read(root / "optimization.json")
    if case.name != summary["fine"] or params != read(board / "input.json"):
        raise ValueError("样板与选中参数不一致。")
    geometry["fills"] = overlap(geometry["fills"])
    if read(board / "geometry.json") != geometry:
        raise ValueError("样板铜形与复核算例不符。")
    readback = read(board / "readback.json")
    verify(geometry, readback)
    if readback["pass"] is not True:
        raise ValueError("样板 DRC 未通过。")
    checked(board / "project/Antenna.eprj3")
    checked(board / "project/pcb/PCB1.epcb2")
    with zipfile.ZipFile(board / "geometry-only.zip") as gerber:
        if gerber.testzip() or not {".GTL", ".GKO"} <= {
            Path(v).suffix.upper() for v in gerber.namelist()
        }:
            raise ValueError("铜形文件损坏。")
    history = read(root / "history.json")
    if len(history) != summary["solves"] or len(history) != len(
        read(root / "execution.json")
    ):
        raise ValueError("求解记录不完整。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as staging:
        tmp = Path(staging) / "review"
        tmp.mkdir()
        lines = []
        by_name = {}
        with (tmp / "impedance.csv").open("w", newline="", encoding="utf8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(["case", "MHz", "S11_dB", "R_ohm", "X_ohm"])
            for index, h in enumerate(history):
                name = f"case{index:02d}"
                folder, p, _, r = verified_case(root / name)
                if h["case"] != name or h["result"] != r or h["score"] != r["score"]:
                    raise ValueError("迭代记录与扫频不符。")
                by_name[name] = r["score"]
                log = checked(folder / "run.log")
                if not converged(log):
                    raise ValueError(f"{name} 缺少时域终止记录。")
                lines.append(
                    next(x for x in reversed(log.splitlines()) if converged(x))
                )
                lo, hi = p["band_mhz"]
                data = csv.reader(checked(folder / "sweep.csv").splitlines())
                next(data)
                writer.writerows(
                    [name, *row]
                    for row in data
                    if lo - 1e-7 <= float(row[0]) <= hi + 1e-7
                )
        worst = max(by_name[summary[k]] for k in ("search", "fine", "boundary"))
        if (
            worst != summary["worst_db"]
            or (worst <= params["s11_limit_db"]) != summary["passed"]
        ):
            raise ValueError("复核结论与原始算例不符。")
        ElementTree.fromstring(checked(root / "summary.svg"))
        (tmp / "termination.txt").write_text(
            "\n".join(lines) + "\n", encoding="utf8", newline="\n"
        )
        files = [
            "history.json",
            "config.json",
            "optimization.json",
            "execution.json",
            "matching.json",
            "report.md",
            "summary.svg",
            "baseline.csv",
            "baseline_fine.csv",
            "search.csv",
            "fine.csv",
            "boundary.csv",
        ]
        for path in [root / k for k in files] + [board / "readback.json"]:
            data = checked(path)
            if path.suffix == ".json":
                json.loads(data)
            (tmp / path.name).write_text(
                data.replace("\r\n", "\n"), encoding="utf8", newline="\n"
            )
        tmp.rename(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["optimization", "board", "output"]:
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        archive(args.optimization, args.board, args.output)
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
