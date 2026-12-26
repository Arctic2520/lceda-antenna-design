"""Read-only placement diagnostics for JLCEDA Pro archives and folder projects."""

import argparse
import hashlib
from rf_guard import review, panel, needs_review, ws63_ports
import collections
import json
import math
import re
import zipfile
from html import escape
from pathlib import Path
from antenna import save
from rf_path import RADIO, trace, summary

UNIT = 0.0254
SIDES = {"top": "上边", "right": "右边", "bottom": "下边", "left": "左边"}


def documents(text):
    doc = None
    rows = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        a, b = line.removesuffix("|").split("||", 1)
        a = json.loads(a)
        b = json.loads(b) if b else None
        kind = a["type"]
        if kind == "DOCHEAD":
            if doc:
                yield doc, list(rows.values())
            doc = b
            rows = {}
        elif doc:
            key = (kind, a.get("id", ""))
            if b is None:
                rows.pop(key, None)
            else:
                rows[key] = (*key, b)
    if doc:
        yield doc, list(rows.values())


def legacy(text):
    keys = {
        "LINE": "netName layerId startX startY endX endY width",
        "VIA": "netName ruleName centerX centerY holeDiameter viaDiameter",
        "COMPONENT": "layerId x y angle",
        "ATTR": "parentId layerId x y key value",
        "POLY": "netName layerId width path",
        "POUR": "netName layerId width name order path",
    }
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        a = json.loads(line)
        k = a[0]
        if k == "PAD_NET":
            rows.append((k, json.dumps([k, a[1], a[2], a[4]]), {"padNet": a[3]}))
        elif k in keys:
            rows.append((k, a[1], dict(zip(keys[k].split(), a[3:]))))
        elif k in ("FILL", "REGION", "PAD"):
            rows.append(("UNMAPPED", a[1], {}))
    return rows


def library(docs):
    lib = {}
    for d, rows in docs:
        if d["docType"] not in ("DEVICE", "FOOTPRINT"):
            continue
        entry = (
            next((v.get("title", "") for k, i, v in rows if k == "META"), ""),
            [v for k, i, v in rows if k == "PAD"],
        )
        if d["uuid"] in lib and lib[d["uuid"]] != entry:
            raise ValueError("Ambiguous library identity")
        lib[d["uuid"]] = entry
    return lib


def pad_position(x, y, layer, angle, dx, dy):
    """Pro mirrors local Y before in-plane rotation on bottom-side packages."""
    if layer == 2:
        dy = -dy
    return (
        x + dx * math.cos(angle) - dy * math.sin(angle),
        -(y + dx * math.sin(angle) + dy * math.cos(angle)),
    )


def load(path):
    if path.suffix.lower() == ".eprj3":
        docs = []
        for p in sorted((path.parent / "pcb").glob("*.epcb2")):
            embedded = list(documents(p.read_text(encoding="utf-8-sig")))
            local = library(embedded)
            docs.extend(
                (dict(d, local_library=local), rows)
                for d, rows in embedded
                if d["docType"] == "PCB"
            )
        return docs
    docs = []
    with zipfile.ZipFile(path) as z:
        files = [
            s
            for s in z.infolist()
            if s.filename.lower().endswith(
                (".epru", ".epcb2", ".epcb", ".efoo", "project.json")
            )
        ]
        if sum(s.file_size for s in files) > 200_000_000:
            raise ValueError("Archive exceeds inspection budget")
        catalog = {}
        for item in files:
            if item.filename == "project.json":
                catalog = json.loads(z.read(item).decode("utf-8-sig"))
                for key, value in catalog.get("devices", {}).items():
                    docs.append(
                        (dict(docType="DEVICE", uuid=key), [("META", "", value)])
                    )
        for item in files:
            text = z.read(item).decode("utf-8-sig")
            if item.filename.lower().endswith("project.json"):
                continue
            if item.filename.lower().endswith(".efoo"):
                key = Path(item.filename).stem
                footprint = [("META", "", catalog.get("footprints", {}).get(key, {}))]
                for line in text.splitlines():
                    if not line.strip():
                        continue
                    a = json.loads(line)
                    if a and a[0] == "PAD":
                        dims = a[10]
                        shape = {}
                        if len(dims) > 2 and all(
                            isinstance(x, (int, float)) for x in dims[1:3]
                        ):
                            shape = dict(width=dims[1], height=dims[2])
                        footprint.append(
                            (
                                "PAD",
                                a[1],
                                dict(centerX=a[6], centerY=a[7], defaultPad=shape),
                            )
                        )
                docs.append((dict(docType="FOOTPRINT", uuid=key), footprint))
                continue
            if item.filename.lower().endswith(".epcb"):
                docs.append(
                    (dict(docType="PCB", uuid=Path(item.filename).stem), legacy(text))
                )
            else:
                docs.extend(documents(text))
    return docs


