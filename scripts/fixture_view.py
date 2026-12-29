"""Generate an offline, bottom-view hand-assembly guide for the reviewed 23 mm board."""

import argparse
import hashlib
import html
import os
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

from antenna import read
from draw import overlap, verify
from fixture_copper import inspect_copper, layers
from pi_board import layout
from pi_review import check_gerber

ROOT = Path(__file__).resolve().parents[1]


def path_data(geometry):
    from shapely import get_parts

    paths = []
    for part in get_parts(geometry):
        for ring in (part.exterior, *part.interiors):
            # Gerber Y increases upwards. Keep the board origin at top-left.
            pts = " ".join(f"{x:.4f},{-y:.4f}" for x, y in ring.coords[:-1])
            paths.append("M" + pts + "Z")
    return "".join(paths)


def drawing(data):
    from shapely import Point, union_all

    copper = {k: path_data(data[k]) for k in ("GBL", "GTL")}
    copper["gold"] = path_data(data["GBL"].intersection(data["GBS"]))
    holes = union_all(
        [Point(x, -y).buffer(d / 2) for _, x, y, d, _ in layout()["vias"]]
    )
    copper["holes"] = path_data(holes)
    copper["GBO"] = path_data(data["GBO"])
    return "".join(
        f'<path class="{k}" fill-rule="evenodd" d="{d}"/>' for k, d in copper.items()
    )


def manual_copper(data, geometry):
    """Compare the entire copper surface with the released rectangles and tracks."""
    from shapely import LineString, Point, box, union_all

    g = geometry
    top = [box(x, -y - h, x + w, -y) for _, _, x, y, w, h in g["fills"]]
    bottom = [
        box(x - w / 2, -y - h / 2, x + w / 2, -y + h / 2)
        for _, _, x, y, w, h in g["pads"]
    ]
    vias = [Point(x, -y).buffer(d / 2, quad_segs=48) for _, x, y, _, d in g["vias"]]
    bottom += [
        LineString([(x, -y), (u, -v)]).buffer(d / 2, quad_segs=48)
        for _, _, x, y, u, v, d in g["lines"]
    ]
    for key, shapes in (("GTL", top), ("GBL", bottom)):
        delta = union_all(shapes + vias).symmetric_difference(data[key]).area
        if delta > 0.0001:
            raise ValueError(f"Unexpected {key} copper ({delta} mm²)")


def reviewed_board(archive, ref, *, require_evidence=False):
    # ZIP timestamps and aperture numbering vary across exports. For a new ZIP,
    # require a matched Pro readback and recalculate the manufacturing manifest.
    if archive.stat().st_size > 4_000_000:
        raise ValueError("Unexpected archive size")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    g = layout()
    g["fills"] = overlap(g["fills"])
    if require_evidence or digest != ref["sha256"]:
        paths = [
            archive.parent / f
            for f in ("fabrication.json", "readback.json", "geometry.json")
        ]
        if not all(p.is_file() and p.stat().st_size < 500_000 for p in paths):
            raise ValueError(
                "Use the reviewed archive or include all pi_board.py evidence files"
            )
        manifest, actual, geometry = map(read, paths)
        if (
            geometry != g
            or manifest != dict(ref, sha256=digest)
            or actual.get("pass") is not True
            or actual.get("details") is not None
        ):
            raise ValueError("Gerber, geometry and Pro readback must agree")
        verify(g, actual)
    with ZipFile(archive) as z:
        if len(z.infolist()) > 24 or any(i.file_size > 2_000_000 for i in z.infolist()):
            raise ValueError("Unexpected archive contents")
    plots = layers(archive, False)
    if check_gerber(archive, g) != dict(ref, sha256=digest):
        raise ValueError("Unexpected manual fixture")
    manual_copper(plots, g)
    return digest, plots


def generate(archive, output, *, require_evidence=False):
    ref = read(ROOT / "examples/v1.7/pi/fabrication.json")
    if output.suffix.lower() != ".html" or output.exists():
        raise ValueError("Select a new HTML file")
    digest, plots = reviewed_board(archive, ref, require_evidence=require_evidence)
    report = inspect_copper(plots, False)
    if (
        report["pads"] != ref["pads"]
        or report["plated_vias"] != ref["plated_holes"]
        or report["local_gap_mm"] != dict(P1=0.8, S1=0.8, P2=0.8)
    ):
        raise ValueError("Unexpected soldering geometry")
    link = os.path.relpath(archive.resolve(), output.resolve().parent)
    href = quote(Path(link).as_posix(), safe="/.")
    src = (ROOT / "assets/fixture.html").read_text(encoding="utf8")
    page = (
        src.replace("<!--COPPER-->", drawing(plots))
        .replace("@SHA@", digest)
        .replace("@ARCHIVE@", href)
        .replace("@NAME@", html.escape(archive.name))
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf8", newline="\n") as fh:
        fh.write(page)
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("archive", type=Path)
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    print(generate(args.archive, args.output))
