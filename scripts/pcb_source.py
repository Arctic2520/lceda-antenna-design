"""Read a local JLCEDA Pro folder. Native units are mil, +Y points up."""

import json
import math
import re
from outcome import notice
from pathlib import Path
from antenna import read
from draw import overlap
from planar import geometry

EDGES = ("top", "right", "bottom", "left")
META = set(
    "DOCHEAD META ACTIVE_LAYER CANVAS D3_ATTRIBUTE LAYER LAYER_PHYS NET PANELIZE PREFERENCE PRIMITIVE RULE RULE_TEMPLATE SILK_OPTS".split()
)


def supported_version(version):
    return isinstance(version, str) and bool(re.fullmatch(r"4[.]1[.][0-9]+", version))


def mm(n):
    if type(n) not in (float, int) or not math.isfinite(n):
        raise ValueError("无效的坐标。")
    return round(n * 0.0254, 4)


def mil(n):
    return round(n / 0.0254, 4)


def rectangle(path):
    if len(path) != 7 or path[0] != "R" or any(path[5:]) or min(path[3:5]) <= 0:
        raise ValueError("目前只支持轴对齐、无圆角的矩形。")
    return [mm(path[1]), mm(-path[2]), mm(path[3]), mm(path[4])]


def turn(x, y, w, h, i):
    return [(x, y), (y, w - x), (w - x, h - y), (h - y, x)][i]


def rotate_box(box, w, h, i):
    x, y, a, b = box
    X, Y = turn(x, y, w, h, i)
    U, V = turn(x + a, y + b, w, h, i)
    return [round(q, 4) for q in (min(X, U), min(Y, V), abs(U - X), abs(V - Y))]


def equal(a, b):
    return len(a) == len(b) and all(
        x == y if isinstance(x, str) or isinstance(y, str) else abs(x - y) < 0.0003
        for x, y in zip(a, b)
    )


def records(pcb):
    result = {}
    for line in pcb.read_text(encoding="utf-8-sig").splitlines():
        head, body = line.removesuffix("|").split("||", 1)
        meta, data = json.loads(head), json.loads(body)
        key = meta.get("id", "@" + meta["type"])
        if not key or key in result or not isinstance(data, dict):
            raise ValueError("PCB 有重复标识或增量记录，请先在 EDA 中另存为完整工程。")
        result[key] = (meta, data, line.removesuffix("|"))
    return result


