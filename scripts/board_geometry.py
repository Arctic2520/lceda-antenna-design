"""JLCEDA board contours and physical copper, in mm. Positive Y points down."""

from dataclasses import dataclass, field
import math

from shapely import Point, Polygon, LineString, box, union_all, STRtree
from shapely import affinity as tr
from shapely.errors import GEOSException

from board_inputs import number, require, record_id, text
from product import UNIT

ALL = 12
TOL = 0.002
EPS = 1e-7
COPPER = {1, 2, *range(15, 47)}
CONDUCTIVE = {"PAD", "LINE", "VIA", "FILL", "POURED", "TEARDROP", "POLY"}
IGNORE = {
    "META",
    "ATTR",
    "LAYER",
    "LAYER_PHYS",
    "CANVAS",
    "PREFERENCE",
    "ACTIVE_LAYER",
    "PRIMITIVE",
    "RULE",
    "RULE_TEMPLATE",
    "RULE_SELECTOR",
    "NET",
    "PAD_NET",
    "SILK_OPTS",
    "D3_ATTRIBUTE",
    "PANELIZE",
    "COMPONENT",
    "ELE_PLACEHOLDER",
    "POURED",
    "STRING",
    "TEXT",
    "DIMENSION",
}
ERRORS = (KeyError, ArithmeticError, ValueError, IndexError, TypeError, GEOSException)


def xy(x, y, unit=UNIT):
    return number(x) * unit, -number(y) * unit


def positive(n):
    require(number(n) > 0, "invalid_size")
    return number(n)


def steps(r, angle):
    # Bound the sagitta of a chord, also near half circles and closing arcs.
    count = math.ceil(
        abs(angle) / min(math.pi / 24, 2 * math.acos(max(0, 1 - TOL / max(TOL, r))))
    )
    require(count <= 4096, "arc_too_large")
    return max(2, count)


def disk(x, y, r):
    return Point(x, y).buffer(positive(r), quad_segs=steps(r, math.pi / 2))


def rounded(w, h, r):
    require(0 <= r <= min(w, h) / 2, "corner_radius")
    if r == 0:
        return box(-w / 2, -h / 2, w / 2, h / 2)
    x, y = w / 2 - r, h / 2 - r
    core = (
        Point(0, 0)
        if not x and not y
        else LineString([(-x, -y), (x, y)])
        if not x or not y
        else box(-x, -y, x, y)
    )
    return core.buffer(r, quad_segs=steps(r, math.pi / 2))


def points(path, unit=UNIT):
    """Arc sweeps in input space are signed degrees. Flip the sign with Y."""
    require(isinstance(path, list) and len(path) >= 4, "short_contour")
    pts = [xy(path[0], path[1], unit)]
    i = 2
    while i < len(path):
        angle = 0
        if path[i] == "L":
            i += 1
        elif path[i] == "ARC":
            angle = -math.radians(number(path[i + 1]))
            require(0 < abs(angle) < 2 * math.pi, "unsupported_arc")
            i += 2
        end = xy(path[i], path[i + 1], unit)
        i += 2
        if angle:
            x, y = pts[-1]
            dx, dy = end[0] - x, end[1] - y
            k = 0.5 / math.tan(angle / 2)
            cx, cy = x + dx / 2 - dy * k, y + dy / 2 + dx * k
            radius = math.dist((x, y), (cx, cy))
            require(radius > 0, "empty_arc")
            count = steps(radius, angle)
            start = math.atan2(y - cy, x - cx)
            for j in range(1, count):
                a = start + angle * j / count
                pts.append((cx + radius * math.cos(a), cy + radius * math.sin(a)))
        pts.append(end)
        require(len(pts) <= 100_000, "contour_too_large")
    return pts


def check_area(g):
    require(not g.is_empty and g.is_valid and g.area > EPS, "invalid_contour")
    return g


def contour(path, unit=UNIT):
    require(isinstance(path, list) and path, "empty_contour")
    if path[0] == "R":
        require(len(path) in (5, 6, 7), "rectangle_parameters")
        x, y = xy(*path[1:3], unit)
        w, h = positive(path[3]) * unit, positive(path[4]) * unit
        # Rotated rectangle anchors vary by editor generation.
        require(
            not path[5:6] or number(path[5]) == 0, "unsupported_rectangle_transform"
        )
        radius = number(path[6]) * unit if len(path) > 6 else 0
        return tr.translate(rounded(w, h, radius), x + w / 2, y + h / 2)
    if path[0] == "CIRCLE":
        require(len(path) == 4, "circle_parameters")
        return disk(*xy(*path[1:3], unit), positive(path[3]) * unit)
    return check_area(Polygon(points(path, unit)))


