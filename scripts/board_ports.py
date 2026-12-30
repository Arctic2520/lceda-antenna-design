"""Resolve package-specific RF ports, then follow the passive network by pin."""

from collections import defaultdict
import json
from pathlib import Path
import re

from board_inputs import text, require

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "rf"
GROUND = {"GND", "AGND", "GND_RF", "RF_GND", "PGND", "DGND"}


def catalogue():
    config = json.loads((ASSETS / "ports.json").read_text(encoding="utf-8"))
    families = json.loads((ASSETS / "rules.json").read_text(encoding="utf-8"))
    require(config["schema"] == "rf-ports/1", "catalogue_version")
    variants = {}
    for row in config["variants"]:
        rule = families[row["family"]]
        count = row["lead_count"]
        pins = [
            dict(pin=rule["pin"], name=rule["function"], role="communication"),
            *row["extra"],
        ]
        require(
            rule["package"] == f"QFN{count}"
            and len({int(p["pin"]) for p in pins}) == len(pins)
            and all(1 <= int(p["pin"]) <= count for p in pins),
            "invalid_port_table",
        )
        for model in row["models"]:
            require(model not in variants, "duplicate_radio_variant")
            variants[model] = dict(
                row,
                ports=pins,
                package=rule["package"],
                sources=rule["sources"],
                revision=rule["revision"],
            )
    return variants, config["modules"]


def ground(n):
    return n.strip().rsplit("/", 1)[-1].upper() in GROUND


def identify(parts, rows):
    """Module markings on either side veto an otherwise plausible chip match."""
    variants, modules = catalogue()
    by_ref = defaultdict(dict)
    for r in rows:
        by_ref[r["ref"]][r["pin"]] = r
    found = []
    for ref, records in sorted(by_ref.items()):
        part = parts.get(ref, {})
        model = text(part.get("model")).upper()
        package = text(part.get("package")).upper()
        schematic = {
            r["schematic_model"].upper()
            for r in records.values()
            if r.get("schematic_model")
        }
        labels = " ".join([model, package, *sorted(schematic)])
        module = next((m for m in modules if m in labels), None)
        if not module and not re.search(r"WS63|ESP32[-_ ]?C3", labels):
            continue
        item = dict(
            ref=ref,
            model=model,
            schematic_models=sorted(schematic),
            package=package,
            ports=[],
            issues=[],
            sources=[],
            pcb_present=bool(part),
        )
        found.append(item)
        if not part:
            item.update(kind="schematic_only", issues=["missing_pcb_component"])
            continue
        if module:
            item.update(kind="module", issues=["module_external_port_unverified"])
            continue
        if model not in variants:
            item.update(kind="unknown", issues=["unsupported_variant"])
            continue
        rule = variants[model]
        item.update(
            kind="chip",
            sources=rule["sources"],
            revision=rule["revision"],
            family=rule["family"],
        )
        if schematic != {model}:
            item["issues"].append("model_mismatch")
        if not re.fullmatch(
            r"(?:V|L|W)?QFN[-_ ]?" + str(rule["lead_count"]) + r"(?:$|[-_ ].*)", package
        ):
            item["issues"].append("package_mismatch")
        physical = [text(p.get("num")) for _, p in part.get("pads", [])]
        if any(physical.count(str(i)) != 1 for i in range(1, rule["lead_count"] + 1)):
            item["issues"].append("pinout_incomplete")
        for spec in rule["ports"]:
            pin = spec["pin"]
            r = records.get(pin, {})
            terminal = ref + "." + pin
            name = r.get("schematic", {}).get("name", "").upper()
            n = r.get("net", "")
            role = spec["role"]
            issues = []
            if not r or r["status"] == "review":
                issues.append("pin_evidence_conflict")
            if name != spec["name"]:
                issues.append("function_mismatch")
            if role == "ground" and not ground(n):
                issues.append("pin40_not_ground")
            if role != "ground":
                if not n and role == "communication":
                    issues.append("no_rf_net")
                if n and (
                    ground(n)
                    or n.upper() in ("NC", "N/C")
                    or n.lower().startswith("unconnected-")
                ):
                    issues.append("invalid_rf_net")
                if role == "communication" and n.upper() in ("RFI", "RADAR_RX"):
                    issues.append("radar_net")
            item["ports"].append(
                dict(spec, terminal=terminal, net=n, observed_name=name, issues=issues)
            )
        if (
            len(item["ports"]) > 1
            and item["ports"][0]["net"]
            and item["ports"][0]["net"] == item["ports"][1]["net"]
        ):
            item["issues"].append("shared_chip_ports")
    return found


def role(ref):
    return re.sub("[0-9]+$", "", ref.upper())


