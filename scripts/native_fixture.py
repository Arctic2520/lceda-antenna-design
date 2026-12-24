"""Rebuild a disposable 23 mm native assembly, never alter the V1.7 artwork."""

import argparse
import base64
import csv
import io
import json
import math
import shutil
import time
import tempfile
from pathlib import Path

from antenna import read, save
from draw import blank, cli
from fixture_copper import inspect, sites
from pi_board import layout
from bench_session import digest
from outcome import outcome, notice

POSES = {
    "R1": (7.5, 11.9, 90),
    "C1": (8.2, 14.3, 180),
    "C2": (8.2, 9.5, 180),
}
PARTS = {"R": ("C21189", "0603WAF0000T5E"), "C": ("C77029", "GRM1885C1H1R5BA01D")}
PADS = {k: v for k, v in sites(True).items() if k[0] in "RC"}
NOTES = [
    (607, "23 mm MIFA    /    0603", 12, True),
    (580, "R1     S1      Fit 0 Ω", 10, False),
    (560, "C1     P1      DNP   •   J1 side", 10, False),
    (540, "C2     P2      DNP   •   Antenna side", 10, False),
    (495, "J1 pad and shorting arm on PCB", 9, False),
]


def same(value, expected):
    return math.isclose(value, expected, abs_tol=0.003, rel_tol=0)


def netlist(text):
    components = json.loads(text)["components"]
    if len(components) != 3:
        raise ValueError("Expected exactly three native components")
    refs = {}
    for identity, item in components.items():
        p = item["props"]
        ref = p["Designator"]
        if not identity or ref in refs or ref not in POSES:
            raise ValueError("Unknown or duplicated component")
        pins = item["pinInfoMap"]
        if (
            p["Convert to PCB"] != "yes"
            or p["Add into BOM"] != ("yes" if ref.startswith("R") else "no")
            or (p["Supplier Part"], p["Manufacturer Part"]) != PARTS[ref[0]]
            or set(pins) != {"1", "2"}
            or any(v["net"] != PADS[ref + "." + k][1] for k, v in pins.items())
        ):
            raise ValueError("Schematic or PCB netlist mismatch at " + ref)
        refs[ref] = (identity, p["Footprint"])
    return refs


def positions(data, expected, pre_bridge=False):
    if (
        not pre_bridge and (data["pass"] is not True or data["drc"] is not None)
    ) or data["pours"] != 2:
        raise ValueError("Review DRC and pours")
    if netlist(data["list"]) != expected or set(data["pins"]) != set(POSES):
        raise ValueError("Netlist or designator changed")
    if data.get("schematic") is not None:
        sch = data["schematic"]
        if sch["errors"] != [] or netlist(sch["list"]) != expected:
            raise ValueError("Schematic changed")
    ids = {}
    for name, (x, y, angle) in POSES.items():
        item = data["pins"][name]
        layer = 2
        if (
            item["layer"] != layer
            or item["angle"] != angle
            or item["bom"] is not name.startswith("R")
            or not same(item["x"] * 0.0254, x)
            or not same(-item["y"] * 0.0254, y)
            or item["pkg"]["name"] != name[0] + "0603"
            or (item["unique"], item["pkg"]["uuid"]) != expected[name]
            or not item["pid"]
            or len(item["pins"]) != 2
            or {v["n"] for v in item["pins"]} != {"1", "2"}
        ):
            raise ValueError("Wrong identity, pose or footprint at " + name)
        ids[name] = item["pid"]
        for pin in item["pins"]:
            key = name + "." + pin["n"]
            _, net, px, py = PADS[key]
            size = (0.8, 0.9) if name[0] == "C" else (0.80648, 0.86401)
            if (
                pin["net"] != net
                or pin["r"] != angle
                or pin["layer"] != layer
                or pin["pad"][0] != "RECT"
                or not same(pin["pad"][1] * 0.0254, size[0])
                or not same(pin["pad"][2] * 0.0254, size[1])
                or not same(pin["x"] * 0.0254, px)
                or not same(-pin["y"] * 0.0254, py)
            ):
                raise ValueError("Wrong terminal " + key)
    if len(set(ids.values())) != 3:
        raise ValueError("Repeated PCB identity")
    return ids


def disk_nets(pcb, ids):
    nets = {}
    for line in pcb.read_text(encoding="utf8").splitlines():
        if not line.startswith('{"type":"PAD_NET"'):
            continue
        header, body = line.rstrip("|").split("||", 1)
        _, component, number, _ = json.loads(json.loads(header)["id"])
        nets[component, number] = json.loads(body)["padNet"]
    expected = {
        (pid, k): PADS[ref + "." + k][1] for ref, pid in ids.items() for k in ("1", "2")
    }
    if nets != expected:
        raise ValueError("PAD_NET records did not persist")