def compound(paths, unit=UNIT):
    """Disjoint islands and nested negative rings. Reject ambiguous overlaps."""
    require(isinstance(paths, list) and paths, "missing_paths")
    if not isinstance(paths[0], list):
        return contour(paths, unit)
    shapes = [contour(p, unit) for p in paths]
    result = shapes[0]
    for g in shapes[1:]:
        require(
            g.disjoint(result) or result.covers(g) or g.covers(result), "ring_overlap"
        )
        result = result.symmetric_difference(g)
    return check_area(result)


def board_shape(rows):
    profiles = [
        r.get("path") for k, _, r in rows if k == "POLY" and r.get("layerId") == 11
    ]
    require(profiles, "outline_missing")
    rings = sorted((contour(p) for p in profiles), key=lambda p: -p.area)
    outside = rings[0]
    for hole in rings[1:]:
        require(outside.contains_properly(hole), "multiple_or_touching_outlines")
        outside = outside.difference(hole)
    require(outside.geom_type == "Polygon", "ambiguous_outline")
    return check_area(outside)


def layers(rows):
    stack = {}
    enabled = set()
    mentioned = set()
    for k, i, r in rows:
        n = r.get("layerId")
        if k == "LAYER_PHYS":
            key = int(record_id(i, k)[0])
            if key in COPPER:
                require(key not in stack, "duplicate_layer")
                stack[key] = number(r.get("zIndex"))
        elif n in COPPER:
            if k == "LAYER":
                if r.get("use") is True:
                    enabled.add(n)
            elif k not in IGNORE:
                mentioned.add(n)
    active = enabled | set(stack) | mentioned | {1, 2}
    ordered = sorted(
        active, key=lambda i: (stack.get(i, 0 if i == 1 else 1e11 if i == 2 else i), i)
    )
    verified = (
        set(stack) == active
        and len(set(stack.values())) == len(stack)
        and ordered[0] == 1
        and ordered[-1] == 2
    )
    return tuple(ordered), verified


@dataclass
class Feature:
    key: str
    kind: str
    layers: tuple
    shape: object
    net: str = ""
    ref: str = ""
    terminal: str = ""
    axis: object = None
    width: float = 0
    hole: object = None
    through: bool = False
    index: int = -1

    @property
    def electrical(self):
        return self.kind in CONDUCTIVE and bool(self.net)


@dataclass
class Scene:
    outline: object
    order: tuple
    verified: bool
    features: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    origin: tuple = (0, 0)

    def note(self, code, key="", layer=None):
        self.issues.append(dict(code=code, id=text(key), layer=layer))

    def add(self, f):
        require(len(self.features) < 40_000, "too_many_features")
        require(f.layers and all(i in self.order for i in f.layers), "unresolved_layer")
        f.shape = check_area(f.shape)
        f.index = len(self.features)
        self.features.append(f)


def _pad(r):
    center = xy(r["centerX"], r["centerY"])
    spec = r["defaultPad"]
    kind = spec["padType"]
    if kind == "POLYGON":
        shape = compound(spec["path"])
        require(
            shape.covers(Point(*center)) and not r.get("padAngle"),
            "polygon_pad_transform",
        )
    else:
        w, h = positive(spec["width"]) * UNIT, positive(spec["height"]) * UNIT
        if kind == "RECT":
            radius = number(spec.get("radius", 0) or 0)

            require(radius == 0, "unsupported_pad_radius")
            shape = rounded(w, h, 0)
        elif kind == "ELLIPSE":
            shape = tr.scale(disk(0, 0, 1), w / 2, h / 2, origin=(0, 0))
        elif kind == "OVAL":
            shape = rounded(w, h, min(w, h) / 2)
        else:
            raise ValueError("unknown_pad_shape")
        shape = tr.rotate(shape, -number(r.get("padAngle", 0)), origin=(0, 0))
        shape = tr.translate(shape, *center)
    cut = None
    if r.get("hole"):
        hole = r["hole"]
        w, h = positive(hole["width"]) * UNIT, positive(hole["height"]) * UNIT
        require(hole["holeType"] in ("ROUND", "SLOT"), "unknown_drill")
        cut = rounded(w, h, min(w, h) / 2)
        cut = tr.rotate(
            cut,
            -number(r.get("padAngle", 0)) - number(r.get("relativeAngle", 0) or 0),
            origin=(0, 0),
        )
        cut = tr.translate(cut, *center)
    # Native Gerber flashes use centerX/Y. Do not add the library rounding
    # residue a second time. Larger offsets and layer overrides require review.
    residual = (
        math.hypot(
            number(r.get("padOffsetX", 0) or 0), number(r.get("padOffsetY", 0) or 0)
        )
        * UNIT
    )
    require(not r.get("specialPad") and residual <= 0.0005, "special_pad")
    return shape, cut


