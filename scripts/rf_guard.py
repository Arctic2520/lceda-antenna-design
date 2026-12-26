"""Read-only single-ended RF checks. Preserve the chip-side CLC network."""

import hashlib
import json
import math
import re
from pathlib import Path
from html import escape

from rf_path import GROUND
from antenna import read

RULES = Path(__file__).resolve().parents[1] / "assets/rf/rules.json"


def needs_review(model):
    return bool(re.search(r"WS63|ESP32[-_ ]?C3|BMH63", str(model), re.I))


def ws63_ports(parts):
    """Only classify chip/package evidence, never infer a module pin from a net name."""
    rule = read(RULES)["WS63"]
    rows = []
    for p in parts:
        texts = (str(p["model"] or ""), str(p["package"] or ""))
        if not any(re.search(r"BMH63|WS63", s, re.I) for s in texts):
            continue
        chip = p["model"] in rule["model"] and p["package"] == rule["package"]
        module = any(re.search("BMH63", s, re.I) for s in texts)
        pin = rule["pin"]
        ref = p["ref"]
        net = p["pins"].get(pin) if chip and not module else None
        usable = (
            isinstance(net, str)
            and net.strip()
            and net.strip().rsplit("/", 1)[-1].upper()
            not in GROUND | {"RFI", "PGND", "NC", "GND_RF"}
            and not net.lower().startswith("unconnected-")
            and net != p["pins"].get("40")
        )
        rows.append(
            dict(
                ref=ref,
                model=p["model"],
                package=p["package"],
                source=ref + "." + pin if usable else None,
                net=net,
                excluded_pin=ref + ".40"
                if chip and p["model"] == "WS63EV100"
                else None,
                reason="module_rf_unverified"
                if module
                else "package_unverified"
                if not chip
                else "schematic_review"
                if usable
                else "rf_pin_unresolved",
            )
        )
    return rows


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


class PathConflict(ValueError):
    def __init__(self, reason, ids, board):
        super().__init__(reason)
        self.ids = sorted(set(ids))
        self.items = [
            dict(
                id=o["id"],
                kind=o["kind"],
                layer=o["layer"],
                net=o["net"],
                **({k: o[k] for k in ("model", "nets") if k in o}),
                box_mm=o["box"],
            )
            for o in board["items"]
            if o["id"] in self.ids
        ]


def _route(board, by_ref, net, start, stop, taps):
    """Check signal contacts on one explicitly routed, top-layer net."""
    refs = [start, *taps, stop]
    pads = {}
    for ref in refs:
        part = by_ref[ref]
        pins = [k for k, name in part["pins"].items() if name == net]
        contacts = [p for p in part["contacts"] if p["pin"] in pins]
        _require(len(pins) == len(contacts) == 1, "review_signal_pad " + ref)
        pads[ref] = contacts[0]

    graph, ids = {}, []
    for item in board["items"]:
        if item["kind"] in ("COMPONENT", "ANCHOR") or item["net"] != net:
            continue
        _require(
            item["kind"] == "LINE" and item["layer"] == 1, "review_signal_layer " + net
        )
        a, b, c, d, width = item["line"]
        w, h = board["size_mm"]
        _require(
            all(math.isfinite(v) for v in item["line"])
            and width > 0
            and 0 <= min(a, c) <= max(a, c) <= w
            and 0 <= min(b, d) <= max(b, d) <= h,
            "invalid_signal_line " + net,
        )
        p, q = (a, b), (c, d)
        _require(p != q and q not in graph.get(p, ()), "duplicate_signal_line " + net)
        graph.setdefault(p, set()).add(q)
        graph.setdefault(q, set()).add(p)
        ids.append(item["id"])

    _require(ids and len(ids) == len(set(ids)), "review_signal_lines " + net)
    visited, pending = set(), [next(iter(graph))]
    while pending:
        point = pending.pop()
        if point not in visited:
            visited.add(point)
            pending.extend(graph[point] - visited)
    _require(len(visited) == len(graph) == len(ids) + 1, "signal_gap_or_loop " + net)
    # A contact requires a real track vertex inside the pad. Do not bridge
    # small gaps or guess a connection from the component's bounding box.
    connections = {}
    for ref, pad in pads.items():
        center = (pad["x"], pad["y"])
        points = [p for p in graph if math.dist(p, center) < pad["radius"]]
        _require(len(points) == 1, "signal_pad_mismatch " + ref)
        _require(points[0] not in connections, "ambiguous_signal_contact " + ref)
        connections[points[0]] = ref
    tips = {p for p, neighbors in graph.items() if len(neighbors) == 1}
    _require(
        tips.issubset(connections)
        and {start, stop}.issubset({connections[p] for p in tips}),
        "unreviewed_signal_branch " + net,
    )
    return dict(
        net=net,
        pins=[ref + "." + pads[ref]["pin"] for ref in refs],
        trace_ids=sorted(ids),
    )


