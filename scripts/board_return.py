"""Geometric RF path and return checks. No impedance or radiation inference."""

from collections import defaultdict

from shapely import LineString, STRtree, union_all, GeometryCollection, line_merge

from board_geometry import EPS, TOL, box_list, polygons
from board_schematic import Connections
from board_inputs import require, number


def joined(a, b):
    """A point touch alone cannot establish a conducting joint."""
    contact = a.intersection(b)
    return contact.area > EPS or contact.length > TOL


class Copper:
    """Intersect actual copper per layer, splitting islands at slots and drills."""

    def __init__(self, scene, relevant):
        self.scene = scene
        self.by_terminal = defaultdict(list)
        self.by_net = defaultdict(list)
        self.by_feature = defaultdict(list)
        self.conflicts = defaultdict(set)
        self.nodes = []
        self.topology = defaultdict(list)
        self.ground = {}
        self.cuts = set()
        drills = [f.hole for f in scene.features if f.hole is not None]
        drill_index = STRtree(drills)
        clearance = [f.shape for f in scene.features if f.kind == "EXCLUSION"]
        substrate = (
            scene.outline.difference(union_all(clearance))
            if clearance
            else scene.outline
        )
        self.substrate = substrate
        # Keep foreign copper for overlap detection. No bounding box is ever
        # used to prove a contact or the existence of a ground plane.
        for f in scene.features:
            if f.terminal:
                self.by_terminal[f.terminal].append(f)
            if not f.electrical and f.kind not in (
                "PAD",
                "LINE",
                "FILL",
                "VIA",
                "POURED",
                "BRIDGE",
                "TEARDROP",
                "POLY",
            ):
                continue
            self.by_net[f.net].append(f)
            if f.net not in relevant:
                for layer in f.layers:
                    self.topology[layer].append((f.index, None, f.shape))
                continue
            metal = f.shape.intersection(substrate)
            if not substrate.buffer(EPS).covers(f.shape):
                self.cuts.add(f.index)
            holes = [
                drills[int(i)] for i in drill_index.query(metal, predicate="intersects")
            ]
            if holes:
                metal = metal.difference(union_all(holes))
            pieces = polygons(metal)
            if not pieces or (f.through and len(pieces) != 1):
                self.cuts.add(f.index)
            for layer in f.layers:
                for island in pieces:
                    if island.area <= EPS:
                        continue
                    node = len(self.nodes)
                    self.nodes.append((f, layer, island))
                    self.by_feature[f.index].append(node)
                    self.topology[layer].append((f.index, node, island))
        self.links = Connections(len(self.nodes))
        for idx, nodes in self.by_feature.items():
            if scene.features[idx].through and idx not in self.cuts:
                for n in nodes[1:]:
                    self.links.join(n, nodes[0])
        for layer, group in self.topology.items():
            tree = STRtree([g for _, _, g in group])
            for ix, (idx, node, g) in enumerate(group):
                if node is None:
                    continue
                f = scene.features[idx]
                for j in tree.query(g, predicate="intersects"):
                    other, n2, g2 = group[j]
                    if idx == other or n2 is not None and j < ix:
                        continue
                    if not joined(g, g2):
                        continue
                    if n2 is not None and scene.features[other].net == f.net:
                        self.links.join(node, n2)
                    else:
                        self.conflicts[idx].add((other, layer))
                        self.conflicts[other].add((idx, layer))

    def roots(self, f):
        return {self.links.find(n) for n in self.by_feature[f.index]}

    def plane(self, layer, ground, root):
        key = (layer, ground, root)
        if key not in self.ground:
            self.ground[key] = union_all(
                [
                    g
                    for i, (f, ly, g) in enumerate(self.nodes)
                    if ly == layer
                    and f.net == ground
                    and f.kind in ("FILL", "POURED")
                    and self.links.find(i) == root
                ]
            )
        return self.ground[key]

    def terminals(self, pads):
        features = []
        roots = set()
        missing = []
        for token in pads:
            matches = self.by_terminal[token]
            if len(matches) != 1 or len(self.roots(matches[0])) != 1:
                missing.append(token)
                continue
            features.extend(matches)
            roots.update(self.roots(matches[0]))
        return features, roots, missing


def adjacent(scene, layer):
    if not scene.verified:
        return None
    if layer == scene.order[0]:
        return scene.order[1]
    if layer == scene.order[-1]:
        return scene.order[-2]
    return None


def check(scene, paths, *, margin=0.10, stitch_mm=1.5, launch_mm=0.4):
    """Return independent checks for each RF source. Never infer an inner reference."""
    require(
        0 <= number(margin) <= 5
        and 0 < number(stitch_mm) <= 10
        and 0 < number(launch_mm) <= 2,
        "invalid_review_limits",
    )
    if not paths:
        return []
    nets = {s["net"] for path in paths for s in path["steps"]} | {
        p["ground"] for p in paths if p["ground"]
    }
    cu = Copper(scene, nets)
    return [_check(cu, p, margin, stitch_mm, launch_mm) for p in paths]