def _transform(g, component):
    if component.get("layerId") == 2:
        g = tr.scale(g, 1, -1, origin=(0, 0))
    return tr.translate(
        tr.rotate(g, -number(component.get("angle", 0)), origin=(0, 0)),
        *xy(component["x"], component["y"]),
    )


def pad_feature(scene, r, key, net, part=None):
    shape, hole = _pad(r)
    layer = r["layerId"]
    ref = terminal = ""
    if part:
        placement = part["position"]
        require(placement["layerId"] in (1, 2) and layer in (1, 2, ALL), "pad_layer")
        ref = part["ref"]
        terminal = ref + "." + text(r.get("num"))
        shape = _transform(shape, placement)
        if hole is not None:
            hole = _transform(hole, placement)
        if layer != ALL and placement["layerId"] == 2:
            layer = 3 - layer
    through = layer == ALL and hole is not None and r.get("plated") is True
    if layer == ALL and not through:
        scene.note("unverified_multilayer_pad", key, layer)
        net = ""
    return Feature(
        key,
        "PAD",
        scene.order if layer == ALL else (layer,),
        shape,
        net,
        ref,
        terminal,
        hole=hole,
        through=through,
    )


def poured(fill, preview=False):
    # The POURED record uses ten mil per coordinate. A POUR is only an outline.
    unit = 10 * UNIT
    paths = fill["path"]
    width = number(fill.get("strokeWidth", 0)) * unit
    if fill["fill"] is True:
        loops = [
            Polygon(points(path, unit))
            if preview and isinstance(path[0], (int, float))
            else contour(path, unit)
            for path in paths
        ]
        require(loops and width >= 0, "invalid_pour")
        g = Polygon(loops[0].exterior.coords, [q.exterior.coords for q in loops[1:]])
        if preview:
            cleaned = g.buffer(0)
            require(abs(cleaned.area - g.area) < 0.0001, "invalid_pour")
            check_area(cleaned)
            g = cleaned
        else:
            check_area(g)
        return g.buffer(width / 2) if width else g
    require(width > 0 and fill["fill"] is False, "invalid_pour_stroke")
    return union_all([LineString(points(p, unit)).buffer(width / 2) for p in paths])