def bounds(path):
    if path[0] == "R":
        _, x, y, w, h, *_ = path
        return x, -y, x + w, -y + h
    if path[0] == "CIRCLE":
        _, x, y, r, *_ = path
        return x - r, -y - r, x + r, -y + r
    pts = []
    i = 0
    while i < len(path):
        if path[i] == "L":
            i += 1
        elif path[i] == "ARC":
            i += 2
        if i + 1 >= len(path) or not all(
            isinstance(v, (int, float)) for v in path[i : i + 2]
        ):
            raise ValueError("Unknown contour")
        pts.append((path[i], -path[i + 1]))
        i += 2
    x, y = zip(*pts)
    return min(x), min(y), max(x), max(y)


def edge_summary(data):
    """Keep one hit per displayed envelope. Multi-edge hits are intentional."""
    result = {}
    for edge in SIDES:
        hits = [
            dict(
                index=i,
                id=t["id"],
                kind=t["kind"],
                layer=t["layer"],
                net=t["net"],
                **({k: t[k] for k in ("model", "nets") if k in t}),
                box_mm=t["box"],
                reason="intersects_edge_strip",
            )
            for i, t in enumerate(data["items"])
            if edge in t["edges"]
        ]
        result[edge] = dict(count=len(hits), hits=hits)
    return result