def tsv(path):
    return list(
        csv.DictReader(io.StringIO(path.read_text(encoding="utf-16")), delimiter="\t")
    )


def assembly(bom, placement):
    lines = tsv(bom)
    if (
        len(lines) != 1
        or lines[0]["Quantity"] != "1"
        or sorted(lines[0]["Designator"].replace(" ", "").split(",")) != ["R1"]
        or lines[0]["Footprint"] != "R0603"
        or (lines[0]["Supplier Part"], lines[0]["Manufacturer Part"]) != PARTS["R"]
    ):
        raise ValueError("Expected R1 only in the native fixture BOM")
    rows = tsv(placement)
    if len(rows) != 3 or {v["Designator"] for v in rows} != set(POSES):
        raise ValueError("Expected all three component poses including DNP")
    for row in rows:
        ref = row["Designator"]
        x, y, rotation = POSES[ref]
        side, _, px, py = PADS[ref + ".1"]
        if (
            row["Layer"] != side
            or float(row["Rotation"]) != rotation
            or row["Footprint"] != ref[0] + "0603"
            or row["Device"] != PARTS[ref[0]][1]
            or row["Pins"] != "2"
            or row["SMD"] != "Yes"
            or any(
                not row[k].endswith("mm") or not same(float(row[k][:-2]), v)
                for k, v in [("Mid X", x), ("Mid Y", -y), ("Pad X", px), ("Pad Y", -py)]
            )
        ):
            raise ValueError("Placement mismatch at " + ref)
    return dict(fitted=["R1"], dnp_in_placement=["C1", "C2"], connector_manual="J1")


def invoke(project, pid, stage):
    opened = cli("open", "--path", project, "--headless", "true")
    if not opened.get("path") or Path(opened["path"]).resolve() != project:
        raise RuntimeError("Unexpected project. Stopped before editing.")
    sid = opened["sessionId"]
    try:
        opts = dict(
            id=pid,
            mode=stage,
            geometry=layout(),
            notes=NOTES,
            faultControl=(stage == "bridge"),
        )
        return cli(
            "invoke",
            "--session",
            sid,
            "--code-file",
            Path(__file__).with_suffix(".js").resolve(),
            "--args",
            json.dumps(opts),
            "--timeout",
            110000,
        )
    finally:
        cli("session", "close", "--session", sid, "--destroy")


def linked(project, pid):
    profile = read(project)["profile"]
    sch = profile["schematics"]
    pages = profile["sheets"]
    if len(sch) == len(pages) == 1 and set(profile["pcbs"]) == {pid}:
        return (
            next(iter(pages.values()))["schematic_uuid"] == next(iter(sch))
            and next(iter(sch.values()))["board"] == profile["pcbs"][pid]["board"]
        )
    return False


def incomplete_tie(snapshot, pcb):
    """The only pre-bridge violations must be the two intended top overlaps."""
    tie = snapshot["tieId"]
    drc = snapshot.get("drc") or {}
    hits = drc.get("violations", [])
    # Depending on creation order, Pro reports the vertex of either polygon.
    # Compare the actual primitive IDs, not the DRC marker coordinates.
    adjacent = {}
    for line in pcb.read_text(encoding="utf8").splitlines():
        head, body = line.split("||", 1)
        item = json.loads(head)
        if (
            item["type"] != "FILL"
            or len(item["id"]) != 16
            or item["id"] == tie
            or body == "|"
        ):
            continue
        value = json.loads(body.removesuffix("|"))
        if value["layerId"] == 1 and value["fillStyle"] == "SOLID":
            adjacent[item["id"]] = value["netName"]
    if (
        not tie
        or snapshot["pass"] is not False
        or drc.get("totalCount") != 2
        or len(hits) != 2
        or any(
            v.get("errorType") != "Safe Spacing"
            or v.get("layerIds") != [1]
            or v.get("obj1Type") != "Fill Region"
            or v.get("obj2Type") != "Fill Region"
            or tie not in (v.get("obj1"), v.get("obj2"))
            or v.get("minDistance") != 0
            for v in hits
        )
        or sorted(adjacent.values()) != ["ANT_FEED", "GND"]
        or {frozenset([v["obj1"], v["obj2"]]) for v in hits}
        != {frozenset([tie, k]) for k in adjacent}
    ):
        raise ValueError("Unexpected contact outside the designated return bridge")
    return tie


