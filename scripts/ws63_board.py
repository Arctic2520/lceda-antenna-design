"""Independently trace communication and radar networks in a WS63E reference board."""

import argparse
from collections import Counter
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from antenna import read, save
from kicad_flat import parse, schematic, one, value, properties
from ws63_layout import footprints, physical
from outcome import outcome

REFERENCE = Path(__file__).resolve().parents[1] / "assets/rf/ws63e-reference.json"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def load_pair(path, sch, profile):
    """Read named input members only. No project libraries, URLs or executable files."""
    size = 32_000_000
    drc = None
    if path.suffix.lower() == ".zip":
        require(sch is None, "Pass the archive or an extracted pair")
        folder = profile["archive_dir"] + "/"
        with ZipFile(path) as z:

            def member(name):
                entries = [x for x in z.infolist() if x.filename == folder + name]
                require(
                    len(entries) == 1 and entries[0].file_size < size,
                    "Missing or duplicate reference member",
                )
                return z.read(entries[0])

            files = {
                key: member(profile["schematic_alias"] + "." + key)
                for key in ("kicad_sch", "kicad_pcb")
            }
            if folder + "reports/drc.json" in z.namelist():
                report = member("reports/drc.json")
                if digest(report) == profile["drc_sha256"]:
                    rows = json.loads(report)["violations"]
                    drc = dict(
                        Counter(i["type"] for i in rows if i["severity"] == "error")
                    )
    else:
        require(
            path.suffix.lower() == ".kicad_pcb",
            "Expected .kicad_pcb with schematic, or the reference ZIP",
        )
        sch = sch or path.with_suffix(".kicad_sch")
        require(
            sch.suffix.lower() == ".kicad_sch"
            and max(path.stat().st_size, sch.stat().st_size) < size,
            "Expected a flat schematic and PCB",
        )
        files = dict(kicad_pcb=path.read_bytes(), kicad_sch=sch.read_bytes())
    return files, drc


def cross_trace(parts, pins, fps, pads, by_net, source, label):
    def source_pad(key):
        if not pads.get(key):
            raise ValueError("Missing or ambiguous pad " + key)
        return value(pads[key], "net")

    def segment(k):
        net = source_pad(k)
        group = pins[k]["pins"]
        require(net and set(group) == by_net[net], "Schematic/PCB pin mismatch " + k)
        require(len(group) == 3, "Unexpected RF branch " + k)
        caps = [p for p in group if re.fullmatch(r"C[0-9]+\.[12]", p)]
        coils = [p for p in group if re.fullmatch(r"L[0-9]+\.[12]", p)]
        require(len(caps) == len(coils) == 1, "Review shunt and series topology " + k)
        cap = caps[0]
        other = opposite(cap)
        require(
            pins[other]["labels"] == ["GND"] and source_pad(other) == "GND",
            "Missing shunt ground " + other,
        )
        return dict(net=net, pins=group), cap, coils[0], dict(pin=other)

    def opposite(pin):
        return pin[:-1] + ("1" if pin.endswith(".2") else "2")

    require(
        pins[source]["name"] == label and pins[source]["labels"] == [label],
        "Unexpected WS63E signal " + source,
    )
    first, c1, series, r1 = segment(source)
    second, c2, other, r2 = segment(opposite(series))
    require(
        first["net"].lstrip("/") == label
        and first["net"] != second["net"]
        and other == opposite(series),
        "Unexpected RF path",
    )
    terminal = next(p for p in second["pins"] if p not in (other, c2))
    require(
        pins[terminal]["name"] == "IN" and terminal.endswith(".1"),
        "Review antenna feed " + terminal,
    )
    end = terminal.rsplit(".", 1)[0]
    gnd = end + ".2"
    require(pins[gnd]["name"] == "GND", "Review antenna second pin")
    pin_net = source_pad(gnd)
    if pins[gnd]["pins"] == [gnd] and not pins[gnd]["labels"]:
        require(
            pin_net and pin_net.startswith("unconnected-") and by_net[pin_net] == {gnd},
            "Antenna contact mismatch",
        )
        pin_state = "open_check_part_drawing"
    else:
        require(
            pin_net == "GND" and pins[gnd]["labels"] == ["GND"],
            "Antenna ground mismatch",
        )
        pin_state = "ground_net"
    names = [k.rsplit(".", 1)[0] for k in [source, c1, series, c2, terminal]]
    require(len(set(names)) == 5, "Repeated RF component")
    components = []
    for ref in names:
        fp = fps[ref]
        part = parts[ref]
        attrs = properties(fp)
        require(value(fp, "uuid"), "Missing footprint identity " + ref)
        require(
            part["uuid"] and value(fp, "path", "").rsplit("/", 1)[-1] == part["uuid"],
            "Symbol/footprint identity mismatch " + ref,
        )
        require(
            fp[1] == part["footprint"]
            and part["fitted"]
            and value(fp, "dnp", "no") == "no",
            "Package or fit mismatch " + ref,
        )
        if ref != names[0]:
            require(
                part["value"] and part["value"] == attrs.get("Value"),
                "Value mismatch " + ref,
            )
        components.append(
            dict(
                ref=ref,
                footprint=fp[1].split(":")[-1],
                value=part["value"],
                schematic_uuid=part["uuid"],
                pcb_uuid=value(fp, "uuid"),
            )
        )
    return dict(
        role="communication" if label == "RFIO" else "radar_rx",
        signal=label,
        source=source,
        terminal=terminal,
        antenna_pin2=pin_state,
        components=components,
        protected=names[1:4],
        segments=[first, second],
        returns=[r1, r2],
    )