def analyze(rows, lib, depth, feed=None, profile=None):
    if type(depth) not in (int, float) or not 0 < depth < 1000:
        raise ValueError("Invalid edge inspection depth in mm")
    outline = [v["path"] for k, i, v in rows if k == "POLY" and v.get("layerId") == 11]
    if len(outline) != 1:
        raise ValueError("Expected one board contour")
    left, top, right, bottom = bounds(outline[0])
    w, h = (right - left) * UNIT, (bottom - top) * UNIT
    if min(w, h) <= 0:
        raise ValueError("Invalid board")
    attrs = collections.defaultdict(dict)
    nets = collections.defaultdict(dict)
    for k, i, v in rows:
        if k == "ATTR":
            attrs[v["parentId"]][v["key"]] = v.get("value")
        if k == "PAD_NET":
            _, parent, pin, *_ = json.loads(i)
            if v.get("padNet"):
                if str(pin) in nets[parent] and nets[parent][str(pin)] != v["padNet"]:
                    raise ValueError("Conflicting net assignments for one pad")
                nets[parent][str(pin)] = v["padNet"]
    items = []
    bridges = []
    pad_centers = []
    parts = []
    modules = []
    feeds = []
    unknown = []

    def unresolved(reason):
        unknown.append(dict(id=str(i), kind=k, layer=layer, reason=reason))

    def add(kind, key, box, layer, net="", line=None):
        x, y, u, v = box
        coords = [round(n * UNIT, 4) for n in (x - left, y - top, u - left, v - top)]
        a, b, c, d = coords
        if a > w or b > h or c < 0 or d < 0:
            return
        edges = [
            e
            for e, dist in zip(("top", "right", "bottom", "left"), (b, w - c, h - d, a))
            # Use the same 0.1 µm lattice at both ends. A rounded right/bottom
            # box subtracted from a raw mil extent must not create a phantom hit.
            if round(dist, 4) < depth - 1e-6
        ]
        attributes = {}
        if kind in ("COMPONENT", "ANCHOR"):
            attributes = dict(
                model=net, nets=sorted({n for n in nets[i].values() if n})
            )
            net = ""
        items.append(
            dict(
                kind=kind,
                id=str(key),
                layer=layer,
                net=net,
                **attributes,
                box=coords,
                edges=edges,
                line=line,
            )
        )

    for k, i, v in rows:
        layer = v.get("layerId", 0)
        net = v.get("netName", "")
        if k == "LINE" and (layer in (1, 2) or 15 <= layer <= 46):
            x, y, u, t = v["startX"], -v["startY"], v["endX"], -v["endY"]
            r = v["width"] / 2
            add(
                k,
                i,
                (min(x, u) - r, min(y, t) - r, max(x, u) + r, max(y, t) + r),
                layer,
                net,
                [
                    (x - left) * UNIT,
                    (y - top) * UNIT,
                    (u - left) * UNIT,
                    (t - top) * UNIT,
                    2 * r * UNIT,
                ],
            )
        elif k in ("VIA", "PAD"):
            x, y = v["centerX"], -v["centerY"]
            pad = v.get("defaultPad", {})
            r = (
                max(v.get("viaDiameter", 0), pad.get("width", 0), pad.get("height", 0))
                / 2
            )
            if not r and pad.get("path"):
                add(k, i, bounds(pad["path"]), layer, net)
            elif r:
                add(k, i, (x - r, y - r, x + r, y + r), layer, net)
            else:
                unresolved("missing_pad_geometry")
        elif k in ("POUR", "FILL", "REGION"):
            if k == "FILL" and (v.get("isBridgingCopper") or v.get("networkList")):
                networks = v.get("networkList")
                valid = (
                    v.get("isBridgingCopper") is True
                    and isinstance(networks, list)
                    and all(isinstance(n, str) and n.strip() for n in networks)
                    and len(set(networks)) == len(networks) >= 2
                    and layer in (1, 2)
                    and v.get("fillStyle") == "SOLID"
                    and not net
                )
                bridges.append(
                    dict(
                        id=str(i),
                        layer=layer,
                        networks=networks if valid else [],
                        valid=bool(valid),
                    )
                )
                if not valid:
                    unresolved("invalid_copper_bridge")
                net = " ↔ ".join(networks) if valid else "待核对"
                k = "BRIDGE"
            for path in v["path"]:
                try:
                    add(k, i, bounds(path), layer, net)
                except (ValueError, TypeError, IndexError):
                    unresolved("unsupported_contour")
        elif k == "COMPONENT":
            a = attrs[i]
            ref = a.get("Designator") or i
            title, pads = lib.get(a.get("Footprint"), ("", []))
            model = lib.get(a.get("Device"), ("", []))[0] or title
            x, y = v["x"], v["y"]
            angle = math.radians(v.get("angle", 0))
            model = str(
                a.get("Manufacturer Part")
                or a.get("Model")
                or model
                or a.get("Value")
                or ""
            )
            parts.append(dict(ref=ref, model=model, package=title, pins=nets[i]))
            if RADIO.search(str((model, title))):
                modules.append(
                    dict(
                        ref=ref,
                        model=model,
                        package=title,
                        x_mm=round((x - left) * UNIT, 3),
                        y_mm=round((top - y) * UNIT, 3),
                        pins=nets[i],
                    )
                )
            for pin, n in nets[i].items():
                if re.fullmatch(
                    r"(?:ANT(?:ENNA)?|RF)(?:[_-]?(?:IN|OUT|P|N|\d+))?", n, re.I
                ):
                    feeds.append(dict(ref=ref, pin=pin, net=n))
            boxes = []
            contacts = []
            for p in pads:
                dx, dy = p["centerX"], p["centerY"]
                X, Y = pad_position(x, y, layer, angle, dx, dy)
                if p.get("num") is not None:
                    number = str(p["num"])
                    pad_centers.append(
                        dict(
                            ref=ref,
                            pin=number,
                            layer=layer,
                            net=nets[i].get(number, ""),
                            x_mm=round((X - left) * UNIT, 5),
                            y_mm=round((Y - top) * UNIT, 5),
                        )
                    )
                pad = p["defaultPad"]
                # A rotated rectangle or ellipse always contains its inscribed disk.
                if (
                    layer == 1
                    and p.get("layerId") == 1
                    and p.get("num") is not None
                    and pad.get("padType") in ("RECT", "ELLIPSE")
                    and not any(
                        p.get(k)
                        for k in ("hole", "padOffsetX", "padOffsetY", "specialPad")
                    )
                    and min(pad.get("width", 0), pad.get("height", 0)) > 0
                ):
                    contacts.append(
                        dict(
                            pin=str(p["num"]),
                            x=(X - left) * UNIT,
                            y=(Y - top) * UNIT,
                            radius=min(pad["width"], pad["height"]) * UNIT / 2,
                        )
                    )
                r = math.hypot(pad.get("width", 0), pad.get("height", 0)) / 2
                if r:
                    boxes.append((X - r, Y - r, X + r, Y + r))
                else:
                    unresolved("unknown_footprint_pad")
            if profile and "rule" in profile:
                parts[-1]["contacts"] = contacts
            if boxes:
                lefts, t, r, b = zip(*boxes)
                add(k, ref, (min(lefts), min(t), max(r), max(b)), layer, model)
            else:
                unresolved("footprint_without_bounds")
                add("ANCHOR", ref, (x - 4, -y - 4, x + 4, -y + 4), layer, model)
        elif (
            profile
            and "rule" in profile
            and k
            not in (
                "META",
                "ATTR",
                "LAYER",
                "LAYER_PHYS",
                "CANVAS",
                "PREFERENCE",
                "ACTIVE_LAYER",
                "PRIMITIVE",
                "RULE",
                "RULE_TEMPLATE",
                "NET",
                "PAD_NET",
                "SILK_OPTS",
                "D3_ATTRIBUTE",
                "PANELIZE",
            )
            and not (k == "POLY" and layer == 11)
        ):
            unresolved("unreviewed_primitive")
        elif k in ("UNMAPPED", "ARC", "TEARDROP"):
            unresolved("unsupported_primitive")
    data = dict(
        size_mm=[round(w, 3), round(h, 3)],
        frame="rectangle" if outline[0][0] == "R" else "endpoint envelope",
        depth_mm=depth,
        counts=dict(collections.Counter(k for k, i, v in rows)),
        modules=modules,
        bridges=bridges,
        pad_centers=pad_centers,
        rf_paths=trace(parts, feed),
        feed_candidates=feeds,
        unresolved=len(unknown),
        unresolved_items=unknown,
        method="edge_envelope",
        items=items,
    )
    data["edges"] = edge_summary(data)
    ports = ws63_ports(parts)
    if ports:
        data["ws63_ports"] = ports
        if not profile:
            for row in ports:
                if (
                    row["source"]
                    and not any(
                        p["source"] + "." + p["pin"] == row["source"]
                        for p in data["rf_paths"]
                    )
                    and not feed
                ):
                    for path in trace(parts, row["source"]):
                        path.update(
                            evidence="package pin, schematic required",
                        )
                        data["rf_paths"].append(path)

    if profile and "rule" in profile:
        check, path = review(parts, profile, data)
        data["interface_check"] = check
        nets = profile.get("nets")
        if isinstance(nets, list) and all(isinstance(n, str) for n in nets):
            refs = [
                p["ref"] for p in parts if set(p["pins"].values()).intersection(nets)
            ]
            overlay = dict(nets=nets, refs=refs)
            rect = profile.get("keepout_mm")
            if (
                isinstance(rect, list)
                and len(rect) == 4
                and all(type(t) in (int, float) and math.isfinite(t) for t in rect)
                and 0 <= rect[0] < rect[2] <= w
                and 0 <= rect[1] < rect[3] <= h
            ):
                overlay["rect"] = rect
            data["rf_overlay"] = overlay
        data["rf_paths"] = [path] if path else data["rf_paths"]
    elif profile:
        from rf_path import validate

        data["interface_check"] = validate(data["rf_paths"], profile)
    if not (profile and "rule" in profile) and (
        any(needs_review(p["model"]) for p in data["rf_paths"]) or ports
    ):
        reason = "chip_profile_required"
        if len(ports) == 1 and not ports[0]["source"]:
            reason = ports[0]["reason"]
        data["interface_check"] = dict(ok=False, reason=reason, editable=[])
    signal_nets = {
        step["net"] for row in data["rf_paths"] for step in row.get("steps", [])
    }
    signal_nets.update(data.get("rf_overlay", {}).get("nets", []))
    signal_nets.update(p["net"] for p in feeds)
    # Unknown bridges and any bridge touching the RF path need an independent
    # physical review. A net list cannot establish local isolation after pours.
    for bridge in bridges:
        if (
            not bridge["valid"]
            or signal_nets.intersection(bridge["networks"])
            or any(re.match(r"^(?:RF|ANT)(?:_|$)", n, re.I) for n in bridge["networks"])
        ):
            data["interface_check"] = dict(
                ok=False, reason="review_copper_bridge " + bridge["id"], editable=[]
            )
            break
    if not data.get("interface_check", {}).get("ok", True):
        for p in data["rf_paths"]:
            p["status"] = "blocked"
    # Preserve the exact path bound to a successful signed-off interface.
    if ports and not data["interface_check"]["ok"]:
        for path in data["rf_paths"]:
            path["ws63_candidate"] = any(
                row["source"] == path["source"] + "." + path["pin"] for row in ports
            )
    return data


