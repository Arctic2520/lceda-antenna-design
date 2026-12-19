"""Geometry-only planning; no third party modules, solver or EDA required."""

import itertools
import math
import re

from nfc import spiral
from planar import NAMES, SCAN, geometry


def validate_patch(p):
    b, d = p["board_mm"]
    x, y = p["length_mm"], p["width_mm"]
    edge = p["ground_margin_mm"]
    if not (
        0 < x < b - 2 * edge
        and 1 <= y < d - 2 * edge
        and edge >= 0
        and 0 < p["height_mm"] < min(x, y)
        and abs(p["feed_x_mm"]) + 0.5 <= x / 2
    ):
        raise ValueError("贴片或 1 mm 馈电焊盘超出可用范围，请检查板框、地边距和馈点。")


def check_candidate(p):
    if p["type"] in NAMES:
        geometry(p)
    elif p["type"] == "patch":
        validate_patch(p)
    elif "path_mm" in p:
        points = p["path_mm"]
        if (
            len(points) < 3
            or len(points) != len(p["widths_mm"]) + 1
            or len(set(map(tuple, points))) != len(points)
        ):
            raise ValueError("导体节点或线宽数量有误。")
        if min(p["widths_mm"]) <= 0:
            raise ValueError("线宽必须为正数。")
        for a, b in zip(points, points[1:]):
            if a[2] != b[2] and a[:2] != b[:2]:
                raise ValueError("过孔必须垂直。")
    else:
        spiral(p)
    if p["type"] == "nfc" and p.get("added_pf", 0) < 0:
        raise ValueError("并联电容不能为负。")


def plan(p, scan):
    kind = p["type"]
    allowed = SCAN | {
        "patch": {"feed_x_mm", "length_mm", "width_mm"},
        "nfc": {"added_pf"}
        if "path_mm" in p
        else {"turns", "gap_mm", "trace_mm", "margin_mm", "added_pf"},
    }
    if kind not in allowed:
        raise ValueError(f"未知天线类型 {kind}")
    if (
        not isinstance(scan, dict)
        or not set(scan) <= allowed[kind]
        or any(
            not isinstance(v, list)
            or not all(type(x) in (int, float) and math.isfinite(x) for x in v)
            for v in scan.values()
        )
        or not 1 <= math.prod(map(len, scan.values())) <= 64
    ):
        raise ValueError("请检查扫描参数名和数值列表，组合总数必须在 1 到 64 之间。")
    rows = []
    for i, values in enumerate(itertools.product(*scan.values())):
        change = dict(zip(scan, values))
        row = dict(case=f"case{i:02d}", parameters=change, status="eligible")
        try:
            check_candidate(p | change)
        except ValueError as error:
            row.update(status="rejected", reason=str(error))
        rows.append(row)
    return rows


def report(rows):
    n = sum(r["status"] == "eligible" for r in rows)
    lines = [
        "# 候选几何检查",
        "",
        f"共 {len(rows)} 组，保留 {n} 组，排除 {len(rows) - n} 组。此处仅检查几何，不代表仿真、DRC 或实测通过。",
        "",
    ]
    for row in rows:
        params = (
            ", ".join(f"{k}={v}" for k, v in row["parameters"].items()) or "固定参数"
        )
        lines.append(
            f"- {row['case']}（{params}）"
            + ("排除。" + row["reason"] if "reason" in row else "保留。")
        )
    return "\n".join(lines) + "\n"


def converged(log):
    """Accept only explicit solver confirmation of the requested decay or better."""
    for line in reversed(log.splitlines()):
        if not re.search(r"\bRunFDTD\s*:", line, re.I):
            continue
        found = re.search(
            r"\bend[- ]criteri(?:a|on)\s+of\s+(-?\d+(?:\.\d+)?)\s*dB\s+reached\b",
            line,
            re.I,
        )
        return bool(found and float(found[1]) <= -40)
    return False
