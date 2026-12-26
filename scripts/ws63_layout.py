"""Read the saved RF copper of a four-layer WS63E reference. No zone refill or DRC."""

import math
from collections import defaultdict
from kicad_flat import at, children, one, point, points, properties, rotate, value


def footprints(board):
    parts = {}
    pads = {}
    names = defaultdict(set)
    for fp in children(board, "footprint"):
        props = properties(fp)
        ref = props["Reference"]
        if ref in parts:
            raise ValueError("Duplicate PCB designator " + ref)
        parts[ref] = fp
        for pad in children(fp, "pad"):
            k = ref + "." + pad[1]
            if not pad[1]:
                continue
            if k in pads:
                # Multiple mechanical pads are common. Never guess an RF pin.
                pads[k] = None
            else:
                pads[k] = pad
            name = value(pad, "net")
            if name:
                names[name].add(k)
    return parts, pads, names


def pad_shape(fp, pad):
    from shapely.geometry import Polygon, box
    from shapely.affinity import translate, rotate as turn

    if (
        value(fp, "layer") != "F.Cu"
        or pad[2] != "smd"
        or "F.Cu" not in one(pad, "layers")
    ):
        raise ValueError("Need explicit top-side SMD contacts")
    pose = one(fp, "transform", True)
    if pose:
        if point(one(pose, "scale")) != (1.0, 1.0):
            raise ValueError("Unexpected footprint scale")
        x, y = point(one(pose, "translate"))
        r = float(value(pose, "rotate", "0"))
    else:
        x, y, r = at(fp)
    a, b, theta = at(pad)
    dx, dy = rotate(a, b, r)
    w, h = point(one(pad, "size"))
    if min(w, h) <= 0:
        raise ValueError("Nonpositive pad size")
    if pad[3] == "rect":
        poly = box(-w / 2, -h / 2, w / 2, h / 2)
    elif pad[3] == "custom":
        primitives = one(pad, "primitives")
        shape = one(primitives, "gr_poly")
        if len(primitives) != 2 or value(shape, "fill") != "yes":
            raise ValueError("Review custom RF pad")
        poly = Polygon(points(shape))
    else:
        raise ValueError("Unsupported RF pad shape")
    if not poly.is_valid or poly.is_empty:
        raise ValueError("Invalid RF pad geometry")
    return translate(turn(poly, -theta, origin=(0, 0)), x + dx, y + dy)


def arc_path(start, mid, end):
    """Tessellate the arc through the middle point with <= 0.5 µm sagitta."""
    x, y = start
    a, b = mid[0] - x, mid[1] - y
    c, d = end[0] - x, end[1] - y
    det = 2 * (a * d - b * c)
    if abs(det) < 1e-12:
        raise ValueError("Degenerate RF arc")
    u = x + ((a * a + b * b) * d - (c * c + d * d) * b) / det
    v = y + ((c * c + d * d) * a - (a * a + b * b) * c) / det
    radius = math.hypot(x - u, y - v)
    origin = math.atan2(y - v, x - u)
    sweep = (math.atan2(end[1] - v, end[0] - u) - origin) % math.tau
    if (math.atan2(mid[1] - v, mid[0] - u) - origin) % math.tau > sweep:
        sweep -= math.tau
    steps = max(2, math.ceil(abs(sweep) * math.sqrt(radius / 0.004)))
    if steps > 20000:
        raise ValueError("RF arc tessellation budget exceeded")
    return [
        start,
        *[
            (
                u + radius * math.cos(origin + sweep * i / steps),
                v + radius * math.sin(origin + sweep * i / steps),
            )
            for i in range(1, steps)
        ],
        end,
    ]


def copper(board, nets):
    from shapely.geometry import LineString, Polygon

    tracks = defaultdict(list)
    others = []
    for p in board[1:]:
        if not isinstance(p, list) or p[0] not in (
            "segment",
            "arc",
            "gr_poly",
            "via",
            "zone",
            "gr_line",
            "gr_arc",
        ):
            continue
        n = value(p, "net")
        if n in nets and (
            value(p, "layer") != "F.Cu"
            or p[0] not in ("arc", "segment", "gr_poly")
            or not value(p, "uuid")
        ):
            raise ValueError("Unexpected signal layer or primitive: " + str(n))
        if value(p, "layer") != "F.Cu" or p[0] not in ("arc", "segment", "gr_poly"):
            continue
        if p[0] == "gr_poly":
            if value(p, "fill") != "yes":
                if n in nets:
                    raise ValueError("Unfilled signal polygon")
                continue
            shape = Polygon(points(p))
            width = None
        else:
            a, b = (point(one(p, field)) for field in ("start", "end"))
            width = float(value(p, "width"))
            if not 0 < width < 100:
                raise ValueError("Nonpositive track width")
            path = arc_path(a, point(one(p, "mid")), b) if p[0] == "arc" else [a, b]
            shape = LineString(path).buffer(width / 2, quad_segs=32)
        if not shape.is_valid or shape.is_empty:
            if n in nets:
                raise ValueError("Invalid signal copper")
            continue
        if n in nets:
            tracks[n].append(
                (shape, dict(kind=p[0], uuid=value(p, "uuid"), width_mm=width))
            )
        else:
            others.append((shape, n))
    return tracks, others