def trace(parts, rows, devices):
    """Follow an unbranched RF chain. Shared-node shunts need independent evidence."""
    by_net = defaultdict(list)
    by_key = {r["terminal"]: r for r in rows}
    for p in parts.values():
        for pin, n in p["pins"].items():
            by_net[n].append((p["ref"], pin))
    paths = []
    for chip in devices:
        for port in chip["ports"]:
            if port["role"] == "ground" or not port["net"]:
                continue
            path = dict(
                source=port["terminal"],
                role=port["role"],
                steps=[],
                terminal=None,
                protected=[],
                candidates=[],
                grounds=[],
                issues=sorted(set(chip["issues"] + port["issues"])),
            )
            paths.append(path)
            n = port["net"]
            prev = chip["ref"]
            visited = set()
            while n:
                if n in visited or len(visited) >= 12:
                    path["issues"].append("network_cycle")
                    break
                visited.add(n)
                pads = sorted(f"{r}.{pin}" for r, pin in by_net[n])
                stage = dict(net=n, pads=pads, shunts=[], series=None)
                path["steps"].append(stage)
                onward = []
                for r, pin in by_net[n]:
                    key = r + "." + pin
                    if by_key[key]["status"] != "matched":
                        path["issues"].append("schematic_disagreement")
                    if r == prev:
                        continue
                    other = parts[r]["pins"]
                    rest = [v for j, v in other.items() if j != pin]
                    if role(r) in ("ANT", "AE") and (
                        not rest or all(ground(t) for t in rest)
                    ):
                        onward.append((r, None, key))
                    elif role(r) in ("R", "C", "L") and len(rest) == 1 and rest[0] != n:
                        if ground(rest[0]):
                            stage["shunts"].append(r)
                        else:
                            onward.append((r, rest[0], None))
                    else:
                        path["issues"].append("unknown_rf_branch")
                    for j, g in other.items():
                        if not ground(g):
                            continue
                        if by_key[r + "." + j]["status"] != "matched":
                            path["issues"].append("ground_pin_conflict")
                        path["grounds"].append(r + "." + j)
                stage["shunts"].sort()
                if len(onward) != 1:
                    path["issues"].append(
                        "branch_ambiguous" if onward else "terminal_missing"
                    )
                    break
                prev, n, terminal = onward[0]
                if terminal:
                    path["terminal"] = terminal
                else:
                    stage["series"] = prev
            chip_grounds = []
            for j, g in parts[chip["ref"]]["pins"].items():
                if ground(g):
                    key = chip["ref"] + "." + j
                    path["grounds"].append(key)
                    ground_name = (
                        by_key[key].get("schematic", {}).get("name", "").upper()
                    )
                    if (
                        ground_name
                        in GROUND | {"VSS", "EP", "EPAD", "GND_PAD", "EXPOSED_PAD"}
                        and by_key[key]["status"] == "matched"
                    ):
                        chip_grounds.append(key)
                    if by_key[key]["status"] != "matched":
                        path["issues"].append("ground_pin_conflict")
            path["chip_grounds"] = sorted(chip_grounds)
            if not chip_grounds:
                path["issues"].append("ground_pin_missing")
            grounds = {by_key[k]["net"] for k in path["grounds"]}
            if len(grounds) != 1:
                path["issues"].append("ground_net_ambiguous")
            path["ground"] = next(iter(grounds)) if len(grounds) == 1 else None
            path["grounds"] = sorted(set(path["grounds"]))
            if board_issues := sorted({x for q in chip["ports"] for x in q["issues"]}):
                path["issues"].extend(board_issues)
            _classify(path, parts)
            path["issues"] = sorted(set(path["issues"]))
    return paths


def _classify(path, parts):
    """Do not convert a candidate into a placement or matching authorization."""
    steps = path["steps"]
    passives = [p for s in steps for p in [*s["shunts"], s["series"]] if p]
    path["protected"] = passives
    if path["role"] != "communication" or path["issues"]:
        return
    if len(steps) != 3 or [len(s["shunts"]) for s in steps] != [1, 2, 1]:
        path["issues"].append("matching_site_unconfirmed")
        return
    a, b, c = steps
    if (
        role(a["series"]) != "L"
        or role(b["series"]) not in ("L", "R", "C")
        or any(role(r) != "C" for r in (a["shunts"] + b["shunts"] + c["shunts"]))
    ):
        path["issues"].append("matching_site_unconfirmed")
        return

    def size(ref):
        m = re.search(r"(?<!\d)(0201|0402|0603)(?!\d)", parts[ref]["package"])
        return m.group(1) if m else None

    small = size(a["series"])
    large = size(b["series"])
    if (
        not small
        or not large
        or small == large
        or size(a["shunts"][0]) != small
        or size(c["shunts"][0]) != large
        or {size(x) for x in b["shunts"]} != {small, large}
        or small > large
    ):
        path["issues"].append("shared_shunts_ambiguous")
        return
    p, q = sorted(b["shunts"], key=size)
    path["protected"] = [a["shunts"][0], a["series"], p]
    path["candidates"] = [q, b["series"], c["shunts"][0]]
    path["basis"] = "topology_and_package_only"
