"""Connectivity of the specific metric 4:5 native pi-fixture Gerbers. Reject other dialects."""

import math
import re
from pathlib import Path
from zipfile import ZipFile

from pi_board import layout

# The Pro exporter uses a 5-variable rounded-rectangle macro for mask expansion.
ROUND_RECT = (
    "%AMRoundRect*1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*"
    "20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*20,1,$1,0-$2,0-$3,0-$4,0-$5,0*"
    "20,1,$1,0-$4,0-$5,$2,$3,0*4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0*%"
)


def stroke(a, b, offset, code):
    if code == 1:
        if offset is not None:
            raise ValueError("Unexpected arc center")
        return [a, b]
    if not offset:
        raise ValueError("Missing center")
    x, y = a[0] + offset[0], a[1] + offset[1]
    r = math.hypot(*offset)
    if not 0 < r < 5 or abs(math.hypot(b[0] - x, b[1] - y) - r) > 0.00005:
        raise ValueError("Unsupported arc")
    angle = math.atan2(a[1] - y, a[0] - x)
    end = math.atan2(b[1] - y, b[0] - x)
    sign = 1 if code == 3 else -1
    sweep = sign * ((sign * (end - angle)) % math.tau)
    if not 0 < abs(sweep) < math.tau:
        raise ValueError("Unsupported arc span")
    count = math.ceil(abs(sweep) / 0.016)
    section = [angle + t * sweep / count for t in range(1, count)]
    return [a, *[(x + r * math.cos(v), y + r * math.sin(v)) for v in section], b]


def flash(pos, aperture):
    from shapely import Point, box

    shape, values = aperture
    x, y = pos
    if shape == "C":
        return Point(pos).buffer(values[0] / 2, quad_segs=48)
    if shape == "R":
        dx, dy = values
        return box(x - dx / 2, y - dy / 2, x + dx / 2, y + dy / 2)
    d, a, b, c, e = values
    if abs(a) != abs(c) or abs(b) != abs(e) or a * c * b * e >= 0:
        raise ValueError("Rotated mask macro")
    return box(x - abs(a), y - abs(b), x + abs(a), y + abs(b)).buffer(
        d / 2, quad_segs=48
    )


def plot(text):
    from shapely import LineString, Polygon, union_all

    lines = [
        r.strip() for r in text.splitlines() if r.strip() and not r.startswith("G04 ")
    ]
    if (
        not lines
        or lines[-1] != "M02*"
        or lines[:2] != ["%FSLAX45Y45*%", "%MOMM*%"]
        or lines.count("G75*") != 1
    ):
        raise ValueError("Expected Pro metric 4:5 multi-quadrant plot")
    aps = {}
    selected = region = pos = None
    shapes = []
    for line in lines[2:-1]:
        if line in (ROUND_RECT, "G75*"):
            continue
        match = re.fullmatch(r"%ADD(\d+)(RoundRect|C|R),([-\d.X]+)\*%", line)
        if match:
            key, kind, data = match.groups()
            values = list(map(float, data.split("X")))
            if (
                key in aps
                or len(values) != {"C": 1, "R": 2, "RoundRect": 5}[kind]
                or kind == "RoundRect"
                and ROUND_RECT not in lines
                or values[0] <= 0
                or any(not 0 < abs(v) < 5 for v in values)
            ):
                raise ValueError("Unknown aperture")
            aps[key] = (kind, values)
            continue
        match = re.fullmatch(r"G54D(\d+)\*", line)
        if match and match[1] in aps:
            selected = aps[match[1]]
            continue
        if line == "G36*" and region is None:
            region = []
            continue
        if line == "G37*" and region and region[0] == region[-1]:
            geom = Polygon(region)
            if not geom.is_valid or geom.area <= 0:
                raise ValueError("Invalid filled contour")
            shapes.append(geom)
            region = None
            continue
        m = re.fullmatch(
            r"G0([123])X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*", line
        )
        if not m:
            raise ValueError("Unexpected Gerber command")
        code, operation = int(m[1]), int(m[6])
        pt = (int(m[2]) / 1e5, int(m[3]) / 1e5)
        off = (int(m[4]) / 1e5, int(m[5]) / 1e5) if m[4] else None
        if operation == 1 and pos is not None:
            curve = stroke(pos, pt, off, code)
            if region:
                region.extend(curve[1:])
            elif region is None and selected and selected[0] == "C":
                shapes.append(
                    LineString(curve).buffer(selected[1][0] / 2, quad_segs=48)
                )
            else:
                raise ValueError("Unexpected stroke")
        elif operation == 2 and not region:
            if region is not None:
                region.append(pt)
        elif operation == 3 and selected and region is None:
            shapes.append(flash(pt, selected))
        else:
            raise ValueError("Malformed or multi-contour region")
        pos = pt
    if region is not None or not shapes:
        raise ValueError("No complete plotted features")
    return union_all(shapes)


