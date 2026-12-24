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


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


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
    _require(locked_pkgs[2] != edit_pkgs[0], "unresolved_same_package_shunts")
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
    _require(observed == expected, "extra_rf_branch")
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
    links = {}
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
            _require(item["id"] not in traced, "duplicate_feed_segment")
            traced.add(item["id"])
            ax, ay, bx, by, width = item["line"]
            start, stop = (ax, ay), (bx, by)
            _require(
                all(math.isfinite(z) for z in item["line"])
                and width > 0
                and start != stop,
                "invalid_feed_segment",
            )
            links.setdefault(start, set()).add(stop)
            links.setdefault(stop, set()).add(start)
            continue
        hits.append(item["id"])
    _require(endpoint and traced == set(ids), "review_antenna_keepout_and_feed")
    # Check only the top-layer route inside this region. Remote connectivity needs DRC.
    tips = [point for point, adjacent in links.items() if len(adjacent) == 1]
    _require(
        len(tips) == 2
        and len(links) == len(ids) + 1
        and all(len(group) <= 2 for group in links.values()),
        "review_feed_path",
    )
    visited, pending = set(), [tips[0]]
    while pending:
        point = pending.pop()
        if point not in visited:
            visited.add(point)
            pending.extend(links[point] - visited)
    _require(
        len(visited) == len(links)
        and any(math.dist(tip, (pad["x"], pad["y"])) < pad["radius"] for tip in tips)
        and any(not (x < px < u and y < py < v) for px, py in tips),
        "disconnected_antenna_feed",
    )
    _require(not hits, "keepout_conflict " + ",".join(hits[:10]))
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
    if measurement:
        _require(
            measurement["project_sha256"] == document.get("project_sha256"),
            "Measurement and project snapshot differ",
        )


def panel(check):
    if not check:
        return ""
    if not check.get("ok"):
        return "<h2>停止分配</h2><p>" + escape(str(check.get("reason"))) + "</p>"
    if not check.get("reference"):
        return ""
    ref = check["reference"]
    return (
        f"<h2>{escape(check['rule'])} · {escape(ref['function'])} · 仅天线侧</h2>"
        f"<p>保留 {escape(' / '.join(check['protected']))}　可调 {escape(' / '.join(check['editable']))}</p>"
        f"<p>{escape(ref['layout'])} 净空框 {escape(str(check['keepout_mm']))} mm。请另行复核铺铜、回流与原理图同步。</p>"
    )