def matching_order(cu, path):
    """Prove contact order on a single unbranched trace between the series pads."""
    step = path["steps"][1]
    refs = [path["protected"][1], path["protected"][2], *path["candidates"][:2]]
    pads, roots, absent = cu.terminals(step["pads"])
    by_ref = {f.ref: f for f in pads}
    tracks = [f for f in cu.by_net[step["net"]] if f.kind == "LINE"]
    layers = {layer for f in [*tracks, *pads] for layer in f.layers}
    if (
        absent
        or len(roots) != 1
        or len(pads) != 4
        or set(by_ref) != set(refs)
        or len(layers) != 1
        or not tracks
        or any(f.through for f in cu.by_net[step["net"]])
    ):
        return None
    route = line_merge(union_all([t.axis for t in tracks]))
    if route.geom_type != "LineString" or route.is_ring or not route.is_simple:
        return None
    intervals = []
    for ref in refs:
        cut = route.intersection(by_ref[ref].shape)
        if cut.is_empty or cut.geom_type != "LineString" or cut.length <= TOL:
            return None
        intervals.append(sorted(float(route.project(pt)) for pt in cut.boundary.geoms))
    if intervals[-1][0] < intervals[0][0]:
        intervals = [[route.length - b, route.length - a] for a, b in intervals]
    ordered = sorted(zip(intervals, refs))
    if (
        intervals[0][0] > TOL
        or route.length - intervals[-1][1] > TOL
        or any(u[0][1] + TOL >= v[0][0] for u, v in zip(ordered, ordered[1:]))
    ):
        return None
    return dict(
        expected=refs,
        consistent=[ref for _, ref in ordered] == refs,
        net=step["net"],
        layer=tracks[0].layers[0],
        contacts=[
            dict(
                ref=r, feature=by_ref[r].index, start_mm=round(a, 5), end_mm=round(b, 5)
            )
            for (a, b), r in ordered
        ],
    )


