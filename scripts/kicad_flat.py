"""Read a flat KiCad schematic and named-net PCB without executing board content."""

import json
import math
import re
from collections import defaultdict
from pathlib import Path


def parse(text, kind):
    # Keep quoted atoms and lists distinct; never evaluate source expressions.
    root = []
    stack = [root]
    tokens = re.compile(r'\s+|;[^\n]*|[()]|"(?:\\.|[^"\\])*"|[^\s()";]+')
    end = 0
    for token in tokens.finditer(text):
        if token.start() != end:
            raise ValueError("Malformed KiCad token")
        end = token.end()
        atom = token[0]
        if atom.isspace() or atom.startswith(";"):
            continue
        if atom == "(":
            if len(stack) > 96:
                raise ValueError("Excessive KiCad nesting")
            node = []
            stack[-1].append(node)
            stack.append(node)
        elif atom == ")":
            if len(stack) == 1 or not stack[-1] or not isinstance(stack[-1][0], str):
                raise ValueError("Malformed KiCad record")
            stack.pop()
        else:
            stack[-1].append(json.loads(atom) if atom[0] == '"' else atom)
    if (
        end != len(text)
        or len(stack) != 1
        or len(root) != 1
        or not isinstance(root[0], list)
        or root[0][0] != kind
    ):
        raise ValueError("Expected one " + kind + " document")
    return root[0]


def document(file, kind):
    file = Path(file)
    if file.stat().st_size > 32_000_000:
        raise ValueError("Document exceeds flat-board inspection budget")
    return parse(file.read_text(encoding="utf-8-sig"), kind)


def children(node, name):
    return [x for x in node[1:] if isinstance(x, list) and x[0] == name]


def one(node, name, optional=False):
    items = children(node, name)
    if not items and optional:
        return None
    if len(items) != 1:
        raise ValueError("Expected one " + name + " in " + str(node[0]))
    return items[0]


def value(node, name, default=None):
    child = one(node, name, True)
    if child is None:
        return default
    if len(child) < 2 or not isinstance(child[1], str):
        raise ValueError("Missing " + name)
    return child[1]


def properties(node):
    values = {}
    for item in children(node, "property"):
        if item[1] in values and item[1] in ("Reference", "Footprint", "Value"):
            raise ValueError("Duplicate identity field")
        values[item[1]] = item[2]
    return values


def point(node):
    x, y = float(node[1]), float(node[2])
    if not max(abs(x), abs(y)) < 100000 or not math.isfinite(y):
        raise ValueError("Invalid KiCad location")
    return (x, y)


def at(node):
    pose = one(node, "at")
    return (*point(pose), float(pose[3]) if len(pose) > 3 else 0.0)


def rotate(x, y, degrees):
    theta = math.radians(degrees)
    return (
        x * math.cos(theta) + y * math.sin(theta),
        -x * math.sin(theta) + y * math.cos(theta),
    )


def points(node):
    return [point(p) for p in children(one(node, "pts"), "xy")]


def coord(x, y):
    # Integer nanometres make collinearity independent of binary rounding.
    return round(x * 1e6), round(y * 1e6)


def schematic(doc):
    if any(
        children(doc, k)
        for k in ("sheet", "bus", "bus_entry", "hierarchical_label", "netclass_flag")
    ):
        raise ValueError("Use a flat schematic with explicit wire connections")
    library = {}
    for definition in children(one(doc, "lib_symbols"), "symbol"):
        if definition[1] in library:
            raise ValueError("Ambiguous symbol")
        library[definition[1]] = definition
    pins = {}
    named = []
    components = {}
    for symbol in children(doc, "symbol"):
        props = properties(symbol)
        ref = props["Reference"]
        lib_id = value(symbol, "lib_id")
        definition = library[lib_id]
        power = one(definition, "power", True) is not None
        if ref in components:
            raise ValueError("Duplicate designator " + ref)
        components[ref] = dict(
            library=lib_id,
            footprint=props.get("Footprint"),
            value=props.get("Value", ""),
            fitted=value(symbol, "dnp", "no") == "no",
            uuid=value(symbol, "uuid"),
        )
        x, y, angle = at(symbol)
        mirror = value(symbol, "mirror")
        if (
            angle % 90
            or mirror not in (None, "x", "y")
            or value(symbol, "unit", "1") != "1"
        ):
            raise ValueError("Unsupported symbol transform")
        for body in children(definition, "symbol"):
            if not re.search(r"_[01]_[01]$", body[1]):
                raise ValueError("Multi-unit symbols need review")
            for pin in children(body, "pin"):
                dx, dy, _ = at(pin)
                a, b = rotate(dx, -dy, angle)
                pt = coord(
                    x + (-a if mirror == "y" else a), y + (-b if mirror == "x" else b)
                )
                key = ref + "." + value(pin, "number")
                if power:
                    named.append((props["Value"], pt))
                    continue
                if key in pins:
                    raise ValueError("Stacked schematic pin " + key)
                pins[key] = (pt, value(pin, "name", ""))
    for name in ("label", "global_label"):
        named.extend((n[1], coord(*at(n)[:2])) for n in children(doc, name))
    segments = []
    anchors = set(p[0] for p in pins.values()) | {p for _, p in named}
    anchors.update(coord(*at(n)[:2]) for n in children(doc, "junction"))
    for wire in children(doc, "wire"):
        pts = [coord(*xy) for xy in points(wire)]
        if len(pts) < 2:
            raise ValueError("Empty schematic wire")
        anchors.update(pts)
        segments.extend(zip(pts, pts[1:]))
    if len(anchors) * len(segments) > 20_000_000:
        raise ValueError("Sheet exceeds flat RF trace budget")
    parent = {p: p for p in anchors}

    def find(p):
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    # Interior crossings without a junction are not connected in a schematic.
    for start, end in segments:
        a, b = start
        c, d = end
        for x, y in anchors:
            if (
                min(a, c) <= x <= max(a, c)
                and min(b, d) <= y <= max(b, d)
                and (c - a) * (y - b) == (d - b) * (x - a)
            ):
                parent[find((x, y))] = find(start)
    labels = {}
    for name, pt in named:
        if name in labels:
            parent[find(pt)] = find(labels[name])
        else:
            labels[name] = pt
    signals = defaultdict(set)
    for name, pt in named:
        signals[find(pt)].add(name)
    connected = defaultdict(list)
    for key, (pt, _) in pins.items():
        connected[find(pt)].append(key)
    return components, {
        k: dict(
            name=name,
            at_mm=[u / 1e6 for u in pt],
            labels=sorted(signals[find(pt)]),
            pins=sorted(connected[find(pt)]),
        )
        for k, (pt, name) in pins.items()
    }