def edge_panel(data):
    check = data.get("geometry_check") or {}
    exact = check.get("edges") if check.get("complete") else None
    rows = []
    for side, label in SIDES.items():
        strip = exact[side]["strip_mm"] if exact else None
        near = exact[side].get("nearest_id") if exact else None
        extent = f"{strip:.3f} mm" if strip is not None else "待核对"
        rows.append(
            f"<tr><th>{label}</th><td>{data['edges'][side]['count']}</td><td>{extent}</td><td>{escape(str(near or '—'))}</td></tr>"
        )
    return (
        "<details open><summary>四边初筛与铜层检查</summary>"
        "<table><thead><tr><th>板边</th><th>检查区图元数</th><th>整边空带</th><th>最近铜形 ID</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>"
        "<p>整边空带按支持的原工程铜层模型计算。请另行核对天线净空和参考地。</p></details>"
    )


def render(data):
    if data.get("inspection_error"):
        return (
            '<!doctype html><meta charset="utf-8"><title>板框待核对</title><h1>板框待核对</h1><p>'
            + escape(data["inspection_error"])
            + "</p><p>无法检查四边，请先确认板框。未生成落图方案。</p>"
        )
    w, h = data["size_mm"]
    depth = data["depth_mm"]
    colors = {
        "LINE": "#4bd6c2",
        "VIA": "#ffc675",
        "PAD": "#fcde82",
        "COMPONENT": "#8faeff",
        "ANCHOR": "#a4adff",
        "REGION": "#ff8898",
        "FILL": "#6879a3",
        "BRIDGE": "#ffc873",
        "POUR": "#446e84",
    }
    modules = {m["ref"] for m in data["modules"]}
    check = data.get("interface_check", {})
    blocked_ids = set(check.get("blocked_ids", []))
    overlay = data.get("rf_overlay", {})
    radio = set(overlay.get("refs", []))
    signals = set(overlay.get("nets", []))
    reason, _, target = str(check.get("reason", "")).partition(" ")
    body = []
    listing = []
    focus = [overlay["rect"]] if overlay.get("rect") else []
    for j, item in sorted(
        enumerate(data["items"]),
        key=lambda pair: pair[1]["kind"] not in ("POUR", "REGION", "FILL"),
    ):
        k = item["kind"]
        x, y, u, v = item["box"]
        marker = item["net"] or item.get("model", "")
        label = escape(f"{k} · {item['id']} · L{item['layer']} · {marker}")
        color = colors[k]
        if k == "COMPONENT" and item["id"] in data.get("interface_check", {}).get(
            "protected", []
        ):
            color = "#ff944d"
        if k == "COMPONENT" and item["id"] in data.get("interface_check", {}).get(
            "editable", []
        ):
            color = "#47e0a4"
        signal = (
            k == "BRIDGE"
            or (k == "COMPONENT" and item["id"] in radio)
            or (k == "LINE" and item["net"] in signals)
        )
        alert = (
            item["id"] in blocked_ids
            or (
                k == "BRIDGE"
                and reason == "review_copper_bridge"
                and item["id"] == target
            )
            or (
                k == "LINE" and reason == "signal_gap_or_loop" and item["net"] == target
            )
            or (
                reason in ("signal_pad_mismatch", "unexpected_pad_contact")
                and item["id"] == target.split(".")[0]
            )
            or (reason == "signal_trace_contact" and item["id"] in target.split())
            or (reason == "keepout_conflict" and item["id"] in target.split(","))
        )
        if alert:
            color = "#ff6b5e"
        if item["line"]:
            a, b, c, d, t = item["line"]
            shape = f'<path d="M{a} {b} L{c} {d}" stroke="{color}" stroke-width="{t}" stroke-linecap="round"/>'
        else:
            shape = f'<rect x="{x}" y="{y}" width="{u - x}" height="{v - y}" fill="{color}" fill-opacity=".19" stroke="{color}" stroke-width=".09"/>'
        body.append(
            f'<g id="p{j}" class="{"signal" if signal or alert else ""}" data-edges="{" ".join(item["edges"])}"><title>{label}</title>{shape}</g>'
        )
        if item["id"] in (modules | radio) and k in ("COMPONENT", "ANCHOR"):
            text_y = v + w * 0.047 if v + w * 0.05 < h else y - w * 0.014
            body.append(
                f'<text x="{(x + u) / 2}" y="{text_y}" font-size="{w * 0.030}" text-anchor="middle" fill="{color if signal else "#fff"}" stroke="#113044" paint-order="stroke" stroke-width="{w * 0.006}">{escape(item["id"])}</text>'
            )
        if signal or alert:
            focus.append(item["box"])
        if item["edges"] or signal or alert:
            listing.append(
                f'<button data-id="p{j}" data-layer="{int(item["layer"])}">{label}</button>'
            )
    if overlay.get("rect"):
        x, y, u, v = overlay["rect"]
        body.append(
            f'<rect x="{x}" y="{y}" width="{u - x}" height="{v - y}" fill="#59ceb1" fill-opacity=".14" stroke="#59ceb1" stroke-dasharray=".6 .2" stroke-width=".12"><title>Antenna keepout</title></rect>'
        )
    edges = data.get("edges") or edge_summary(data)
    opts = "".join(
        f'<option value="{e}">{label} · {edges[e]["count"]} 个图元</option>'
        for e, label in SIDES.items()
    )
    issues = "".join(
        f"<li>{escape(str(u['kind']))} · {escape(str(u['id']))} · L{escape(str(u['layer']))} · {escape(u['reason'])}</li>"
        for u in data.get("unresolved_items", [])
    )
    detail = (
        f"<details><summary>查看未解析图元</summary><ul>{issues}</ul></details>"
        if issues
        else ""
    )
    if focus:
        opts = '<option value="rf">射频区域</option>' + opts
        xs, ys, xe, ye = zip(*focus)
        pad = 0.08 * w
        left, top = max(0, min(xs) - pad), max(0, min(ys) - pad)
        right, bottom = min(w, max(xe) + pad), min(h, max(ye) + pad)
        view = f"{left} {top} {right - left} {bottom - top}"
    else:
        view = f"0 0 {w} {h}"
    labels = escape(
        ", ".join(f"{m['ref']} {m['model']}" for m in data["modules"])
        or "未识别到明确的模组标记"
    )
    bridge_note = (
        (
            "<p>桥接铜连接 "
            + "、".join(
                escape(" ↔ ".join(b["networks"]) or "待核对")
                for b in data.get("bridges", [])
            )
            + "。请在铺铜后核对短路臂与焊盘隔离。</p>"
        )
        if data.get("bridges")
        else ""
    )
    ports = data.get("ws63_ports", [])
    radio_status = "".join(
        f"<p>星闪 · {escape(row['ref'])}　{escape(row['source'] or '外接馈点待核对')}　{escape(row['net'] or '')}"
        + (
            f"　排除雷达接收脚 {escape(row['excluded_pin'])}"
            if row["excluded_pin"]
            else ""
        )
        + "</p>"
        for row in ports
    )
    return f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>板边与射频路径检查</title>