def _check(cu, path, margin, stitch_mm, launch_mm):
    scene = cu.scene
    issues = []
    seen = set()

    def issue(code, features=(), **details):
        ids = sorted(set(f.index for f in features))
        key = code, tuple(ids), str(details)
        if key not in seen:
            issues.append(dict(code=code, features=ids, **details))
            seen.add(key)

    if not scene.verified:
        issue("stack_unverified")
    order = None
    order_status = "not_evaluated"
    if path["candidates"]:
        order = matching_order(cu, path)
        if order is None:
            order_status = "unverified"
            issue("matching_order_unverified", cu.by_net[path["steps"][1]["net"]])
        elif not order["consistent"]:
            order_status = "conflict"
            issue(
                "matching_order_conflict",
                [scene.features[c["feature"]] for c in order["contacts"]],
                net=order["net"],
                expected=order["expected"],
                observed=[c["ref"] for c in order["contacts"]],
            )
        else:
            order_status = "verified"
            path["basis"] = "topology_package_and_trace_order"
    ground = path["ground"]
    ground_pads, g_roots, absent = cu.terminals(path["grounds"])
    if (
        not path.get("chip_grounds")
        or not ground
        or absent
        or len(g_roots) != 1
        or not ground_pads
    ):
        issue(
            "ground_not_continuous", ground_pads, missing=absent, islands=len(g_roots)
        )
    root = (
        next(iter(g_roots))
        if len(g_roots) == 1 and ground and not absent and path.get("chip_grounds")
        else None
    )
    legs = []
    transitions = []
    spans = []

    def overlaps(f):
        for other, layer in sorted(cu.conflicts[f.index]):
            item = scene.features[other]
            issue(
                "foreign_contact",
                [f, item],
                layer=layer,
                nets=sorted([f.net, item.net]),
            )

    for f in ground_pads:
        overlaps(f)
    for step in path["steps"]:
        n = step["net"]
        pads, roots, missing = cu.terminals(step["pads"])
        features = cu.by_net.get(n, [])
        tracks = [f for f in features if f.kind == "LINE"]
        vias = [f for f in features if f.through]
        ids = [f.index for f in features]
        joined_ends = len(roots) == 1 and len(pads) >= 2 and not missing
        if not joined_ends:
            issue("feed_open", pads, missing=missing, net=n, islands=len(roots))
        if not tracks:
            issue("trace_geometry_missing", pads, net=n)
        dangling = []
        for f in features:
            overlaps(f)
            if f.index in cu.cuts:
                issue("signal_outside_substrate", [f], net=n)
            if not cu.roots(f) or not cu.roots(f).issubset(roots):
                dangling.append(f)
            if f.kind not in ("PAD", "LINE", "VIA", "TEARDROP"):
                issue("rf_copper_needs_review", [f], net=n)
        if dangling:
            issue("isolated_signal_copper", dangling, net=n)
        legs.append(
            dict(
                net=n,
                pads=step["pads"],
                features=ids,
                islands=len(roots),
                connected=joined_ends,
                track_length_mm=round(sum(t.axis.length for t in tracks), 6),
            )
        )
        for track in tracks:
            ly = track.layers[0]
            ref = adjacent(scene, ly)
            if ref is None:
                issue("reference_layer_unknown", [track], layer=ly)
                continue
            # Explicitly report the excluded launch disks. Do not treat the
            # expected anti-pad of a signal via as a split in a reference plane.
            launches = [
                via.shape.centroid.buffer(launch_mm)
                for via in vias
                if via.shape.intersects(track.shape)
            ]
            window = track.axis.buffer(track.width / 2 + margin, cap_style="flat")
            if launches:
                window = window.difference(union_all(launches))
            if window.area < EPS:
                issue("launch_only", [track], layer=ly)
                continue
            plane = (
                cu.plane(ref, ground, root)
                if root is not None
                else GeometryCollection()
            )
            missing_area = window.difference(plane)
            uncovered = missing_area.area
            ok = uncovered <= EPS
            gap_boxes = [box_list(g) for g in polygons(missing_area) if g.area > EPS][
                :32
            ]
            spans.append(
                dict(
                    feature=track.index,
                    net=n,
                    layer=ly,
                    reference=ref,
                    covered=ok,
                    uncovered_mm2=round(uncovered, 7),
                    coverage=round(1 - uncovered / window.area, 7),
                    launch_disks=len(launches),
                    gaps=gap_boxes,
                )
            )
            if not ok:
                issue(
                    "reference_gap" if not plane.is_empty else "reference_not_proven",
                    [track],
                    layer=ref,
                    net=n,
                    uncovered_mm2=round(uncovered, 7),
                    gaps=gap_boxes,
                )
        for via in vias:
            used = sorted({t.layers[0] for t in tracks if joined(t.shape, via.shape)})
            refs = {adjacent(scene, ly) for ly in used}
            options = []
            nearest = None
            min_dist = float("inf")
            if len(used) < 2 or None in refs or root is None:
                issue("via_reference_unknown", [via])
            else:
                for g in cu.by_net[ground]:
                    if not g.through or g.kind != "VIA" or cu.roots(g) != {root}:
                        continue
                    distance = via.shape.centroid.distance(g.shape.centroid)
                    choice = dict(
                        feature=g.index, distance_mm=round(distance, 5), reason=None
                    )
                    if distance < min_dist:
                        nearest = choice
                        min_dist = distance
                    if distance > stitch_mm:
                        choice["reason"] = "outside_radius"
                        continue
                    if g.index in cu.conflicts or g.index in cu.cuts:
                        choice["reason"] = "unverified_barrel"
                        continue
                    # The barrel has to touch both of the actual reference
                    # planes and face the launch without crossing a split.
                    visible = True
                    for ref in refs:
                        plane = cu.plane(ref, ground, root)
                        bridge = LineString(
                            [via.shape.centroid, g.shape.centroid]
                        ).buffer(0.02, cap_style="flat")
                        corridor = bridge.difference(
                            via.shape.centroid.buffer(launch_mm)
                        ).difference(g.hole.buffer(TOL))
                        if (
                            g.shape.intersection(plane).area <= EPS
                            or corridor.area <= EPS
                            or corridor.difference(plane).area > EPS
                        ):
                            visible = False
                    if visible:
                        options.append(
                            dict(feature=g.index, distance_mm=round(distance, 5))
                        )
                    else:
                        choice["reason"] = "reference_discontinuity"
                if not options:
                    issue(
                        "return_via_missing",
                        [via],
                        references=sorted(refs),
                        nearest=nearest,
                    )
            transitions.append(
                dict(
                    feature=via.index,
                    layers=used,
                    references=sorted(r for r in refs if r is not None),
                    stitches=sorted(options, key=lambda x: x["distance_mm"]),
                    nearest=nearest if not options else None,
                )
            )
    for f in cu.by_net.get(ground, []):
        if root is not None and root in cu.roots(f):
            overlaps(f)
    # A component-order conflict must not be presented as a broken ground.
    # A partial signal trace does not prove full-path return coverage.
    codes = {i["code"] for i in issues}
    signal_faults = {
        "feed_open",
        "trace_geometry_missing",
        "signal_outside_substrate",
        "isolated_signal_copper",
        "rf_copper_needs_review",
    }
    return_faults = {
        "ground_not_continuous",
        "stack_unverified",
        "reference_layer_unknown",
        "launch_only",
        "reference_gap",
        "reference_not_proven",
        "via_reference_unknown",
        "return_via_missing",
    }
    signal_nets = {leg["net"] for leg in legs}
    foreign = {n for i in issues if i["code"] == "foreign_contact" for n in i["nets"]}
    signal_ok = bool(legs) and not (codes & signal_faults or foreign & signal_nets)
    if codes & return_faults or ground in foreign:
        return_ok = False
    elif not spans or not signal_ok:
        return_ok = None
    else:
        return_ok = True
    return dict(
        source=path["source"],
        signal_passed=signal_ok,
        return_passed=return_ok,
        order_status=order_status,
        role=path["role"],
        legs=legs,
        matching_order=order,
        ground_net=ground,
        ground_pads=[f.index for f in ground_pads],
        ground_islands=len(g_roots),
        reference_spans=spans,
        transitions=transitions,
        issues=issues,
        passed=not issues and bool(legs) and bool(spans),
    )
