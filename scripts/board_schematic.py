"""Cross-probe native symbol pins and PCB pads without guessing from net names."""

from collections import defaultdict
import math

from shapely import LineString, Point, STRtree

from board_inputs import attributes, device, meta, number, require, text

EPS = 1e-5


def place(component, pin):
    """JLCEDA schematic pins are local connection points, not symbol body ends."""
    x, y = number(pin["x"]), number(pin["y"])
    if component.get("isMirror"):
        x = -x
    angle = math.radians(number(component.get("rotation", 0)))
    if component.get("yAxisDirection", "down") != "up":
        angle = -angle
    a, b = math.cos(angle), math.sin(angle)
    if component.get("yAxisDirection", "down") != pin.get("yAxisDirection", "down"):
        y = -y
    return (
        round(number(component["x"]) + a * x - b * y, 6),
        round(number(component["y"]) + b * x + a * y, 6),
    )


class Connections:
    def __init__(self, count):
        self.parent = list(range(count))

    def find(self, i):
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def join(self, i, j):
        a, b = self.find(i), self.find(j)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def _pins(board, rows, sheet, title):
    attrs = attributes(rows)
    symbols = {}
    parts = []
    for kind, i, c in rows:
        if kind != "COMPONENT":
            continue
        i = text(i)
        a = attrs.get(i, {})
        ref = text(a.get("Designator"))
        global_net = text(a.get("Global Net Name"))
        if not ref and not global_net:
            continue
        dev = meta(board.devices.get(a.get("Device"), [])).get("attributes") or {}
        key = a.get("Symbol") or dev.get("Symbol")
        if key not in symbols:
            rs = board.symbols.get(key, [])
            symbols[key] = (
                [(text(j), p) for k, j, p in rs if k == "PIN"],
                attributes(rs),
            )
        pins, pa = symbols[key]
        part = dict(
            ref=ref,
            global_net=global_net,
            uid=text(a.get("Unique ID")),
            id=i,
            sheet=sheet,
            page=title,
            model=device(a, board.devices),
            device=text(a.get("Device")),
            footprint=text(a.get("Footprint") or dev.get("Footprint")),
            symbol=text(key),
            pins=[],
            issues=[],
        )
        if dev.get("Symbol") and dev["Symbol"] != key:
            part["issues"].append("symbol_conflict")
        if (
            dev.get("Footprint")
            and a.get("Footprint")
            and dev["Footprint"] != a["Footprint"]
        ):
            part["issues"].append("footprint_conflict")
        for pid, p in pins:
            if p.get("partId") and c.get("partId") and p["partId"] != c["partId"]:
                continue
            pin = text(pa.get(pid, {}).get("Pin Number"))
            if not pin:
                continue
            part["pins"].append(
                dict(
                    pin=pin,
                    name=text(pa[pid].get("Pin Name")),
                    at=place(c, p),
                    symbol_pin=pid,
                )
            )
        if not part["pins"]:
            part["issues"].append("symbol_pins_missing")
        parts.append(part)
    return parts


def page(board, sheet, title, rows):
    # Labels belong to WIRE, whose physical segments are LINE.lineGroup. An
    # interior crossing is not a junction unless a pin or an endpoint is there.
    symbols = _pins(board, rows, sheet, title)
    parts = [p for p in symbols if p["ref"]]
    flags = [
        (p["global_net"], p["pins"][0]["at"])
        for p in symbols
        if not p["ref"] and p["global_net"] and len(p["pins"]) == 1
    ]
    names = defaultdict(set)
    wires = {text(i) for k, i, r in rows if k == "WIRE"}
    by_wire = defaultdict(list)
    lines = []
    for k, i, r in rows:
        if k == "ATTR" and r.get("key") == "NET" and text(r.get("value")):
            names[text(r.get("parentId"))].add(text(r["value"]))
        elif k == "LINE" and text(r.get("lineGroup")) in wires:
            key = text(r["lineGroup"])
            seg = LineString(
                [(number(r[q + "X"]), number(r[q + "Y"])) for q in ("start", "end")]
            )
            by_wire[key].append(len(lines))
            lines.append((key, seg))
    pins = [(p["ref"], q) for p in parts for q in p["pins"]]
    require(len(pins) + len(lines) <= 50_000, "sheet_too_large")
    net = Connections(len(lines) + len(pins))
    index = STRtree([s for key, s in lines])

    def touch(xy, i):
        point = Point(xy)
        for j in index.query(point, predicate="dwithin", distance=EPS):
            net.join(i, int(j))

    for i, (_, seg) in enumerate(lines):
        for coord in seg.coords:
            touch(coord, i)
    contact = {}
    for i, (ref, pin) in enumerate(pins, len(lines)):
        touch(pin["at"], i)
        net.join(i, contact.setdefault(pin["at"], i))
    flag_nodes = []
    for name, where in flags:
        ix = [
            int(j) for j in index.query(Point(where), predicate="dwithin", distance=EPS)
        ]
        if where in contact:
            ix.append(contact[where])
        for j in ix:
            net.join(j, ix[0])
            flag_nodes.append((name, j))
    nodes = defaultdict(
        lambda: dict(labels=set(), wires=set(), members=set(), broken=False)
    )
    for name, j in flag_nodes:
        nodes[net.find(j)]["labels"].add(name)
    for key, indices in by_wire.items():
        groups = {net.find(j) for j in indices}
        for g in groups:
            nodes[g]["labels"].update(names[key])
            nodes[g]["wires"].add(key)
            if len(groups) > 1:
                nodes[g]["broken"] = True
    for i, (ref, pin) in enumerate(pins, len(lines)):
        g = net.find(i)
        pin["node"] = f"{sheet}:{g}"
        nodes[g]["members"].add((ref, pin["pin"]))
    for i, (_, pin) in enumerate(pins, len(lines)):
        node = nodes[net.find(i)]
        pin.update(
            labels=sorted(node["labels"]),
            wires=sorted(node["wires"]),
            broken=node["broken"],
        )
    return parts, {f"{sheet}:{g}": n["members"] for g, n in nodes.items()}


