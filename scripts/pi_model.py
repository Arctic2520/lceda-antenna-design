"""Validate the serialized field model independently of the openEMS Python runtime."""

import math
from xml.etree import ElementTree as ET

import numpy as np

from pi_board import layout


def coords(box):
    if box.tag != "Box" or [p.tag for p in box] != ["P1", "P2"]:
        raise ValueError("Expected one rectangular primitive")
    return tuple(float(p.get(axis)) for p in box for axis in "XYZ")


def one_box(element):
    primitives = element.find("Primitives")
    if primitives is None or len(primitives) != 1:
        raise ValueError("Expected one primitive at each reference plane")
    coords(primitives[0])
    return primitives[0]


def bare_conductors():
    """Reconstruct the raised launch and square-corner PEC strips in board mm."""
    g = layout()
    metal = []
    for _, _, x, y, a, b in g["fills"]:
        metal.append((x, y, 0, x + a, y + b, 0))
    for _, _, x, y, a, b in g["pads"]:
        metal.append((x - a / 2, y - b / 2, -1, x + a / 2, y + b / 2, -1))
    for _, _, x, y, u, v, d in g["lines"]:
        metal.append(
            (
                min(x, u) - d / 2,
                min(y, v) - d / 2,
                -1,
                max(x, u) + d / 2,
                max(y, v) + d / 2,
                -1,
            )
        )
    for _, x, y, d, _ in g["vias"]:
        metal.append((x - d / 2, y - d / 2, -1, x + d / 2, y + d / 2, 0))
    return metal + [
        (6, 17, -1.8, 9, 17.8, -1.8),
        (5.75, 17, -1.8, 6.25, 17.8, -1),
        (8.75, 17, -1.8, 9.25, 17.8, -1),
        (7.25, 16, -1, 7.75, 17.5, -1),
    ]


def substrate(model):
    props = model.find("Properties")
    expected = {"LumpedElement", "ProbeBox", "Metal", "Material", "Excitation"}
    if (
        props is None
        or set(p.tag for p in props) != expected
        or len(props.findall("Material")) != 1
    ):
        raise ValueError("Unexpected field-model properties")
    part = props.find("Material")
    prop = part.find("Property")
    box = one_box(part)
    if (
        part.get("Isotropy") != "1"
        or coords(box) != (0, 0, -1, 23, 45, 0)
        or box.get("Priority") != "0"
        or prop is None
        or any(
            not math.isclose(
                float(prop.get(name, "nan").split(",")[0]), expected_value, rel_tol=1e-6
            )
            for name, expected_value in {
                "Epsilon": 4.3,
                "Kappa": 0.01051084,
                "Mue": 1,
                "Sigma": 0,
            }.items()
        )
    ):
        raise ValueError("Unexpected substrate or loss model")


def verify_probes(xml, plan, faces):
    model = ET.parse(xml)
    targets = {}
    for site, groups in plan.items():
        for kind, rows in groups.items():
            for row in rows:
                targets[row["file"]] = (row["a"] + row["b"], kind, faces[site][0])
    for p in model.findall(".//ProbeBox"):
        name = p.get("Name")
        if not name.startswith("face_"):
            continue
        entry = targets.pop(name, None)
        if not entry:
            raise ValueError("Extra or duplicate face probe")
        bounds, kind, axis = entry
        direction = -1 if kind == "u" else "xyz".index(axis)
        if (
            p.get("Type") != ("0" if kind == "u" else "1")
            or p.get("NormDir") != str(direction)
            or float(p.get("Weight", "nan")) != (-1 if kind == "u" else 1)
            or not np.allclose(coords(one_box(p)), bounds, rtol=0, atol=5.1e-6)
        ):
            raise ValueError("Probe contour or polarity changed")
    if targets:
        raise ValueError("Missing face probes")