def primitive(scene, k, key, r, actual):
    layer = r.get("layerId")
    n = text(r.get("netName"))
    targets = scene.order if layer == ALL else (layer,)
    if k in ("STRING", "TEXT") and layer in (*scene.order, ALL):
        scene.note("copper_text_unresolved", key, layer)
        return
    if k in IGNORE or (k == "POLY" and layer == 11):
        return
    if k == "VIA":
        require(
            r.get("viaType", "NORMAL") == "NORMAL"
            and not any(
                r.get(q)
                for q in ("startLayer", "endLayer", "startLayerId", "endLayerId")
            ),
            "buried_via",
        )
        x, y = xy(r["centerX"], r["centerY"])
        hole = positive(r["holeDiameter"]) * UNIT / 2
        ring = positive(r["viaDiameter"]) * UNIT / 2
        require(hole < ring, "invalid_ring")
        scene.add(
            Feature(
                key,
                k,
                scene.order,
                disk(x, y, ring),
                n,
                hole=disk(x, y, hole),
                through=True,
            )
        )
    elif k == "PAD":
        scene.add(pad_feature(scene, r, key, n))
    elif layer not in (*scene.order, ALL):
        if layer == 11 or layer in COPPER or layer is None:
            scene.note("unsupported_primitive", key, layer)
    elif k == "LINE":
        axis = LineString([xy(r["startX"], r["startY"]), xy(r["endX"], r["endY"])])
        width = positive(r["width"]) * UNIT
        require(axis.length > EPS and layer != ALL, "invalid_track")
        scene.add(
            Feature(key, k, targets, axis.buffer(width / 2), n, axis=axis, width=width)
        )
    elif k == "POLY":
        path = r["path"]
        width = positive(r["width"]) * UNIT
        if path[0] in ("R", "CIRCLE"):
            shape = contour(path).boundary.buffer(width / 2)
        else:
            shape = LineString(points(path)).buffer(width / 2)
        scene.add(Feature(key, k, targets, shape, n))
    elif k == "POUR":
        filled = actual.get(key, [])
        expected = compound(r["path"])
        # Preserve the planned area as an exclusion even where the current
        # pour is empty. Only saved positive copper contributes to a return.
        scene.add(Feature(key, "POUR_PLAN", targets, expected, n))
        if not filled:
            scene.note("pour_not_built", key, layer)
            return
        for j, part in enumerate(filled):
            kind = "POURED"
            try:
                g = poured(part)
            except ValueError:
                # A preview of a self-intersection never proves electrical contact.
                g = poured(part, preview=True)
                kind = "POUR_PREVIEW"
                scene.note("invalid_pour_preview", key, layer)
            require(
                expected.buffer(0.03 + number(r.get("width", 0)) * UNIT).covers(g),
                "pour_scale_or_extent",
            )
            scene.add(Feature(key + "#" + str(j), kind, targets, g, n))
    elif k in ("FILL", "REGION", "TEARDROP"):
        g = compound(r["path"])
        if r.get("isBridgingCopper") or r.get("networkList"):
            scene.note("net_bridge", key, layer)
            k = "BRIDGE"
        if k == "FILL" and (r.get("fillStyle") != "SOLID" or layer == ALL):
            k = "EXCLUSION"
            if layer != ALL or n:
                scene.note("non_solid_fill", key, layer)
        scene.add(Feature(key, k, targets, g, n))
    elif k not in ("GROUP", "RULE_CLASS", "MEASURE", "DIMENSION"):
        scene.note("unsupported_primitive", key, layer)


def build(board, parts):
    outline = board_shape(board.rows)
    order, verified = layers(board.rows)
    scene = Scene(outline, order, verified, origin=outline.bounds[:2])
    if not verified:
        scene.note("stack_unverified")
    actual = {}
    for k, i, r in board.rows:
        if k == "POURED":
            key = text(record_id(i, k)[0])
            require(key not in actual, "duplicate_pour")
            actual[key] = r.get("pourFill")
    if actual.keys() - {text(i) for k, i, _ in board.rows if k == "POUR"}:
        scene.note("orphan_poured")
    for k, i, r in board.rows:
        try:
            primitive(scene, k, text(i), r, actual)
        except ERRORS:
            code = (
                "unresolved_" + k.lower()
                if k in (CONDUCTIVE | {"REGION", "POUR"})
                else "unsupported_primitive"
            )
            scene.note(code, i, r.get("layerId"))
    for ref, p in parts.items():
        shapes = []
        for pid, r in p["pads"]:
            key = ref + ":" + pid
            try:
                pad = pad_feature(
                    scene, r, key, p["pins"].get(text(r.get("num")), ""), p
                )
                scene.add(pad)
                shapes.append(pad.shape)
            except ERRORS:
                scene.note("unsupported_pad", key)
        if not shapes:
            scene.note("unknown_footprint", ref)
        placement = p["position"]
        for k, i, r in board.footprints.get(p["footprint"], []):
            level = r.get("layerId")
            if k == "PAD" or k in IGNORE - {"STRING", "TEXT"}:
                continue
            if level not in (11, 48, ALL, *COPPER):
                continue
            key = ref + ":" + text(i)
            try:
                if level == 48 and k in ("POLY", "FILL"):
                    # JLCEDA component shape can extend well beyond the pads.
                    shapes.append(_transform(compound(r["path"]), placement))
                elif (
                    level == ALL
                    and k == "FILL"
                    and not r.get("netName")
                    and r.get("fillStyle") == "SOLID"
                ):
                    shape = _transform(compound(r["path"]), placement)
                    scene.add(Feature(key, "EXCLUSION", order, shape, ref=ref))
                    shapes.append(shape)
                elif k == "REGION" and level in (*order, ALL):
                    shape = _transform(compound(r["path"]), placement)
                    if level in (1, 2) and placement["layerId"] == 2:
                        level = 3 - level
                    scene.add(
                        Feature(
                            key,
                            "REGION",
                            order if level == ALL else (level,),
                            shape,
                            ref=ref,
                        )
                    )
                else:
                    scene.note("footprint_geometry_unresolved", key, level)
            except ERRORS:
                scene.note("footprint_geometry_unresolved", key, level)
        if shapes:
            # Reserve the whole body and pad envelope, never just the origin.
            layer = placement["layerId"]
            geom = union_all(shapes).envelope
            scene.add(Feature(ref, "COMPONENT", (layer,), geom, ref=ref))
    return scene


