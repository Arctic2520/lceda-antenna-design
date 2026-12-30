"""Rounding bounds for S11 and complex repeatability, independent of VNA accuracy."""

from itertools import product
from math import hypot, log10, radians, sin, sqrt


def half_step(token, *, angle=False):
    """Half of the last printed place, including the exponent in scientific notation."""
    base, _, exponent = token.partition("E")
    fraction = base.partition(".")[2]
    # A literal 0 in an RI column often denotes an exact zero component.
    # With no fractional places we make no assumption of half a unit of error.
    if not angle and not fraction and not base.strip("+-0."):
        return 0.0
    scale = (float(exponent) if exponent else 0) - len(fraction)
    # The displayed range is clipped to [-240, 0] dB for passive data.
    return 0.5 * 10.0 ** min(scale, 3)


def clamp_db(v):
    return min(0.0, max(-240.0, v))


def magnitude_db(g):
    return clamp_db(20 * log10(max(1e-12, g)))


def polar_radius(fmt, value, half_magnitude, half_angle):
    """Enclose the circular sector in a disk about the printed complex value."""
    if fmt == "DB":

        def linear(db):
            return 10 ** (min(0.0, db) / 20)

        center = linear(value)
        low, high = linear(value - half_magnitude), linear(value + half_magnitude)
    else:
        center = value
        low, high = max(0.0, value - half_magnitude), min(1.0, value + half_magnitude)
    # Distance squared is convex in radius. Test both radial endpoints at
    # maximum angular separation. The half-angle form avoids cancellation.
    chord = 2 * sin(radians(min(180, half_angle)) / 2)
    return max(hypot(r - center, sqrt(r * center) * chord) for r in (low, high))


class PeakInterval:
    """Track extrema on the original grid. Do not replace the observed values."""

    def __init__(self):
        self.low = self.high = -float("inf")
        self.format = None
        self.radii = []
        self.upper_mhz = None
        self.printed_step = [0.0, 0.0]

    def observe(self, f, fmt, real, imag, x, y):
        if not 2402 <= f <= 2480:
            return
        self.format = fmt
        hx = half_step(real)
        hy = half_step(imag, angle=fmt != "RI")
        self.printed_step[0] = max(2 * hx, self.printed_step[0])
        self.printed_step[1] = max(2 * hy, self.printed_step[1])
        if fmt == "RI":
            lo = hypot(max(0, abs(x) - hx), max(0, abs(y) - hy))
            hi = hypot(abs(x) + hx, abs(y) + hy)
            radius = hypot(hx, hy)
        else:
            # MA and DB already give magnitude. Phase rounding does not affect it.
            lo, hi = x - hx, x + hx
            radius = polar_radius(fmt, x, hx, hy)
        self.radii.append(radius)
        self.low = max(self.low, lo)
        if hi > self.high:
            self.high = hi
            self.upper_mhz = f

    def peak_db(self):
        if self.format is None:
            raise ValueError("No measured frequencies inside band")
        convert = clamp_db if self.format == "DB" else magnitude_db
        return [convert(self.low), convert(self.high)]


def pair_at_risk(first, second, limit, load, repeat_factor, eps):
    """Check whether any rounding corner could invalidate a repeat-margin pass."""
    a, b = first.get("printed_bounds_db"), second.get("printed_bounds_db")
    if (
        not a
        or not b
        or any(p[0] <= limit + eps and p[1] >= limit - eps for p in (a, b))
    ):
        return False

    def fails(x, y):
        if load:
            u, v = 10 ** (x / 20), 10 ** (y / 20)
            return 10 ** (limit / 20) - max(u, v) < repeat_factor * abs(u - v) - eps
        return min(abs(x - limit), abs(y - limit)) < repeat_factor * abs(x - y) - eps

    if fails(first["worst_db"], second["worst_db"]):
        return False
    return any(fails(x, y) for x, y in product(a, b))


def minimum_excess(entries, direction, repeat_factor):
    """Worst signed change beyond the threshold over the six peak intervals.

    A signed change is affine in the six peaks. Subtracting twice the largest
    absolute repeat difference or drift gives a concave function. Its minimum
    over this box occurs at one of 2**6 vertices.
    """
    bounds = [e.get("printed_bounds_db") for e in entries]
    if len(bounds) != 6 or any(b is None for b in bounds):
        return None

    def excess(a, b, c, d, e, f):
        drift = abs((a + b - e - f) / 2)
        threshold = repeat_factor * max(abs(a - b), abs(c - d), abs(e - f), drift)
        return direction * (a + b - c - d) / 2 - threshold

    return min(excess(*corner) for corner in product(*bounds))
