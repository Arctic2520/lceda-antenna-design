"""Common mm geometry for planar antennas. X right, Y down, copper at z=0."""

import math

NAMES = {
    "ifa": "倒 F",
    "mifa": "蛇形倒 F",
    "meander": "蛇形单极子",
    "inverted_l": "倒 L",
    "monopole": "直单极子",
    "dipole": "平衡偶极子",
}
SCAN = {k: {"trace_mm", "gap_mm"} for k in NAMES}
for k in ("ifa", "mifa", "inverted_l", "meander", "monopole"):
    SCAN[k].update(("clearance_mm", "feed_mm"))
for k in ("ifa", "mifa"):
    SCAN[k].add("short_mm")
for k in ("ifa", "inverted_l", "meander", "mifa"):
    SCAN[k].add("tail_mm")
for k in ("meander", "mifa"):
    SCAN[k].update(("folds", "pitch_mm", "depth_mm"))
SCAN["dipole"].add("arm_mm")


def geometry(p):
    kind = p["type"]
    b, d = p["board_mm"]
    required = SCAN[kind] | ({"top_mm"} if kind != "dipole" else set())
    keys = {key for key in p if key.endswith("_mm") or key == "folds"} - {
        "margin_mm",
        "board_mm",
        "height_mm",
    }
    if keys != required:
        raise ValueError(f"Check geometry keys: {keys ^ required}")
    if not all(
        type(v) in (float, int) and math.isfinite(v)
        for v in [b, d, p["margin_mm"], *(p[k] for k in keys)]
    ):
        raise ValueError("Non-numeric geometry")

    w, g = p["trace_mm"], p["gap_mm"]
    margin = p["margin_mm"]
    if min(b, d, w, g, margin) <= 0:
        raise ValueError("Dimensions must be positive")
    fills = []

    def box(net, x, y, width, height):
        if not (
            width > 0
            and height > 0
            and margin - 1e-7 <= x <= b - margin - width + 1e-7
            and margin - 1e-7 <= y <= d - margin - height + 1e-7
        ):
            if x + width + margin > b + 1e-7:
                raise ValueError(
                    f"铜面右边界 {x + width:g} mm，板边余量 {margin:g} mm，当前板宽 {b:g} mm，容纳此铜面至少需 {x + width + margin:g} mm。"
                )
            raise ValueError(
                f"铜面越过板边余量或尺寸无效，位置与宽高（mm）{x, y, width, height}。"
            )
        fills.append([1, net, *[round(t, 7) for t in (x, y, width, height)]])

    pad = min(w, 1.0)
    if kind == "dipole":
        x, y = (b - g) / 2, (d - w) / 2
        a = p["arm_mm"]
        if a < pad:
            raise ValueError("Arms too short")
        box("ANT_P", x - a, y, a, w)
        box("ANT_N", x + g, y, a, w)
        pads = [
            [1, "ANT_P", x - pad / 2, d / 2, pad],
            [1, "ANT_N", x + g + pad / 2, d / 2, pad],
        ]
        port = ["x", [x, y, 0], [x + g, y + w, 0]]
    elif kind in NAMES:
        short = kind in ("ifa", "mifa")
        net = "GND" if short else "ANT"
        f, c = p["feed_mm"], p["clearance_mm"]
        t = p["top_mm"]
        if c - t - w - g < pad or d - margin - c < pad:
            raise ValueError("Feed or ground too short")
        box("GND", margin, c, b - 2 * margin, d - c - margin)
        box(net, f, t, w, c - g - t)
        if short:
            s = p["short_mm"]
            if f - s <= w:
                raise ValueError("Short and feed overlap")
            box("GND", s, t, w, c - t)
            box("GND", s + w, t, f - s - w, w)
        if kind != "monopole":
            x = f + w
            if kind in ("mifa", "meander"):
                n, h, q = p["folds"], p["depth_mm"], p["pitch_mm"]
                if not (
                    type(n) is int
                    and 1 <= n <= 16
                    and q > w
                    and h > w
                    and t + h + w < c
                ):
                    raise ValueError("Invalid folds, spacing or ground clearance")
                for _ in range(n):
                    box(net, x, t, q - w, w)
                    box(net, x + q - w, t, w, h + w)
                    box(net, x + q, t + h, q - w, w)
                    box(net, x + 2 * q - w, t, w, h + w)
                    x += 2 * q
            box(net, x, t, p["tail_mm"], w)
        pads = [
            [1, net, f + w / 2, c - g - pad / 2, pad],
            [1, "GND", f + w / 2, c + pad / 2, pad],
        ]
        port = ["y", [f, c - g, 0], [f + w, c, 0]]
    else:
        raise ValueError("Unknown antenna")
    return dict(board_mm=[b, d], fills=fills, pads=pads, port=port, topology=kind)


def cover(p):
    c = p["cover"]
    if (
        not isinstance(c, dict)
        or set(c) != {"gap_mm", "height_mm", "er"}
        or any(type(v) not in (float, int) or not math.isfinite(v) for v in c.values())
        or not (
            1 < c["er"] <= 20
            and 0.2 <= c["gap_mm"] <= 30
            and 0.2 <= c["height_mm"] <= 10
        )
    ):
        raise ValueError("Invalid enclosure dielectric")
    return c["gap_mm"], c["height_mm"], c["er"]
