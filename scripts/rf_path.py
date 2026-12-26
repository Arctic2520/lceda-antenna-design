"""Trace candidate single-ended RF networks from PCB pad assignments."""

import re
from collections import defaultdict
from html import escape

RADIO = re.compile(
    r"WS63|BMH63|NEARLINK|星闪|ESP32|NRF52|NRF53|CC26|STM32W[BLA]|BL6\d\d|SX12\d\d",
    re.I,
)
RF = re.compile(r"(?:ANT(?:ENNA)?|LNA_IN|RF)(?:[_-]?(?:IN|OUT|IO|\d+))?", re.I)
GROUND = {"GND", "AGND", "RF_GND", "GNDA", "DGND"}


def trace(parts, source=None):
    # P1/P2 are normally connectors and S1 may be a switch. Recognise the
    # dedicated fixture convention only with its explicit source and ref set.
    fixture = source == "J1.1" and {"J1", "P1", "S1", "P2"} <= {p["ref"] for p in parts}
    nodes = defaultdict(list)
    for p in parts:
        for pin, n in p["pins"].items():
            if n:
                nodes[n].append((p, pin))
    result = []
    for src in parts:
        if not source and not (
            RADIO.search(src["model"]) or re.fullmatch(r"(?:U|IC)\d+", src["ref"], re.I)
        ):
            continue
        for pin, n in src["pins"].items():
            if (
                src["ref"] + "." + pin != source if source else not RF.fullmatch(n)
            ) or n.upper() in GROUND:
                continue
            route = []
            current = n
            prev = src
            seen = set()
            status = "cycle"
            terminal = None
            while current not in seen:
                seen.add(current)
                series = []
                shunts = []
                ends = []
                unknown = []
                for p, key in nodes[current]:
                    if p is prev and (p is not src or key == pin):
                        continue
                    ref = p["ref"].upper()
                    nets = list(p["pins"].values())
                    if (
                        (
                            re.fullmatch(r"[LCR]\d+", ref)
                            or (fixture and ref in {"P1", "S1", "P2"})
                        )
                        and len(nets) == 2
                        and len(set(nets)) == 2
                    ):
                        other = next(x for x in nets if x != current)
                        if other.upper() in GROUND:
                            shunts.append(p["ref"])
                        else:
                            series.append((p, other))
                    elif re.fullmatch(r"(ANT|AE|J|P|CN)\d+", ref):
                        ends.append(dict(ref=p["ref"], pin=key))
                    else:
                        unknown.append(p["ref"])
                route.append(
                    dict(
                        net=current,
                        shunt=shunts,
                        series=[p["ref"] for p, _ in series],
                        other=unknown,
                    )
                )
                if (
                    not ends
                    and not series
                    and shunts
                    and (
                        fixture
                        or any(
                            len(q["pins"]) == 2
                            and all(
                                (v or "").upper() in GROUND for v in q["pins"].values()
                            )
                            and re.fullmatch(r"[RLC]\d+", q["ref"], re.I)
                            for q in parts
                        )
                    )
                ):
                    route[-1]["unresolved_to_ground"] = route[-1]["shunt"]
                    route[-1]["shunt"] = []
                    status = "dc_shorted_antenna_candidate"
                    break
                if unknown or len(series) + len(ends) > 1 or len(shunts) > 1:
                    status = "ambiguous"
                    break
                if ends:
                    terminal = ends[0]
                    status = "candidate"
                    break
                if not series:
                    status = "open"
                    break
                prev, current = series[0]
            counts = tuple(len(x["shunt"]) for x in route)
            shape = {
                (0,): "direct",
                (1,): "shunt",
                (0, 0): "series",
                (0, 1): "L",
                (1, 0): "L",
                (1, 1): "pi",
                (0, 1, 0): "T",
            }.get(counts, "ladder")
            result.append(
                dict(
                    source=src["ref"],
                    evidence="specified pin" if source else "net label",
                    pin=pin,
                    model=src["model"],
                    package=src.get("package", ""),
                    steps=route,
                    terminal=terminal,
                    status=status,
                    topology=shape if terminal else None,
                )
            )
    return result


def summary(paths):
    rows = []
    for path in paths:
        qualifier = (
            "星闪候选 · "
            if path.get("ws63_candidate")
            else "未确认为星闪馈点 · "
            if "ws63_candidate" in path
            else ""
        )
        chain = [qualifier + path["source"] + "." + path["pin"]]
        for step in path["steps"]:
            chain.append(
                step["net"] + "".join(" (" + r + " to ground)" for r in step["shunt"])
            )
            chain.extend(step["series"])
        if path["terminal"]:
            chain.append(path["terminal"]["ref"] + "." + path["terminal"]["pin"])
        rows.append(
            "<li>"
            + escape(" → ".join(chain) + " · " + (path["topology"] or path["status"]))
            + "</li>"
        )
    return (
        "<h2>射频网表路径</h2>"
        + (
            "<ul>" + "".join(rows) + "</ul>"
            if rows
            else "<p>未识别带标签的单端馈点。</p>"
        )
        + "<p>选择参考面前请核实引脚功能、实际装配与参考电路。网表路径仅用于追踪，若上方提示停止，请先排除冲突。</p>"
    )


def validate(paths, expected):
    """Compare the reviewed package, pin, path and editable section. Fail closed."""
    if len(paths) != 1 or paths[0]["status"] != "candidate":
        return dict(ok=False, reason="Missing or ambiguous external path")
    p = paths[0]
    actual = dict(
        model=p["model"],
        package=p["package"],
        source=p["source"] + "." + p["pin"],
        nets=[s["net"] for s in p["steps"]],
        terminal=p["terminal"]["ref"] + "." + p["terminal"]["pin"],
        positions=[
            (side + ":" + ref)
            for s in p["steps"]
            for side in ("shunt", "series")
            for ref in s[side]
        ],
    )
    failed = [
        key for key, value in actual.items() if not value or value != expected.get(key)
    ]
    if expected.get("interface") != "single-ended" or not expected.get(
        "schematic_revision"
    ):
        failed.append("interface")
    if expected.get("protected") != []:
        failed.append("protected stages require separate review")
    return dict(ok=not failed, reason=", ".join(failed), observed=actual)
