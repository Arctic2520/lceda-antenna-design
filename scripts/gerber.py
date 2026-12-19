"""Extract one isolated, unbranched series path from JLCEDA Pro straight Track blocks."""

import argparse
import hashlib
import re
import zipfile
from collections import defaultdict
from pathlib import Path

from antenna import read, save


def extract(z, p):
    graph = defaultdict(list)

    def member(suffix):
        names = [i for i in z.infolist() if i.filename.upper().endswith(suffix)]
        if len(names) != 1 or names[0].file_size > 64000000:
            raise ValueError("Expected one member: " + suffix)
        return z.read(names[0]).decode("utf8").replace("\r", "")

    for layer, ext in [(1, ".GTL"), (2, ".GBL")]:
        data = member(ext)
        if "%FSLAX45Y45*%" not in data or "%MOMM*%" not in data:
            raise ValueError("Expected metric 4.5 absolute coordinates")
        widths = dict(re.findall(r"%ADD(\d+)C,([.0-9]+)\*%", data))
        sections = re.findall(r"G04 Track Start\*(.*?)G04 Track End\*", data, re.S)
        for section in sections:
            pos = w = None
            for line in section.strip().splitlines():
                hit = re.fullmatch(r"G54D(\d+)\*", line)
                if hit:
                    w = float(widths[hit[1]])
                    continue
                hit = re.fullmatch(r"G01X(-?\d+)Y(-?\d+)D0([12])\*", line)
                if not hit or w is None:
                    raise ValueError("Unsupported track command: " + line)
                node = (int(hit[1]), -int(hit[2]), layer)
                if hit[3] == "1":
                    if not pos:
                        raise ValueError("Missing move")
                    graph[pos].append((node, w))
                    graph[node].append((pos, w))
                pos = node
    if p.get("via_centers_mm"):
        drill = member("THROUGH_VIA.DRL")
        if "METRIC,LZ,0000.00000" not in drill:
            raise ValueError("Unknown drill units")
        tools = dict(re.findall(r"^T(\d+)C([.0-9]+)", drill, re.M))
        holes = {}
        tool = None
        for line in drill.splitlines():
            a = re.fullmatch(r"T(\d+)", line)
            if a:
                tool = a[1]
            a = re.fullmatch(r"X(-?[.0-9]+)Y(-?[.0-9]+)", line)
            if a:
                holes[round(float(a[1]) * 1e5), round(-float(a[2]) * 1e5)] = float(
                    tools[tool]
                )
        for x, y in p["via_centers_mm"]:
            xy = (round(x * 1e5), round(y * 1e5))
            if abs(holes[xy] - p["hole_mm"]) > 0.001:
                raise ValueError("Drill mismatch")
            for k in (1, 2):
                graph[(*xy, k)].append(((*xy, 3 - k), p["via_equivalent_mm"]))

    def node(a):
        return (round(a[0] * 1e5), round(a[1] * 1e5), a[2])

    start, end = map(node, p["terminals"])
    if len(graph[start]) != 1 or len(graph[end]) != 1:
        raise ValueError("Check open terminal coordinates")
    points = [start]
    widths = []
    while points[-1] != end:
        nxt = [v for v in graph[points[-1]] if len(points) == 1 or v[0] != points[-2]]
        if len(nxt) != 1 or nxt[0][0] in points:
            raise ValueError("Ambiguous, disconnected or cyclic route")
        points.append(nxt[0][0])
        widths.append(nxt[0][1])
    p.update(
        path_mm=[
            [x / 1e5, y / 1e5, 0 if k == 1 else -p["height_mm"]] for x, y, k in points
        ],
        widths_mm=widths,
    )
    print("Check path before simulation:", len(widths), "segments")
    return p


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for key in ("archive", "config", "output"):
        ap.add_argument(key, type=Path)
    args = ap.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    with zipfile.ZipFile(args.archive) as z:
        p = extract(z, read(args.config))
    p["zip_sha256"] = hashlib.sha256(args.archive.read_bytes()).hexdigest()
    save(args.output, p)