def _distance(point, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    if not n:
        return math.dist(point, a)
    t = min(1, max(0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / n))
    return math.dist(point, (a[0] + t * dx, a[1] + t * dy))


def _inspect_contacts(nets, by_ref, items):
    """Detect clear pad or centerline shorts. Full clearances require board DRC."""

    def side(a, b, p):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    lines = [item for item in items if item["kind"] == "LINE" and item["layer"] == 1]
    for line in lines:
        net = line["net"]
        if net not in nets:
            continue
        coords = line["line"]
        a, b, r = coords[:2], coords[2:4], coords[4] / 2
        for ref, part in by_ref.items():
            for pad in part["contacts"]:
                if part["pins"].get(pad["pin"]) == net:
                    continue
                _require(
                    _distance((pad["x"], pad["y"]), a, b) > r + pad["radius"],
                    "unexpected_pad_contact " + ref + "." + pad["pin"],
                )
        for other in lines:
            if other["net"] == net:
                continue
            xy = other["line"]
            c, d = xy[:2], xy[2:4]
            crosses = (
                side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0
            )
            gap = min(
                _distance(c, a, b),
                _distance(d, a, b),
                _distance(a, c, d),
                _distance(b, c, d),
            )
            _require(
                not crosses and gap > r + xy[4] / 2,
                "signal_trace_contact " + line["id"] + " " + other["id"],
            )


def _check(parts, profile, board):
    rule = read(RULES)[profile["rule"]]
    ic, pin = profile["source"].split(".")
    end, terminal = profile["terminal"].split(".")
    by_ref = {p["ref"]: p for p in parts}
    _require(len(by_ref) == len(parts), "duplicate_designator")
    src = by_ref[ic]
    _require(pin == rule["pin"], "incorrect_rf_pin")
    _require(
        src["model"] == profile["model"] and src["model"] in rule["model"],
        "incorrect_device",
    )
    _require(
        src["package"] == profile["package"] == rule["package"], "incorrect_package"
    )
    _require(
        profile["interface"] == "single-ended"
        and isinstance(profile["schematic_revision"], str)
        and profile["schematic_revision"].strip(),
        "schematic_required",
    )
    nets = profile["nets"]
    _require(
        isinstance(nets, list)
        and len(nets) == 3
        and len(set(nets)) == 3
        and all(n.strip() and n.upper() not in GROUND for n in nets),
        "distinct_rf_nets_required",
    )
    a, b, c = nets
    _require(src["pins"][pin] == a, "source_net_mismatch")
    _require(
        not any(n in nets for k, n in src["pins"].items() if k != pin),
        "shared_chip_pin",
    )
    locked = profile["protected"]
    positions = profile["positions"]
    _require(
        isinstance(locked, list)
        and len(locked) == 3
        and all(re.fullmatch(t + r"\d+", ref) for t, ref in zip("CLC", locked)),
        "protect_chip_clc",
    )
    _require(isinstance(positions, list) and len(positions) == 3, "antenna_pi_required")
    edit = []
    for kind, tag in zip(["shunt", "series", "shunt"], positions):
        side, ref = tag.split(":")
        _require(side == kind and re.fullmatch(r"[CLR]\d+", ref), "wrong_matching_role")
        edit.append(ref)
    _require(len(set([ic, end, *locked, *edit])) == 8, "overlapping_positions")
    locked_pkgs = profile["protected_packages"]
    edit_pkgs = profile["editable_packages"]
    _require(
        locked_pkgs == [by_ref[r]["package"] for r in locked]
        and edit_pkgs == [by_ref[r]["package"] for r in edit]
        and all(
            isinstance(pkg, str) and pkg.strip() for pkg in locked_pkgs + edit_pkgs
        ),
        "footprint_mismatch",
    )

    # The shunts at the two ends of the feed are on one electrical net.
    def package_size(pkg):
        return re.sub(r"^[CLR](?=[0-9]{4}$)", "", pkg.strip().upper())

    _require(
        package_size(locked_pkgs[2]) != package_size(edit_pkgs[0]),
        "unresolved_same_package_shunts",
    )
    if profile["rule"] == "ESP32-C3":
        _require(
            all(re.fullmatch("[CLR]?0201", pkg) for pkg in locked_pkgs),
            "protect_0201_clc",
        )
    ground = profile["ground"]
    _require(ground in GROUND, "common_ground_required")
    node = by_ref[end]["pins"]
    _require(
        node[terminal] == c
        and re.fullmatch(r"(?:ANT|AE)\d+", end)
        and profile["antenna_model"] == by_ref[end]["model"]
        and by_ref[end]["model"]
        and profile["antenna_package"] == by_ref[end]["package"]
        and by_ref[end]["package"],
        "terminal_net_mismatch",
    )
    mode = profile["return_path"]
    expected = {ic, end, *locked, *edit}
    if mode == "net_tie":
        nt = profile["tie_ref"]
        tie = by_ref[nt]
        _require(
            len(node) == 1
            and re.fullmatch(r"NT\d+", nt)
            and tie["model"] == "Net Tie"
            and tie["package"] == "NT-2"
            and sorted(tie["pins"].values()) == sorted([c, ground])
            and profile["tie_review"] == profile["schematic_revision"],
            "verify_net_tie_in_schematic",
        )
        expected.add(nt)
    else:
        _require(
            mode == "two_pin_antenna" and len(node) == 2 and ground in node.values(),
            "unverified_short_arm",
        )
    for ref, n1, n2 in zip(
        locked + edit, [a, a, b, b, b, c], [None, b, None, None, c, None]
    ):
        v = list(by_ref[ref]["pins"].values())
        _require(len(v) == 2 and v.count(n1) == 1, "missing_or_collapsed_site_" + ref)
        v.remove(n1)
        _require(
            v[0] == n2 if n2 is not None else v[0] == ground,
            "unexpected_network_" + ref,
        )
    observed = {
        ref for ref, p in by_ref.items() if set(p["pins"].values()).intersection(nets)
    }
    if observed != expected:
        raise PathConflict("extra_rf_branch", observed ^ expected, board)
    rect = profile["keepout_mm"]
    x, y, u, v = rect
    w, h = board["size_mm"]
    _require(
        all(type(t) in (int, float) and math.isfinite(t) for t in rect)
        and 0 <= x < u <= w
        and 0 <= y < v <= h,
        "invalid_keepout",
    )
    _require(
        board["frame"] == "rectangle" and board["unresolved"] == 0,
        "incomplete_geometry",
    )
    ids = profile["allowed_trace_ids"]
    _require(
        isinstance(ids, list)
        and ids
        and all(isinstance(s, str) and s for s in ids)
        and len(ids) == len(set(ids)),
        "review_trace_ids",
    )
    pads = [p for p in by_ref[end]["contacts"] if p["pin"] == terminal]
    _require(len(pads) == 1, "review_signal_pad")
    pad = pads[0]
    _require(x <= pad["x"] <= u and y <= pad["y"] <= v, "signal_pad_outside_keepout")
    traced = set()
    endpoint = False
    hits = []
    for item in board["items"]:
        left, t, r, d = item["box"]
        if r < x or u < left or d < y or v < t:
            continue
        if item["kind"] == "COMPONENT" and item["id"] == end and item["layer"] == 1:
            endpoint = x <= (left + r) / 2 <= u and y <= (t + d) / 2 <= v
            continue
        if (
            item["kind"] == "LINE"
            and item["net"] == c
            and item["layer"] == 1
            and item["id"] in ids
        ):
            traced.add(item["id"])
            continue
        hits.append(item["id"])
    _require(endpoint and traced == set(ids), "review_antenna_keepout_and_feed")
    if hits:
        raise PathConflict("keepout_conflict " + ",".join(hits[:10]), hits, board)
    routes = [
        _route(board, by_ref, a, ic, locked[1], [locked[0]]),
        _route(board, by_ref, b, locked[1], edit[1], [locked[2], edit[0]]),
        _route(
            board,
            by_ref,
            c,
            edit[1],
            end,
            [edit[2]] + ([profile["tie_ref"]] if mode == "net_tie" else []),
        ),
    ]
    _inspect_contacts(nets, by_ref, board["items"])
    path = dict(
        source=ic,
        pin=pin,
        model=src["model"],
        package=src["package"],
        evidence="reviewed antenna network after protected CLC",
        steps=[
            dict(net=b, shunt=[edit[0]], series=[edit[1]], other=[]),
            dict(net=c, shunt=[edit[2]], series=[], other=[]),
        ],
        topology="pi",
        status="candidate",
        terminal=dict(ref=end, pin=terminal),
    )
    return dict(
        ok=True,
        reason="antenna_matching_only",
        protected=locked,
        editable=edit,
        ground=ground,
        path_sha256=hashlib.sha256(
            json.dumps(path, sort_keys=True).encode()
        ).hexdigest(),
        signal_routes=routes,
        keepout_mm=rect,
        rule=profile["rule"],
        return_path=mode,
        reference=rule,
        schematic_revision=profile["schematic_revision"],
        profile_sha256=hashlib.sha256(
            json.dumps(profile, sort_keys=True).encode()
        ).hexdigest(),
    ), path


def review(parts, profile, board):
    try:
        return _check(parts, profile, board)
    except PathConflict as exc:
        return dict(
            ok=False,
            reason=str(exc),
            editable=[],
            blocked_ids=exc.ids,
            conflicts=exc.items,
        ), None
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        return dict(ok=False, reason=str(exc), editable=[]), None


def check_slots(document, path, slots, measurement):
    check = document.get("interface_check", {})
    if measurement and "project_sha256" in document:
        _require(
            measurement["project_sha256"] == document["project_sha256"],
            "Measurement and project snapshot differ",
        )
    if (
        not check.get("rule")
        and not document.get("ws63_ports")
        and not needs_review(path.get("model", ""))
        and not any(
            needs_review(m.get("model", "")) for m in document.get("modules", [])
        )
    ):
        return
    _require(
        check.get("ok") is True and check.get("reason") == "antenna_matching_only",
        "Reviewed chip profile required",
    )
    _require(
        [s for s, _ in slots] == ["shunt", "series", "shunt"]
        and [r for _, r in slots] == check["editable"]
        and not set(check["protected"]).intersection(check["editable"]),
        "Never tune chip-side components",
    )
    _require(
        check.get("path_sha256")
        == hashlib.sha256(json.dumps(path, sort_keys=True).encode()).hexdigest(),
        "Reviewed path changed",
    )
    _require(len(check.get("signal_routes", [])) == 3, "Repeat the signal route review")
    if measurement:
        _require(
            measurement["project_sha256"] == document.get("project_sha256"),
            "Measurement and project snapshot differ",
        )


NOTES = {
    "module_rf_unverified": "模组未确认外接射频脚。其他芯片的 RF_IN 网络不能作为星闪馈点。",
    "package_unverified": "核对裸芯片型号和封装后再选择射频引脚。",
    "rf_pin_unresolved": "收发引脚缺少独立信号网，请核对原理图。",
    "chip_profile_required": "先核对原理图、位号和封装，保留芯片侧滤波电路。",
    "review_copper_bridge": "桥接铜涉及射频网络或网络信息不全。请先复核原理图与铺铜后的导通路径。",
    "signal_gap_or_loop": "该信号网有断点或回路。核对相邻线段端点，不能仅凭相同网名认为导通。",
    "signal_pad_mismatch": "走线端点与信号焊盘不匹配。检查焊盘编号、器件方向和线段终点。",
    "extra_rf_branch": "射频网上有未列入原理图配置的器件。核实分支用途后再判断。",
    "terminal_net_mismatch": "天线引脚或网络不一致。检查是否把倒 F 的短路臂与信号网合并。",
    "keepout_conflict": "净空内出现未批准的图元。请检查过孔、铜层和元件边界。",
    "review_signal_layer": "这条信号网包含换层或非直线铜形，需要单独核对。",
    "unexpected_pad_contact": "信号走线触及其他焊盘。先核实物理短接与网络分配。",
    "signal_trace_contact": "信号走线与不同网络的顶层铜线相交或接触。",
    "unreviewed_signal_branch": "发现未核实的支路端点。先对照原理图与回流设计。",
    "review_signal_pad": "无法唯一识别顶层信号焊盘。请核对封装、层和引脚编号。",
}


def panel(check):
    if not check:
        return ""
    if not check.get("ok"):
        reason = str(check.get("reason") or "review_required")
        description = NOTES.get(reason.partition(" ")[0], "核对器件、封装与原理图。")
        ids = "、".join(escape(str(i)) for i in check.get("blocked_ids", []))
        affected = (
            f"<p>请核对图元 <b>{ids}</b>。在射频区域列表中单击位号可定位。</p>"
            if ids
            else ""
        )
        return f"<h2>停止分配</h2><p>{description} <code>{escape(reason)}</code></p>{affected}"
    if not check.get("reference"):
        return ""
    ref = check["reference"]
    signals = "".join(
        f"<li><strong>{escape(r['net'])}</strong>　{escape(' · '.join(r['pins']))}　{len(r['trace_ids'])} 段</li>"
        for r in check["signal_routes"]
    )
    return (
        f"<h2>{escape(check['rule'])} · {escape(ref['function'])} · 仅天线侧</h2>"
        f"<p>保留 {escape(' / '.join(check['protected']))}　可调 {escape(' / '.join(check['editable']))}</p>"
        f"<details><summary>查看三段信号网的焊盘和线段</summary><ul>{signals}</ul></details>"
        f"<p>{escape(ref['layout'])} 净空框 {escape(str(check['keepout_mm']))} mm。请另行复核铺铜、回流与原理图同步。</p>"
    )