def extract(raw, profile, drc=None):
    hashes = {key: digest(data) for key, data in raw.items()}
    known = hashes == profile["files_sha256"]
    sch = parse(raw["kicad_sch"].decode("utf-8-sig"), "kicad_sch")
    pcb = parse(raw["kicad_pcb"].decode("utf-8-sig"), "kicad_pcb")
    parts, pins = schematic(sch)
    fps, pads, by_net = footprints(pcb)
    choices = [
        k.rsplit(".", 1)[0]
        for k, item in pins.items()
        if k.endswith(".1") and item["name"] == "RFIO"
    ]
    require(len(choices) == 1, "Expected one WS63E RFIO pin")
    ref = choices[0]
    symbol = parts[ref]["library"].rsplit(":", 1)[-1]
    required = {ref + "." + str(i) for i in range(1, 41)}
    package = fps[ref][1].rsplit(":", 1)[-1]
    keys = {k for k in pads if k.startswith(ref + ".")}
    require(
        (
            (
                symbol in ("WS63E", "WS63EV100")
                and re.search(
                    r"(?<![A-Z0-9])(?:QFN-?40|WS63E(?:V100)?)(?![A-Z0-9])",
                    package.upper(),
                )
            )
            or (
                symbol == profile["schematic_alias"]
                and known
                and ref == profile["reference"]
            )
        )
        and required <= keys <= required | {ref + ".41"}
        and all(pads[k] and k in pins for k in required),
        "Unreviewed chip or package alias",
    )
    paths = [
        cross_trace(parts, pins, fps, pads, by_net, ref + "." + pin, label)
        for pin, label in [("1", "RFIO"), ("40", "RFI")]
    ]
    require(
        set(paths[0]["protected"]).isdisjoint(paths[1]["protected"]), "Shared RF parts"
    )
    components = {part["ref"]: part for route in paths for part in route["components"]}
    for field in ("schematic_uuid", "pcb_uuid"):
        require(
            len({p[field] for p in components.values()}) == 9, "Ambiguous RF identity"
        )
    shapes = physical(pcb, paths, fps, pads)
    thickness = float(value(one(pcb, "general"), "thickness"))
    require(0 < thickness < 10, "Invalid board thickness")
    stackup = one(one(pcb, "setup"), "stackup", True)
    issues = ["no_independent_matching_sites", "four_layer_read_only"]
    if not stackup:
        issues.append("dielectric_stack_missing")
    if known and abs(thickness - profile["nominal_thickness_mm"]) > 0.001:
        issues.append("converted_thickness_mismatch")
    if any(p["antenna_pin2"] != "ground_net" for p in paths):
        issues.append("antenna_pin2_review")
    if known and drc:
        issues.append("upstream_drc_errors")
    return dict(
        kind="ws63e_reference_review",
        mode="read_only",
        source_sha256=hashes,
        reference_match=known,
        reference_url=profile["url"] if known else None,
        board_thickness_mm=thickness,
        stackup_present=bool(stackup),
        documented_thickness_mm=profile["nominal_thickness_mm"] if known else None,
        upstream_drc_errors=drc if known else None,
        drc_run=False,
        field_solver_run=False,
        measured=False,
        paths_verified=True,
        paths=paths,
        protected=[k for route in paths for k in route["protected"]],
        editable=[],
        routes_connected=True,
        draw_allowed=False,
        impedance_prediction_allowed=False,
        review_required=issues,
    ), shapes


def review(path, sch=None):
    profile = read(REFERENCE)
    raw, drc = load_pair(path, sch, profile)
    result, shapes = extract(raw, profile, drc)
    again, rep = load_pair(path, sch, profile)
    require(raw == again and rep == drc, "Board changed during review")
    return result, shapes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--schematic", type=Path)
    args = parser.parse_args()
    with outcome(args.output):
        try:
            from ws63_report import report

            data, shapes = review(args.source, args.schematic)
            html = report(data, shapes)
            args.output.mkdir(parents=True)
            save(args.output / "review.json", data)
            (args.output / "index.html").write_text(html, encoding="utf8")
            print(
                "Verified two read-only paths. No site assignment, drawing, solver or DRC."
            )
        except (
            OSError,
            BadZipFile,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            ImportError,
        ) as e:
            parser.error(str(e))


if __name__ == "__main__":
    main()