<style>body{{background:#f2f6fa;color:#163240;font:16px/1.5 system-ui;margin:3vw}}main{{display:grid;grid-template-columns:3fr 2fr;gap:24px}}svg{{width:100%;max-height:72vh;background:#102b38}}button{{display:block;width:100%;padding:8px;text-align:left;background:white;border:0;border-bottom:1px solid #ccd5dd;overflow-wrap:anywhere}}button:hover,button.active{{background:#ffd7cd}}g{{opacity:.28}}g.hit{{opacity:1}}summary{{cursor:pointer;color:#15577d}}code{{overflow-wrap:anywhere}}g.active>*{{stroke:#ff412e;stroke-width:.45;fill:#ff674c;fill-opacity:.6}}#list{{max-height:60vh;overflow:auto}}select{{padding:8px}}@media(max-width:720px){{main{{display:block}}}}</style>
<h1>板边与射频路径检查 · {w} × {h} mm</h1><p>{labels} · {"矩形板框" if data["frame"] == "rectangle" else "端点包围框"} · 板边检查深度 {depth} mm</p>{bridge_note}{panel(check)}<main><div><svg id="board" viewBox="0 0 {w} {h}">{"".join(body)}<rect id="strip" fill="#ff6d43" fill-opacity=".18" stroke="#ff9269" stroke-width=".18" pointer-events="none"/></svg><p>青色走线 · 黄色过孔和焊盘 · 蓝色器件包围框 · 粉色限制区</p><p>橙色器件为保留位，绿色器件为可调位。红色标出已定位的异常对象。</p></div><div><select id="edge" aria-label="检查区域">{opts}</select> <select id="layers" aria-label="铜层"><option value="all">全部铜层</option><option value="1">顶层</option><option value="2">底层</option></select> <b id="count"></b><p>单击列表可在板图中高亮对应图元。</p><div id="list">{"".join(listing)}</div></div></main>{summary(data.get("rf_paths", []))}
<style>table{{border-collapse:collapse}}th,td{{padding:.35em .85em;border-bottom:1px solid #c3d4de;text-align:left;overflow-wrap:anywhere}}</style>
{radio_status}{edge_panel(data)}
<p>按图元包围框初筛，同一图元可能进入多条板边的检查区。未解析图元共 {data["unresolved"]} 个。落图前需另查参考地、净空和射频结果。</p>{detail}
<script>
const $=id=>document.getElementById(id),w={w},h={h},d={depth}
const clear=()=>document.querySelectorAll('.active').forEach(x=>x.classList.remove('active'))
function update(){{
  const e=$('edge').value,rf=e==='rf'
  $('board').setAttribute('viewBox',rf?'{view}':'0 0 {w} {h}')
  $('strip').style.display=rf?'none':''
  if(!rf){{
    const dx=Math.min(w,d),dy=Math.min(h,d)
    const box={{top:[0,0,w,dy],bottom:[0,h-dy,w,dy],left:[0,0,dx,h],right:[w-dx,0,dx,h]}}[e]
    ;['x','y','width','height'].forEach((k,i)=>$('strip').setAttribute(k,box[i]))
  }}
  clear()
  let count=0
  document.querySelectorAll('#list button').forEach(b=>{{
    const p=$(b.dataset.id),layer=b.dataset.layer
    const region=rf?p.classList.contains('signal'):p.dataset.edges.split(' ').includes(e)
    const ok=region&&(['all',layer].includes($('layers').value)||!['1','2'].includes(layer))
    p.classList.toggle('hit',ok)
    b.style.display=ok?'block':'none'
    if(ok)count++
    b.onclick=()=>{{clear();b.classList.add('active');p.classList.add('active')}}
  }})
  $('count').textContent=count+(rf?' 个射频相关图元':' 个板边图元')
}}
$('layers').onchange=$('edge').onchange=update
update()
</script>"""


def project_digest(source):
    if source.suffix.lower() != ".eprj3":
        return hashlib.sha256(source.read_bytes()).hexdigest()
    h = hashlib.sha256()
    for f in [source, *sorted((source.parent / "pcb").glob("*.epcb2"))]:
        h.update(f.relative_to(source.parent).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def geometry_check(source):
    """A conservative copper strip, separate from the visual edge filter."""
    if source.suffix.lower() != ".eprj3":
        return dict(available=False, reason="read_only_archive")
    from pcb_source import Board

    try:
        return dict(available=True, **Board(source).inspect())
    except (ValueError, KeyError, OSError, IndexError, TypeError) as exc:
        return dict(available=False, reason="unsupported_board", detail=str(exc))


def board_data(source, depth=8, feed=None, profile=None):
    if type(depth) not in (int, float) or not 0 < depth < 1000:
        raise ValueError("Invalid depth")
    snapshot = project_digest(source)
    docs = load(source)
    if project_digest(source) != snapshot:
        raise ValueError("Project changed during inspection")
    lib = library(docs)
    pcbs = [(d.get("local_library", lib), r) for d, r in docs if d["docType"] == "PCB"]
    if not pcbs:
        raise ValueError("No PCB document")
    if profile and "rule" in profile and len(pcbs) != 1:
        raise ValueError("Select one PCB for the RF profile")
    geometry = geometry_check(source)
    boards = []
    for idx, (catalog, r) in enumerate(pcbs, 1):
        outlines = sum(k == "POLY" and p.get("layerId") == 11 for k, _, p in r)
        if len(pcbs) > 1 and not profile and not feed and outlines != 1:
            # Report the failed sibling explicitly instead of losing all valid boards.
            data = dict(
                inspection_error="Expected one board contour",
                size_mm=None,
                edges=None,
                unresolved=None,
                unresolved_items=[],
                depth_mm=depth,
                frame=None,
                method="unavailable",
                modules=[],
                items=[],
                bridges=[],
                counts={},
                rf_paths=[],
                feed_candidates=[],
            )
        else:
            data = analyze(r, catalog, depth, feed, profile)
        data["pcb_index"] = idx
        data["geometry_check"] = geometry
        if project_digest(source) != snapshot:
            raise ValueError("Project changed during inspection")
        data["project_sha256"] = snapshot
        data["title"] = next((v.get("title") for k, i, v in r if k == "META"), str(idx))
        boards.append(data)
    return boards


def audit(source, out, depth=8, feed=None, profile=None):
    if source.suffix.lower() == ".eprj3" and out.resolve().is_relative_to(
        source.resolve().parent
    ):
        raise ValueError("Use an external output")
    boards = board_data(source, depth, feed, profile)
    out.mkdir(parents=True)
    for idx, data in enumerate(boards, 1):
        save(out / f"board{idx}.json", data)
        (out / f"board{idx}.html").write_text(render(data), encoding="utf8")
        print(
            idx,
            data["title"],
            data["size_mm"],
            data["counts"].get("COMPONENT"),
            [(m["ref"], m["model"]) for m in data["modules"]],
            len(data["feed_candidates"]),
        )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--depth", type=float, default=8)
    ap.add_argument("--feed", help="Schematic-verified component.pin, e.g. U1.2")
    ap.add_argument("--profile", type=Path, help="Reviewed schematic and package JSON")
    args = ap.parse_args()
    from outcome import outcome

    with outcome(args.output):
        try:
            from antenna import read

            profile = read(args.profile) if args.profile else None
            if args.profile and not profile:
                raise ValueError("Empty interface profile")
            if profile and args.feed:
                raise ValueError("Use the profile source, not a second pin override")
            audit(
                args.source,
                args.output,
                args.depth,
                profile["source"] if profile else args.feed,
                profile,
            )
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            OSError,
            zipfile.BadZipFile,
        ) as e:
            ap.error(str(e))