def copper_bridge(pcb, tie, *, assign=False):
    """Verify exactly one small TPcbFill. Only edit our isolated, closed fixture."""
    records = pcb.read_text(encoding="utf8").splitlines()
    found = 0
    for i, line in enumerate(records):
        head, body = line.split("||", 1)
        kind = json.loads(head)["type"]
        if kind not in ("FILL", "PRIMITIVE", "PREFERENCE") or body == "|":
            continue
        value = json.loads(body.removesuffix("|"))
        if kind != "FILL":
            if not assign:
                continue
            # v4.1.128 may omit these UI defaults in new offline PCBs.
            key, default = (
                ("display", True) if kind == "PRIMITIVE" else ("preferenceConfig", "")
            )
            if key in value:
                continue
            value[key] = default
        elif json.loads(head)["id"] == tie:
            found += 1
            path = value["path"]
            if (
                value.get("layerId") != 1
                or value.get("fillStyle") != "SOLID"
                or value.get("netName") != ""
                or len(path) != 1
                or path[0][0] != "R"
                or len(path[0]) != 7
                or path[0][5:] != [0, 0]
                or not all(
                    same(a * 0.0254, b)
                    for a, b in zip(path[0][1:5], (3, -6.25, 1, 2.25))
                )
            ):
                raise ValueError("Wrong antenna bridge outline")
            if assign:
                if value.get("isBridgingCopper") or value.get("networkList"):
                    raise ValueError("Unexpected existing bridge")
                value.update(isBridgingCopper=True, networkList=["ANT_FEED", "GND"])
            elif value.get("isBridgingCopper") is not True or sorted(
                value["networkList"]
            ) != ["ANT_FEED", "GND"]:
                raise ValueError("Bridge changed after import")
        elif value.get("isBridgingCopper"):
            raise ValueError("Additional bridge found")
        else:
            continue
        if assign:
            records[i] = (
                head
                + "||"
                + json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                + ("|" if body.endswith("|") else "")
            )
    if found != 1:
        raise ValueError("Expected a single return bridge")
    if assign:
        pcb.write_text("\n".join(records), encoding="utf8", newline="\n")


def designators(pcb, ids, *, assign=False):
    """Place the three existing bottom attributes in separate rows on our closed fixture."""
    if set(ids) != set(POSES) or len(set(ids.values())) != 3:
        raise ValueError("Expected three distinct component identities")
    records = pcb.read_text(encoding="utf8").splitlines()
    seen = set()
    for i, line in enumerate(records):
        head, body = line.split("||", 1)
        if json.loads(head)["type"] != "ATTR" or body == "|":
            continue
        value = json.loads(body.removesuffix("|"))
        if (
            value.get("key") != "Designator"
            or value.get("parentId") not in ids.values()
        ):
            continue
        ref = value.get("value")
        if (
            ref not in ids
            or ref in seen
            or ids[ref] != value["parentId"]
            or value.get("layerId") != 4
            or value.get("valueVisible") is not True
            or value.get("keyVisible") is not False
            or value.get("mirror") is not False
            or value.get("origin") != "LEFT_BOTTOM"
        ):
            raise ValueError("Designator identity, appearance or side changed")
        seen.add(ref)
        expected = dict(
            x=round(14.2 / 0.0254, 4),
            y=round(-(POSES[ref][1] + 0.55) / 0.0254, 4),
            angle=0,
            fontSize=40,
            strokeWidth=6,
        )
        if assign:
            value.update(expected)
            records[i] = (
                head
                + "||"
                + json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                + ("|" if body.endswith("|") else "")
            )
        elif any(not same(value[k], v) for k, v in expected.items()):
            raise ValueError("Designator moved during sync: " + ref)
    if seen != set(POSES):
        raise ValueError("Missing native bottom designator")
    if assign:
        pcb.write_text("\n".join(records), encoding="utf8", newline="\n")


def schematic_notes(sheet, *, assign=False):
    """Check our page only. Pro 4.1.128 omits strikeout on newly created canvas text."""
    records = sheet.read_text(encoding="utf8").splitlines()
    page = False
    expected = {v: (y, size, bold) for y, v, size, bold in NOTES}
    for i, line in enumerate(records):
        head, body = line.split("||", 1)
        kind = json.loads(head)["type"]
        if kind == "DOCHEAD":
            page = json.loads(body.removesuffix("|"))["docType"] == "SCH_PAGE"
        if not page or kind != "TEXT" or body == "|":
            continue
        value = json.loads(body.removesuffix("|"))
        if (
            value.get("x") != 430
            or expected.pop(value.get("value"), None)
            != (value.get("y"), value.get("fontSize"), bool(value.get("fontWeight")))
            or value.get("rotation") != 0
            or value.get("strikeout", False)
        ):
            raise ValueError("Unexpected assembly note")
        if assign and "strikeout" not in value:
            value["strikeout"] = False
            records[i] = (
                head
                + "||"
                + json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                + ("|" if body.endswith("|") else "")
            )
        if "strikeout" not in value:
            raise ValueError("Missing assembly note field after reimport")
    if expected:
        raise ValueError("Missing assembly note")
    if assign:
        sheet.write_text("\n".join(records), encoding="utf8", newline="\n")


