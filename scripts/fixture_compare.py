"""Inspect the two 23 mm assemblies without modifying EDA or manufacturing files."""

import argparse
import hashlib
import json
from pathlib import Path

from antenna import read
from fixture_copper import check_designators, inspect_copper, layers, sites
from fixture_view import ROOT, path_data, reviewed_board
from native_fixture import assembly

SLOTS = {"P2": "C2", "S1": "R1", "P1": "C1"}
LAYERS = ("GBL", "GBS", "GBP")
# Local features on the two reviewed fixtures, not general design rules.
EXPECTED = {
    False: {"C": (0.8, 0.6984, 0.8), "R": (0.8, 0.6984, 0.8)},
    True: {"C": (0.55, 0.49845, 0.60005), "R": (0.6, 0.59864, 0.69002)},
}


def local_span(layer, start, stop):
    """Closest opposing edges within a 0.8 mm wide strip along the two pad centres."""
    from shapely import LineString, Point, box, get_parts, shortest_line

    segment = LineString([start, stop])
    region = box(*(x + side for x, side in zip(segment.bounds, (-0.4, -0.4, 0.4, 0.4))))
    parts = [p for p in get_parts(layer.intersection(region)) if p.area > 1e-9]
    if len(parts) != 2:
        raise ValueError("Expected two separated shapes in the terminal window")
    owners = []
    for p in (start, stop):
        hits = [i for i, part in enumerate(parts) if part.covers(Point(p))]
        if len(hits) != 1:
            raise ValueError("A pad centre is missing")
        owners.append(hits[0])
    if owners[0] == owners[1]:
        raise ValueError("Local connection crosses the two terminals")
    gap = shortest_line(*[parts[i] for i in owners])
    middle = segment.difference(layer)
    if gap.is_empty or gap.length <= 0 or middle.geom_type != "LineString":
        raise ValueError("Missing or interrupted terminal gap")
    if abs(middle.length - gap.length) < 1e-6:
        gap = middle
    return dict(
        clearance_mm=round(gap.length, 5),
        ends_mm=[[round(x, 5), round(-y, 5)] for x, y in gap.coords],
    )


def profile(plots, native):
    pads = sites(native)
    output = {}
    for label, ref in SLOTS.items():
        ends = [(pads[k][2], -pads[k][3]) for k in (ref + ".1", ref + ".2")]
        rows = {}
        for layer, target in zip(LAYERS, EXPECTED[native][ref[0]]):
            value = local_span(plots[layer], *ends)
            if abs(value["clearance_mm"] - target) > 0.002:
                raise ValueError(f"Unexpected {layer} opening or trace at {label}")
            rows[layer] = value
        output[label] = rows
    return output


def native_plots(root):
    """Use only the native check bundle after its BOM, geometry and identity checks."""
    meta = read(root / "verified.json")
    if (
        meta["kind"] != "native_bridge"
        or meta["orderable"] is not False
        or any(
            meta[k] is not True
            for k in ["reimported", "reopened", "pcb_drc", "schematic_drc"]
        )
    ):
        raise ValueError("Expected a read-back native trial")
    if meta["project"] not in ("project/Antenna.eprj3", "retry/Antenna.eprj3"):
        raise ValueError("Unexpected trial project")
    project = root / meta["project"]
    if not project.is_file():
        raise ValueError("Missing trial project")
    for pattern in ("*.epcb2", "*.esch2"):
        matches = list(project.parent.rglob(pattern))
        if len(matches) != 1:
            raise ValueError("Expected a single schematic and PCB")
        p = matches[0]
        if (
            not p.resolve().is_relative_to(root.resolve())
            or p.stat().st_size > 4_000_000
            or hashlib.sha256(p.read_bytes()).hexdigest() != meta["sha256"][p.name]
        ):
            raise ValueError("Changed native design: " + p.name)
    files = root / "checks"
    for name in ("review-only.zip", "bom.tsv", "placement.tsv"):
        p = files / name
        if (
            not p.resolve().is_relative_to(root.resolve())
            or p.stat().st_size > 4_000_000
            or hashlib.sha256(p.read_bytes()).hexdigest() != meta["sha256"][name]
        ):
            raise ValueError("Changed native export: " + name)
    fitted = assembly(files / "bom.tsv", files / "placement.tsv")
    d = layers(files / "review-only.zip", True)
    copper = inspect_copper(d, True)
    copper["separated_designators"] = check_designators(d["GBO"], d["GBS"])
    if (
        fitted != meta["assembly"]
        or copper != meta["copper"]
        or set(fitted["dnp_in_placement"]) != set(copper["dnp_with_paste"])
    ):
        raise ValueError("Native review and exports disagree")
    return meta["sha256"]["review-only.zip"], d


def artwork(plots):
    from shapely import box, Point, union_all
    from pi_board import layout

    clip = box(5.4, -15.65, 11.15, -8.1)
    holes = union_all(
        [Point(x, -y).buffer(h / 2) for _, x, y, h, _ in layout()["vias"]]
    )
    return {
        key: path_data(g.intersection(clip))
        for key, g in [*((k, plots[k]) for k in LAYERS), ("holes", holes)]
    }


def compare(manual, native, output):
    if (
        output.suffix.lower() != ".html"
        or output.exists()
        or output.resolve().is_relative_to(native.resolve())
    ):
        raise ValueError("Choose a new HTML file outside the trial")
    hand, d = reviewed_board(manual, read(ROOT / "examples/v1.7/pi/fabrication.json"))
    inspect_copper(d, False)
    second, n = native_plots(native)
    data = [
        dict(sha256=sha, paths=artwork(draw), slots=profile(draw, is_native))
        for sha, draw, is_native in [(hand, d, False), (second, n, True)]
    ]
    template = (ROOT / "assets/terminals.html").read_text(encoding="utf-8")
    page = template.replace(
        "/*DATA*/", json.dumps(data, allow_nan=False, separators=(",", ":"))
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as f:
        f.write(page)
    return [{k: r[k] for k in ("sha256", "slots")} for r in data]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manual", type=Path, help="Hand-soldered RevB Gerber ZIP")
    ap.add_argument("native", type=Path, help="Output directory from native_fixture.py")
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    print(json.dumps(compare(args.manual, args.native, args.output), indent=2))