def sites(native):
    # Coordinates are in board mm, y positive down. These labels identify local
    # branches before the return arm connects them at DC.
    rows = {
        "J1.1": ("B", "RF", 7.5, 15.9),
        "J1.2": ("B", "GND", 6.025, 17.425),
        "J1.3": ("B", "GND", 8.975, 17.425),
        "C1.1": ("B", "GND", 8.9 if native else 9.3, 14.3),
        "C1.2": ("B", "RF", 7.5, 14.3),
        "R1.1": ("B", "RF", 7.5, 12.65336 if native else 12.8),
        "R1.2": ("B", "ANT_FEED", 7.5, 11.14664 if native else 11),
        "C2.1": ("B", "GND", 8.9 if native else 9.3, 9.5),
        "C2.2": ("B", "ANT_FEED", 7.5, 9.5),
    }
    return rows


def drilling(text):
    """This board has just one plated tool. Reject slots and extra operations."""
    commands = [s for s in text.splitlines() if s and not s.startswith(";")]
    header = ["M48", "METRIC,LZ,0000.00000", "T01C0.30000", "%", "G05", "G90", "T01"]
    if (
        text.splitlines()[:1] != [";TYPE=PLATED"]
        or commands[: len(header)] != header
        or commands[-1:] != ["M30"]
        or len(commands) != len(header) + 6
    ):
        raise ValueError("Unexpected drill program or tool")
    coords = []
    for line in commands[len(header) : -1]:
        m = re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)", line)
        if not m:
            raise ValueError("Unexpected drill operation")
        coords.append((float(m[1]), -float(m[2])))
    if sorted(coords) != sorted((x, y) for _, x, y, _, _ in layout()["vias"]):
        raise ValueError("Plated drill mismatch")


def layers(archive, native):
    # Accept only the reviewed Pro exporter dialect. In this two-layer
    # fixture the plated and via-only programs must describe the same holes.
    needed = {"GTL", "GBL", "GKO", "GBS", "GBP", "GTS", "GBO", "GTO", "drill", "vias"}
    data = {}
    with ZipFile(archive) as z:
        if len(z.infolist()) > 24 or len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("Unexpected or duplicate files")
        for info in z.infolist():
            name = info.filename
            key = {
                "Drill_PTH_Through.DRL": "drill",
                "Drill_PTH_Through_Via.DRL": "vias",
            }.get(name, Path(name).suffix[1:])
            if key in {"GDD", "txt", "json"}:
                continue
            if (
                key not in needed
                or key in data
                or info.file_size > 2000000
                or Path(name).name != name
                or "/" in name
                or "\\" in name
            ):
                raise ValueError("Unexpected, ambiguous or oversized layer")
            data[key] = z.read(info).decode("ascii", errors="replace").replace("\r", "")
    if set(data) != needed:
        raise ValueError("Missing board layers")
    for key in ("drill", "vias"):
        drilling(data[key])
    for key in ("GTS", "GTO", "GKO"):
        lines = [
            r.strip()
            for r in data[key].splitlines()
            if r.strip() and not r.startswith("G04 ")
        ]
        lines = [r for r in lines if not re.fullmatch(r"%ADD1[01]C,[\d.]+\*%", r)]
        expected = ["%FSLAX45Y45*%", "%MOMM*%", "G75*", "G54D10*"]
        if key == "GKO":
            expected += [
                "G01X0Y-4500000D02*",
                "G01X0Y0D01*",
                "G01X2300000Y0D01*",
                "G01X2300000Y-4500000D01*",
                "G01X0Y-4500000D01*",
            ]
            if data[key].count("%ADD10C,0.1*%") != 1:
                raise ValueError("Unexpected routing contour tool")
        if lines != expected + ["M02*"]:
            raise ValueError("Unexpected board outline or top opening")
    return {k: plot(data[k]) for k in ("GTL", "GBL", "GBS", "GBP", "GBO")}