def validate_format(path):
    verdict = cli("format", "validate", "--file", path)
    if verdict.get("ok") is not True:
        raise ValueError("Inspect on-disk EDA format: " + str(verdict.get("summary")))


def fault(evidence):
    violations = evidence["drc"]["violations"] if evidence.get("drc") else []
    wire = evidence.get("faultId")
    ref = evidence["pins"]["C2"]["pid"]
    if (
        not wire
        or not ref
        or evidence["pass"] is not False
        or not any(
            v["errorType"] == "Safe Spacing"
            and v["layerIds"] == [2]
            and v["minDistance"] == 0
            and any(
                v["obj" + a] == wire
                and v["obj" + a + "Type"] == "Track"
                and v["obj" + b].startswith(ref)
                and v["obj" + b + "Type"] == "SMD Pad"
                for a, b in (("1", "2"), ("2", "1"))
            )
            for v in violations
        )
    ):
        raise ValueError("Injected P2 bridge was not detected")
    return dict(site="P2", detected=True, violations=len(violations))


def check_created(data, expected, current):
    initial = data.get("created", {})
    if set(initial) != set(current) or any(
        item["pid"] != current[name]
        or (item["unique"], item["pkg"]["uuid"]) != expected[name]
        for name, item in initial.items()
    ):
        raise ValueError("Native component replaced during import")


def check_project(board, tie):
    check = board["interface_check"]
    centers = board["pad_centers"]
    if (
        board["size_mm"] != [23, 45]
        or board["unresolved"] != 0
        or len(centers) != 6
        or {p["ref"] + "." + p["pin"] for p in centers} != set(PADS)
        or board["bridges"]
        != [dict(id=tie, layer=1, networks=["ANT_FEED", "GND"], valid=True)]
        or check.get("ok") is not False
        or check.get("editable") != []
        or check.get("reason") != "review_copper_bridge " + tie
    ):
        raise ValueError("Ambiguous native PCB or unprotected RF bridge")
    for p in centers:
        key = p["ref"] + "." + p["pin"]
        _, net, x, y = PADS[key]
        if (
            p["layer"] != 2
            or p["net"] != net
            or not same(p["x_mm"], x)
            or not same(p["y_mm"], y)
        ):
            raise ValueError("Offline footprint mismatch at " + key)
    return dict(pins=len(centers), editable=False, reason="review_copper_bridge")


def review(out, pcb):
    schematic = read(out / "schematic.json")
    expected = netlist(schematic["list"])
    if schematic["errors"] != []:
        raise ValueError("Schematic DRC failed")
    ids = None
    for stage in ("layout", "resync", "read"):
        data = read(out / (stage + ".json"))
        if stage != "read" and not data.get("schematic"):
            raise ValueError("Missing schematic import evidence")
        if stage == "layout":
            tie = incomplete_tie(data, pcb)
            copper_bridge(pcb, tie)
            # Check the imported pin assignment even before the bridge is applied.
        current = positions(data, expected, pre_bridge=stage == "layout")
        if stage == "layout":
            check_created(data, expected, current)
        if ids and current != ids:
            raise ValueError("Component ID changed across sync or reopen")
        ids = current
    disk_nets(pcb, ids)
    designators(pcb, ids)
    schematic_notes(next(pcb.parent.parent.rglob("*.esch2")))
    from product import audit

    project = pcb.parent.parent / "Antenna.eprj3"

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "audit"
        audit(project, target)
        offline = check_project(read(target / "board1.json"), tie)
    fab = out / "checks"
    png = (fab / "schematic.png").read_bytes()
    if (
        not png.startswith(b"\x89PNG\r\n\x1a\n")
        or int.from_bytes(png[16:20], "big") != 1400
    ):
        raise ValueError("Missing single-page schematic preview")
    result = dict(
        kind="native_bridge",
        assembly_notes=len(NOTES),
        project=project.relative_to(out).as_posix(),
        sync_attempts=2 if project.parent.name == "retry" else 1,
        orderable=False,
        pcb_drc=True,
        schematic_drc=True,
        reimported=True,
        reopened=True,
        assigned_pins=6,
        native_created=3,
        offline=offline,
        networks=["RF", "ANT_FEED", "GND"],
        return_bridge=dict(
            layer=1, networks=["ANT_FEED", "GND"], bounds_mm=[3, 6.25, 4, 8.5]
        ),
        pours=2,
        assembly=assembly(fab / "bom.tsv", fab / "placement.tsv"),
        copper=inspect(fab / "review-only.zip", True),
        negative_control=fault(read(out / "bridge.json")),
        sha256={
            p.name: digest(p)
            for p in (
                pcb,
                next(project.parent.rglob("*.esch2")),
                fab / "schematic.png",
                fab / "bom.tsv",
                fab / "placement.tsv",
                fab / "review-only.zip",
            )
        },
    )
    save(out / "verified.json", result)
    return result