def fills(board):
    from shapely.geometry import Polygon
    from shapely import union_all

    grouped = defaultdict(list)
    for zone in children(board, "zone"):
        for filled in children(zone, "filled_polygon"):
            layer = value(filled, "layer", value(zone, "layer"))
            # A KiCad filled polygon may contain coincident bridges to holes.
            poly = Polygon(points(filled)).buffer(0)
            if not poly.is_empty:
                grouped[(layer, value(zone, "net"))].append(poly)
    return {k: union_all(q) for k, q in grouped.items()}


def physical(board, routes, parts, pads):
    from shapely import union_all, get_parts
    from shapely.geometry import Point

    layers = [
        s[1]
        for s in one(board, "layers")[1:]
        if isinstance(s, list) and s[1].endswith(".Cu")
    ]
    if layers != ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]:
        raise ValueError("Review copper layer order")
    nets = [segment["net"] for path in routes for segment in path["segments"]]
    if len(set(nets)) != len(nets):
        raise ValueError("Shared communication and radar nets")
    tracks, others = copper(board, set(nets))
    zones = fills(board)
    layer2 = union_all([s for (layer, _), s in zones.items() if layer == "In1.Cu"])
    plane = zones["In2.Cu", "GND"]
    ids = [item["uuid"] for entries in tracks.values() for _, item in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate RF copper ID")
    ground = union_all(
        [zones["F.Cu", "GND"], *(poly for poly, net in others if net == "GND")]
    )
    vias = []
    for via in children(board, "via"):
        xy = at(via)[:2]
        disc = Point(xy).buffer(float(value(via, "size")) / 2)
        net = value(via, "net")
        others.append((disc, net))
        if (
            net == "GND"
            and value(via, "uuid")
            and one(via, "layers")[1:] == ["F.Cu", "B.Cu"]
            and plane.intersects(disc)
        ):
            vias.append((xy, disc, value(via, "uuid")))

    def pad(key):
        return pad_shape(parts[key.rsplit(".", 1)[0]], pads[key])

    drawn = []
    for path in routes:
        for seg in path["segments"]:
            traces = tracks[seg["net"]]
            if not traces:
                raise ValueError("Missing RF copper " + seg["net"])
            faces = [g for g, _ in traces] + [pad(k) for k in seg["pins"]]
            joined = union_all(faces)
            if joined.geom_type != "Polygon" or not joined.is_valid:
                raise ValueError("Disconnected signal copper " + seg["net"])
            if any(joined.intersects(g) for g, _ in others) or joined.intersects(
                ground
            ):
                raise ValueError("Unexpected top-side copper contact " + seg["net"])
            if any(joined.intersects(g) for _, g in drawn):
                raise ValueError("Two RF networks touch")
            drawn.append((seg["net"], joined))
            seg["copper"] = [meta for g, meta in traces]
            seg["pad_centers_mm"] = {
                k: [round(z, 6) for z in pad(k).centroid.coords[0]] for k in seg["pins"]
            }
            seg["connected"] = True
            seg["inner1_copper_fraction"] = round(
                joined.intersection(layer2).area / joined.area, 6
            )
            seg["inner2_ground_fraction"] = round(
                joined.intersection(plane).area / joined.area, 6
            )
        for cap in path["returns"]:
            contact = pad(cap["pin"])
            islands = [s for s in get_parts(ground) if contact.intersects(s)]
            linked = [
                (round(contact.centroid.distance(Point(pt)), 6), uid, pt)
                for pt, disk, uid in vias
                if any(island.intersects(disk) for island in islands)
            ]
            if not linked:
                raise ValueError("No connected GND via to L3 for " + cap["pin"])
            dist, uid, pt = min(linked)
            cap.update(
                via_id=uid,
                via_mm=list(pt),
                center_distance_mm=dist,
                reference_layer="In2.Cu",
            )
    return drawn