def compare(board, parts):
    grouped = defaultdict(list)
    members = {}
    for uid, title, rows in board.pages:
        on_page, nodes = page(board, uid, title, rows)
        members.update(nodes)
        for p in on_page:
            grouped[p["ref"]].append(p)
    groups = defaultdict(set)
    for ref, p in parts.items():
        for pin, n in p["pins"].items():
            groups[n].add((ref, pin))
    rows = []
    for ref in sorted(set(grouped) | set(parts)):
        cp = parts.get(ref, {})
        matches = grouped.get(ref, [])
        issues = []
        if not matches:
            issues.append("missing_schematic_component")
        if not cp:
            issues.append("missing_pcb_component")
        if len(matches) > 1:
            # Multi-unit components are safe only for disjoint pin sets and
            # consistent device, footprint and unique identifier evidence.
            for key in ("uid", "device", "footprint", "model"):
                ids = {x[key] for x in matches if x[key]}
                if len(ids) > 1 or (key == "uid" and len(ids) != 1):
                    issues.append("ambiguous_component")
        sch_pins = {}
        for s in matches:
            issues.extend(s["issues"])
            for key in ("uid", "device", "footprint"):
                if cp.get(key) and s[key] and cp[key] != s[key]:
                    issues.append(key + "_conflict")
            for pin in s["pins"]:
                num = pin["pin"]
                if num in sch_pins:
                    issues.append("duplicate_symbol_pin")
                sch_pins[num] = dict(
                    pin,
                    sheet=s["sheet"],
                    page=s["page"],
                    component=s["id"],
                    symbol=s["symbol"],
                )
        footprint = defaultdict(list)
        for i, p in cp.get("pads", []):
            footprint[text(p.get("num"))].append(i)
        for num in sorted(set(cp.get("pins", {})) | set(sch_pins)):
            pin = sch_pins.get(num, {})
            n = cp.get("pins", {}).get(num, "")
            group = members.get(pin.get("node"), set())
            labels = pin.get("labels", [])
            wired = bool(pin.get("wires") or labels) or len(group) > 1
            reasons = set(issues)
            if not pin:
                reasons.add("missing_schematic_pin")
            if not footprint[num]:
                reasons.add("missing_pcb_pad")
            if len(footprint[num]) > 1:
                reasons.add("duplicate_pcb_pad")
            if pin.get("broken"):
                reasons.add("disjoint_wire")
            if len(labels) > 1:
                reasons.add("multiple_wire_labels")
            if n and not wired:
                reasons.add("unwired_symbol_pin")
            if wired and not n:
                reasons.add("unassigned_pad")
            if n and labels and n not in labels:
                reasons.add("net_conflict")
            if wired and n and not group.issubset(groups[n]):
                reasons.add("pin_group_conflict")
            if wired and n and not labels and (len(group) < 2 or group != groups[n]):
                reasons.add("unresolved_wire")
            rows.append(
                dict(
                    ref=ref,
                    pin=num,
                    terminal=f"{ref}.{num}",
                    pcb_id=cp.get("id", ""),
                    pad_ids=footprint[num],
                    net=n,
                    schematic=pin,
                    model=cp.get("model", ""),
                    schematic_model=matches[0]["model"] if matches else "",
                    status="review"
                    if reasons
                    else "matched"
                    if n and wired
                    else "unused",
                    reasons=sorted(reasons),
                )
            )
    return rows