def pad_size(name, native):
    if name.startswith("J"):
        return (1.0, 1.05) if name == "J1.1" else (1.05, 2.2)
    if not native:
        return (1, 1)
    return (0.86401, 0.80648) if name.startswith("R") else (0.8, 0.9)


def connectivity(data, native, cut=False):
    from shapely import Point, LineString, get_parts, box

    pads = sites(native)
    islands = {layer: get_parts(data["G" + layer + "L"]) for layer in "TB"}
    if tuple(map(len, islands.values())) != (2 if cut else 1, 3 if native else 6):
        raise ValueError("Unexpected copper islands, check opens or shorts")

    def island(side, x, y):
        matches = [
            (side, i)
            for i, geom in enumerate(islands[side])
            if geom.covers(Point(x, -y).buffer(0.10))
        ]
        if len(matches) != 1:
            raise ValueError("Missing plated contact or pad")
        return matches[0]

    locations = {name: island(layer, x, y) for name, (layer, net, x, y) in pads.items()}

    def geometry(name):
        side, i = locations[name]
        return islands[side][i]

    for side, features in islands.items():
        for key in ["S", "P"]:
            required = {name for name, (layer, *_) in pads.items() if layer == side}
            if not required:
                continue
            masks = get_parts(data["G" + side + key])
            if len(masks) != len(required):
                raise ValueError("Missing or merged mask or paste apertures")
            for aperture in masks:
                names = [
                    name
                    for name in required
                    if aperture.covers(Point(pads[name][2], -pads[name][3]))
                ]
                if len(names) != 1:
                    raise ValueError("Aperture has no unique pad")
                name = names[0]
                required.remove(name)
                xmin, ymin, xmax, ymax = aperture.bounds
                x, y = pads[name][2:]
                dx, dy = pad_size(name, native)
                land = box(x - dx / 2, -y - dy / 2, x + dx / 2, -y + dy / 2)
                if not geometry(name).buffer(0.003).covers(land):
                    raise ValueError("Incomplete copper pad at " + name)
                if key == "S":
                    if aperture.symmetric_difference(land.buffer(0.0508)).area > 0.002:
                        raise ValueError("Wrong mask expansion at " + name)
                elif (
                    not (native and name.startswith("R"))
                    and aperture.symmetric_difference(land).area > 0.002
                ):
                    raise ValueError("Wrong paste contour at " + name)
                if native and key == "P" and name.startswith("R"):
                    # R0603 has two outward-offset, notched paste apertures.
                    y += 0.04165 if name.endswith("1") else -0.04165
                    if not 0.680 < aperture.area < 0.685:
                        raise ValueError("Unexpected resistor stencil geometry")
                if (
                    abs((xmin + xmax) / 2 - x) > 0.006
                    or abs((ymin + ymax) / 2 + y) > 0.006
                    or not 0.5 < aperture.area < 3.0
                    or any(
                        aperture.intersects(g)
                        for j, g in enumerate(features)
                        if j != locations[name][1]
                    )
                ):
                    raise ValueError(
                        "Mask or paste displaced or bridges to other copper"
                    )
    local = {}
    for label, ref in [("P1", "C1"), ("S1", "R1"), ("P2", "C2")]:
        a, b = ref + ".1", ref + ".2"
        side = pads[a][0]
        span = LineString([(pads[k][2], -pads[k][3]) for k in [a, b]])
        gap = span.difference(data["G" + side + "L"])
        if (
            locations[a] == locations[b]
            or gap.geom_type != "LineString"
            or not 0.5 <= gap.length <= 0.9
            or geometry(a).distance(geometry(b)) < 0.10
        ):
            raise ValueError("Local bridge or invalid gap at " + label)
        local[label] = round(gap.length, 4)
    # Flood through the five actual plated vias only. This keeps the P2
    # same-layer check distinct from the expected DC short through the arm.
    nodes = {(side, i) for side, v in islands.items() for i in range(len(v))}
    groups = {n: n for n in nodes}
    for _, x, y, _, _ in layout()["vias"]:
        a, b = groups[island("T", x, y)], groups[island("B", x, y)]
        groups = {n: a if root == b else root for n, root in groups.items()}

    def root(k):
        return groups[locations[k]]

    for a, (_, na, *_) in pads.items():
        for b, (_, nb, *_) in pads.items():
            same = na == nb or (not cut and "RF" not in [na, nb])
            if (root(a) == root(b)) != same:
                raise ValueError(f"Unexpected bare-board path between {a} and {b}")
    for x, y in [(7.5, 6.5), (3.5, 3), (7.5, 2.5), (12, 5.5), (18, 5.5), (21.5, 2.5)]:
        if groups[island("T", x, y)] != root("C2.2"):
            raise ValueError("Disconnected radiator")
    return dict(
        geometry="native_bridge" if native else "manual_v17",
        outline_mm=[23, 45],
        plated_vias=5,
        pads=len(pads),
        bare_nets=len(set(groups.values())),
        j1_isolated_s1_open=root("J1.1") != root("J1.2"),
        bare_antenna_dc_ground=root("C2.2") == root("C2.1"),
        p2_local_bridge=False,
        local_gap_mm=local,
        mask_openings=len(pads),
        paste_openings=len(pads),
        dnp_with_paste=["C1", "C2"] if native else ["P1", "P2"],
    )