class Board:
    def __init__(self, project):
        self.project = Path(project).resolve(strict=True)
        desc = read(self.project)
        if (
            self.project.suffix.lower() != ".eprj3"
            or desc.get("format") != "folder"
            or len(desc["profile"]["pcbs"]) != 1
        ):
            raise ValueError("需要本地目录式单 PCB 的 .eprj3 工程。")
        self.pid = next(iter(desc["profile"]["pcbs"]))
        files = list((self.project.parent / "pcb").glob("*.epcb2"))
        if len(files) != 1 or len(list(self.project.parent.glob("*.eprj3"))) != 1:
            raise ValueError("无法唯一确定 PCB 文档。")
        self.pcb = files[0]
        self.raw = records(self.pcb)
        self.copper = {}
        self.blockers = []
        self.outlines = []
        self.ground = []
        headers = []
        self.warnings = []
        fields = {
            "DOCHEAD": {"uuid", "editVersion"},
            "LAYER": {"layerId", "layerType"},
            "POLY": {"layerId", "path"},
            "FILL": {"netName", "layerId", "path", "fillStyle"},
            "LINE": {"netName", "layerId", "startX", "startY", "endX", "endY", "width"},
            "PAD": {"netName", "layerId", "defaultPad", "centerX", "centerY"},
            "VIA": {"netName", "viaDiameter", "centerX", "centerY"},
        }
        for key, (meta, r, _) in self.raw.items():
            k = meta["type"]
            if fields.get(k, set()) - r.keys():
                raise ValueError(f"Missing required {k} fields")
            if k == "LAYER" and (
                type(r.get("layerId")) is not int
                or not isinstance(r.get("layerType"), str)
                or ("use" in r and type(r["use"]) is not bool)
            ):
                raise ValueError("Invalid LAYER definition")
            if k in {"PAD", "FILL", "LINE", "VIA"} and not isinstance(
                r["netName"], str
            ):
                raise ValueError("Missing net name")
            if k == "PAD" and (
                not isinstance(r["defaultPad"], dict)
                or not {"width", "height", "padType"} <= r["defaultPad"].keys()
            ):
                raise ValueError("Missing PAD geometry")
            if k == "LINE" and mm(r["width"]) <= 0:
                raise ValueError("Invalid LINE width")
            if k == "DOCHEAD":
                self.format_version = r.get("editVersion")
                if not supported_version(self.format_version):
                    raise ValueError(
                        "Unverified EDA format. Export using the supported version."
                    )
                if self.format_version != "4.1.128":
                    self.warnings.append("unverified_minor_version")
                    notice("unverified_minor_version")
                headers.append(r.get("uuid"))
            if (
                k == "LAYER"
                and r.get("use")
                and (
                    r["layerType"] in ("SIGNAL", "PLANE")
                    or (r["layerId"] == 1 and r.get("locked"))
                )
            ):
                self.blockers.append("内层启用或顶层锁定")
            if k == "PANELIZE" and r.get("on"):
                self.blockers.append("拼板")
            if k in META:
                continue
            if k == "POLY" and r["layerId"] == 11:
                self.outlines.append(rectangle(r["path"]))
                continue
            if k not in ("FILL", "PAD", "LINE", "VIA"):
                self.blockers.append(k)
                continue
            net = r["netName"]
            layer = r.get("layerId", 0)
            if k != "VIA" and layer not in (1, 2):
                self.blockers.append(f"{k} 层 {layer}")
                continue
            if k == "FILL":
                if (
                    len(r["path"]) != 1
                    or r.get("fillStyle") != "SOLID"
                    or r.get("isBridgingCopper")
                ):
                    self.blockers.append("复合填充")
                    continue
                box = rectangle(r["path"][0])
                if layer == 1 and net == "GND":
                    self.ground.append(key)
            elif k == "LINE":
                x, y, u, v, t = [
                    mm(r[s]) for s in ("startX", "startY", "endX", "endY", "width")
                ]
                if x != u and y != v:
                    self.blockers.append("斜走线")
                box = [
                    min(x, u) - t / 2,
                    -max(y, v) - t / 2,
                    abs(x - u) + t,
                    abs(y - v) + t,
                ]
            else:
                if k == "VIA":
                    t = mm(r["viaDiameter"])
                    self.blockers.append("过孔")
                else:
                    pad = r["defaultPad"]
                    t = mm(pad["width"])
                    if (
                        pad["padType"] != "ELLIPSE"
                        or pad["width"] != pad["height"]
                        or r.get("hole")
                        or r.get("specialPad")
                        or r.get("padOffsetX")
                        or r.get("padOffsetY")
                    ):
                        self.blockers.append("非单层圆焊盘")
                box = [mm(r["centerX"]) - t / 2, -mm(r["centerY"]) - t / 2, t, t]
            self.copper[key] = [layer, net, *box]
        if headers != [self.pid] or len(self.outlines) != 1:
            raise ValueError("PCB 标识不符，或板框数量不为一。")
        self.x, self.y, self.w, self.h = self.outlines[0]
        for item in self.copper.values():
            item[2] = round(item[2] - self.x, 4)
            item[3] = round(item[3] - self.y, 4)
            x, y, w, h = item[2:]
            if (
                min(x, y) < 0
                or min(w, h) <= 0
                or x + w > self.w + 0.0001
                or y + h > self.h + 0.0001
            ):
                self.blockers.append("板外或退化铜形")
        self.blockers = sorted(set(self.blockers))

    def local(self, i):
        return {
            k: v[:2] + rotate_box(v[2:], self.w, self.h, i)
            for k, v in self.copper.items()
        }

    def dimensions(self, i):
        return [self.h, self.w] if i % 2 else [self.w, self.h]

    def inspect(self):
        edges = {}
        for i, name in enumerate(EDGES):
            items = self.local(i)
            nearest = min(items, key=lambda k: items[k][3], default=None)
            edges[name] = {
                "strip_mm": items[nearest][3] if nearest else self.dimensions(i)[1],
                "nearest_id": nearest,
            }
        return dict(
            format_version=self.format_version,
            warnings=self.warnings,
            size_mm=[self.w, self.h],
            origin_mm=[self.x, self.y],
            edges=edges,
            blockers=self.blockers,
            complete=not self.blockers,
        )

    def prepare(self, config, replace=False, edge=None, *, simulation_only=False):
        if self.blockers:
            raise ValueError("无法完整建模，停止写入。" + ", ".join(self.blockers))
        supported = {"mifa", "ifa"}
        if simulation_only and not replace:
            supported.update(("meander", "inverted_l", "monopole"))
        if config["type"] not in supported or "existing_copper" in config:
            raise ValueError("副本模式支持倒 F 和蛇形倒 F，由工程读取已有铜层。")
        if replace and set(config["optimization"]["axes"]) & {"feed_mm", "trace_mm"}:
            raise ValueError("替换时需保持原有端子位置和线宽。")
        options = []
        for i, name in enumerate(EDGES):
            if edge and edge != name:
                continue
            items = self.local(i)
            w, h = self.dimensions(i)
            for key in self.ground:
                x, y, a, b = items[key][2:]
                if x > 0 and y > x and equal([w - x - a, h - y - b], [x, x]):
                    options.append((i, key, x, y))
        if len(options) != 1:
            raise ValueError(
                "无法唯一识别顶层矩形 GND 参考地及预留边，请核对板框和地边距。"
            )
        i, ground, margin, depth = options[0]
        items = self.local(i)
        derived = dict(
            board_mm=self.dimensions(i), margin_mm=margin, clearance_mm=depth
        )
        for key, value in derived.items():
            if key in config and config[key] != value:
                raise ValueError(f"已指定的 {key} 与工程不一致，请确认后重试。")
        p = config | derived
        g = geometry(p)
        removed = []
        reused = []

        def find(kind, expected):
            found = [
                k
                for k, val in items.items()
                if self.raw[k][0]["type"] == kind and equal(val, expected)
            ]
            if len(found) != 1 or found[0] in removed + reused:
                raise ValueError("旧天线与起始配置不完全一致，保留全部原铜形。")
            k = found[0]
            r = self.raw[k][1]
            if r.get("locked") or r.get("partitionId") or r.get("groupId"):
                raise ValueError("天线含锁定或分组图元。")
            return k

        if replace:
            for fill in overlap(g["fills"])[1:]:
                removed.append(find("FILL", fill))
            for layer, net, x, y, d in g["pads"]:
                reused.append(find("PAD", [layer, net, x - d / 2, y - d / 2, d, d]))
        extras = []
        for k, v in items.items():
            if k in [ground, *removed, *reused]:
                continue
            if v[3] < depth + 0.5:
                raise ValueError(f"预留区或 0.5 mm 缓冲带被 {k} 占用，请核对两层铜形。")
            _, _, gx, gy, gw, gh = items[ground]
            layer, net, x, y, w, h = v
            if (
                layer == 1
                and net == "GND"
                and gx <= x
                and gy <= y
                and x + w <= gx + gw
                and y + h <= gy + gh
            ):
                continue
            extras.append(v)
        # A trace includes its end pads in the rectangular approximation.
        unique = []
        for v in sorted(extras, key=lambda a: -(a[4] * a[5])):
            layer, net, x, y, w, h = v
            if not any(
                a == layer
                and b == net
                and X <= x
                and Y <= y
                and X + W >= x + w
                and Y + H >= y + h
                for a, b, X, Y, W, H in unique
            ):
                unique.append(v)
        if unique:
            p["existing_copper"] = unique
        return p, dict(
            edge=EDGES[i],
            ground=ground,
            available_mm=depth,
            margin_mm=margin,
            remove=removed,
            reuse_pads=reused,
            existing_boxes=len(unique),
        )