def resync(project, pid, pcb):
    """Only retry an interrupted import on an untouched copy after the old session is closed."""
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "snapshot"
        shutil.copytree(project.parent, snapshot)
        try:
            result = invoke(project, pid, "resync")
        except RuntimeError as exc:
            detail = exc.args[0] if exc.args else None
            if not isinstance(detail, dict) or detail.get("code") != "REQUEST_TIMEOUT":
                raise
            for row in cli("session", "list"):
                if row["status"] == "alive" and (
                    not row.get("path")
                    or Path(row["path"]).resolve() == project.resolve()
                ):
                    raise RuntimeError("Review the timed-out project session") from exc
            # A timed-out editor may have persisted a partial change. Do not
            # trust or modify its project again, even if the files look clean.
            retry = project.parent.with_name("retry")
            shutil.copytree(snapshot, retry)
            pcb = retry / pcb.relative_to(project.parent)
            project = retry / project.name
            notice(
                "Resync timed out. Replayed the pre-import snapshot in a separate project."
            )
            result = invoke(project, pid, "resync")
        return result, project, pcb


def run(out):
    # Refuse to begin if physical copper review is unavailable.
    import shapely

    if not hasattr(shapely, "get_parts"):
        raise RuntimeError("Install Shapely 2 before running the trial")
    out = out.resolve()
    if out.exists():
        raise FileExistsError("Use a fresh directory")
    doctor = cli("doctor")
    if doctor.get("connected") and not doctor.get("versionMatch"):
        raise RuntimeError("EDA bridge version mismatch")
    pid, project, pcb = blank(out / "project")
    for stage in ("init", "schematic", "layout", "resync", "read"):
        if stage == "resync":
            data, project, pcb = resync(project, pid, pcb)
        else:
            data = invoke(project, pid, stage)
        if stage == "read":
            folder = out / "checks"
            folder.mkdir()
            for name, target in [
                ("bom", "bom.tsv"),
                ("placement", "placement.tsv"),
                ("gerber", "review-only.zip"),
                ("drawing", "schematic.png"),
            ]:
                if data.get(name):
                    (folder / target).write_bytes(
                        base64.b64decode(data.pop(name), validate=True)
                    )
        save(out / (stage + ".json"), data)
        if stage == "init":
            for _ in range(50):
                if linked(project, pid):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("No persisted schematic and PCB link")
        if stage == "schematic":
            sheet = next(project.parent.rglob("*.esch2"))
            schematic_notes(sheet, assign=True)
            validate_format(sheet)
        if stage == "layout":
            tie = incomplete_tie(data, pcb)
            copper_bridge(pcb, tie, assign=True)
            designators(
                pcb, {ref: p["pid"] for ref, p in data["pins"].items()}, assign=True
            )
            validate_format(pcb)
        if stage in ("resync", "read") and data.get("pass") is not True:
            raise ValueError("Inspect " + stage + " DRC")
    copper_bridge(pcb, tie)
    validate_format(pcb)
    validate_format(next(project.parent.rglob("*.esch2")))
    before = digest(pcb)
    clone = out / "fault-control"
    shutil.copytree(project.parent, clone)
    negative = invoke(clone / project.name, pid, "bridge")
    save(out / "bridge.json", negative)
    if digest(pcb) != before:
        raise RuntimeError("Trial PCB changed during negative control")
    return review(out, pcb)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path)
    ap.add_argument(
        "--system-library",
        action="store_true",
        required=True,
        help="Look up C21189 and C77029 in the system library",
    )
    args = ap.parse_args()
    with outcome(args.output):
        print(run(args.output))