def inspect_copper(data, native):
    from shapely import box

    from shapely import union_all

    reference = union_all(
        [box(x, -y - h, x + w, -y) for _, _, x, y, w, h in layout()["fills"]]
    )
    if data["GTL"].symmetric_difference(reference).area > 0.03:
        raise ValueError("Incorrect top radiator or ground")
    if not box(0, -45, 23, 0).covers(data["GBL"]):
        raise ValueError("Bottom copper outside board")
    result = connectivity(data, native)
    # Only alter the in-memory polygon. Removing this section of the short arm
    # must separate ANT_FEED from every return via, even after the pours.
    cut = box(2.99, -7.9, 4.01, -7.1)
    if abs(data["GTL"].intersection(cut).area - 0.8) > 0.0002:
        raise ValueError("Unexpected short-arm width")
    result_cut = connectivity(dict(data, GTL=data["GTL"].difference(cut)), native, True)
    if (
        result["bare_nets"] != 2
        or result_cut["bare_nets"] != 3
        or result_cut["bare_antenna_dc_ground"]
    ):
        raise ValueError("Return arm bypass")
    result["nets_after_virtual_arm_cut"] = result_cut["bare_nets"]
    result["isolation_after_virtual_arm_cut"] = True
    return result


def check_designators(silk, mask):
    """Verify three separated two-character rows outside the footprint outlines."""
    from shapely import box, get_parts

    letters = silk.intersection(box(10.5, -45, 23, 0))
    if letters.intersects(mask) or len(get_parts(letters)) != 6:
        raise ValueError("Isolate the three bottom labels from the pads")
    for ref, y in (("C2", 9.5), ("R1", 11.9), ("C1", 14.3)):
        row = letters.intersection(box(12, -y - 0.9, 14.6, -y + 0.9))
        if (
            len(get_parts(row)) != 2
            or row.area < 0.25
            or abs(row.centroid.y + y) > 0.18
        ):
            raise ValueError("Check bottom text row " + ref)
        letters = letters.difference(row)
    if not letters.is_empty:
        raise ValueError("Unexpected bottom legend between rows")
    return ["C2", "R1", "C1"]


def inspect(archive, native=False):
    data = layers(archive, native)
    result = inspect_copper(data, native)
    if native:
        result["separated_designators"] = check_designators(data["GBO"], data["GBS"])
    return result


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("archive", type=Path)
    ap.add_argument(
        "--native",
        action="store_true",
        help="Check the separate native-component fixture",
    )
    args = ap.parse_args()
    print(json.dumps(inspect(args.archive, args.native), indent=2))