def rings(poly):
    return [list(poly.exterior.coords), *[list(r.coords) for r in poly.interiors]]


def polygons(g):
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    if g.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [p for q in g.geoms for p in polygons(q)]
    return []


def box_list(g):
    return [round(v, 5) for v in g.bounds]


def outline_segments(scene):
    # Count straight runs, not the tessellation fragments of an arc.
    coords = list(scene.outline.exterior.coords)

    def corner(a, b, c):
        v = (b[0] - a[0], b[1] - a[1])
        w = (c[0] - b[0], c[1] - b[1])
        return abs(v[0] * w[1] - v[1] * w[0]) > EPS or v[0] * w[0] + v[1] * w[1] <= 0

    loop = coords[:-1]
    keep = [
        p
        for j, p in enumerate(loop)
        if corner(loop[j - 1], p, loop[(j + 1) % len(loop)])
    ]
    return list(zip(keep, keep[1:] + keep[:1]))


def _gaps(length, spans):
    last = 0
    for a, b in sorted(spans):
        if a > last + EPS:
            yield last, a
        last = max(b, last)
    if last < length - EPS:
        yield last, length


def edges(scene, span, depth, margin):
    """Project clipped obstacles onto each straight run in its own local basis."""
    require(
        0 < number(span) <= 500
        and 0 < number(depth) <= 500
        and 0 <= number(margin) <= 20,
        "invalid_envelope",
    )
    available = []
    items = scene.features
    tree = STRtree([f.shape for f in items])
    sign = 1 if scene.outline.exterior.is_ccw else -1
    for edge_index, (a, b) in enumerate(outline_segments(scene), 1):
        length = math.dist(a, b)
        if length + EPS < span:
            continue
        require(len(available) < 128, "too_many_edges")
        dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        nx, ny = -dy * sign, dx * sign

        def world(x, y):
            return a[0] + dx * x + nx * y, a[1] + dy * x + ny * y

        def interval(g):
            local = tr.affine_transform(
                g, [dx, dy, nx, ny, -a[0] * dx - a[1] * dy, -a[0] * nx - a[1] * ny]
            )
            return max(0, local.bounds[0]), min(length, local.bounds[2])

        def strip(x=0, x2=length):
            return Polygon(
                [world(x, 0), world(x2, 0), world(x2, depth), world(x, depth)]
            )

        region = strip()
        spans = []
        outline_conflicts = []
        for part in polygons(region.difference(scene.outline.buffer(EPS))):
            if part.area > EPS:
                left, right = interval(part)
                spans.append(
                    (max(0, left - margin - TOL), min(length, right + margin + TOL))
                )
                outline_conflicts.append(box_list(part))
        layers = {i: [] for i in scene.order}
        hits = []
        for index in sorted(tree.query(region.buffer(margin + TOL))):
            f = items[index]
            clipped = f.shape.buffer(margin + TOL).intersection(region)
            if clipped.is_empty:
                continue
            lo, hi = interval(clipped)
            spans.append((lo, hi))
            hits.append(f.index)
            for layer in f.layers:
                layers[layer].append(f.index)
        free = list(_gaps(length, spans))
        windows = []
        for left, right in free:
            if right - left + EPS < span:
                continue
            x = (left + right - span) / 2
            window = strip(x, x + span)
            if scene.outline.buffer(EPS).covers(window):
                windows.append(
                    [[round(x, 6), round(y, 6)] for x, y in window.exterior.coords]
                )
        available.append(
            dict(
                edge=edge_index,
                start=a,
                end=b,
                length_mm=round(length, 5),
                outline_conflicts=outline_conflicts,
                hits=hits,
                layers=layers,
                free_spans_mm=[[round(u, 6), round(q, 6)] for u, q in free],
                max_free_mm=round(max([0, *[q - u for u, q in free]]), 5),
                windows=windows,
                state="blocked"
                if not windows
                else "review"
                if scene.issues
                else "fits_geometry",
            )
        )
    return available
