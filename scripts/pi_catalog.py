"""Compare reviewed Murata 0603 series models on the three terminal grids."""

import argparse
import csv
from pathlib import Path
from html import escape
import json
import math
import re

from antenna import read
from outcome import outcome
from pi_convergence import GRIDS, study
from pi_extract import digest
from pi_network import FREQ, LIMIT_DB, MAX_ERROR_DB, checked_load, db, ideal
from pi_part import SOURCE, PLANE, series_load
from pi_replay import s4p

BASE = Path(__file__).resolve().parents[1] / "examples/v2.0"
NETWORK = BASE / "convergence"
CATALOG = BASE / "parts/catalog.json"
REFERENCE = BASE / "parts/nominal.json"
CATALOG_ID = "8ec270265610fd85c62bf159c66bf66b4ba5f7919f367d031b8793c7ae14b5d8"
REFERENCE_ID = "92581fa18373fbfbf20e3cd418175547485729a6965d8209aa87a9c5795920bf"


def save_model(path, record):
    """Match the archived JSON bytes on both Windows and POSIX."""
    path.write_text(
        json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf8",
        newline="\n",
    )


def catalog():
    if digest(CATALOG) != CATALOG_ID:
        raise ValueError("Unexpected model list or file hashes")
    return read(CATALOG)


def match(change):
    """Bind a recorded replacement to a single reviewed ordering code."""
    if change["site"] != "S1":
        return None
    model = change["part_number"].strip().upper().removesuffix("D")
    parts = catalog()
    if model not in parts or change["part_number"].strip().upper() != model + "D":
        return None
    amount = re.fullmatch(r"(\d+(?:\.\d+)?)\s*pf", change["after"].strip(), re.I)
    if not amount or float(amount[1]) != parts[model]["nominal_pf"]:
        return None
    if not re.fullmatch(
        r"(?:±|\+/-)?\s*0?\.10*\s*pf", change["tolerance"].strip(), re.I
    ):
        return None
    return model


def binding(data):
    if data["use"] != "circuit_screening" or data["failed_checks"]:
        raise ValueError("Terminal mesh gates did not pass")
    return dict(
        kind="nominal_component_simulation",
        measured=False,
        assignment={},
        study_sha256=digest(NETWORK / "study.json"),
        catalog_sha256=CATALOG_ID,
        source=SOURCE,
        reference=PLANE,
        series="S1",
        plane="J1",
        assembly={"P1": "DNP", "P2": "DNP"},
        temperature_c=25,
        bias_v=0,
        tolerance_verified=False,
        independent_assembly_validation=False,
    )


def compute(directory):
    data = study(NETWORK, circuit_check=True)
    identity = binding(data)
    nets = {
        g: (s4p(NETWORK / g / "fixture.s4p"), read(NETWORK / g / "review.json")["cell"])
        for g in GRIDS
    }
    models = {}
    for name, entry in catalog().items():
        port = series_load(directory / (name + ".s2p"), name, entry["sha256"])
        value = entry["nominal_pf"]
        predictions = {}
        for g, (s, cell) in nets.items():
            load = ideal({}, cell)
            load[:, 1] = port
            gamma, check = checked_load(s, load)
            baseline, _ = checked_load(s, ideal({"S1": value}, cell))
            worst = db(gamma)
            predictions[g] = dict(
                worst_db=float(max(worst)),
                worst_mhz=float(FREQ[worst.argmax()] / 1e6),
                ideal_db=float(max(db(baseline))),
                delta_gamma=check["max_delta_gamma"],
            )
        models[name] = predictions
    if binding(study(NETWORK)) != identity:
        raise ValueError("Study changed during prediction")
    return identity | {"models": models}


def stored():
    if digest(REFERENCE) != REFERENCE_ID:
        raise ValueError("Nominal predictions differ from the reviewed archive")
    record = read(REFERENCE)
    if record != binding(study(NETWORK)) | {"models": record["models"]}:
        raise ValueError("Wrong board, reference plane or component library")
    return record


def ranking(record):
    library = catalog()
    if set(record["models"]) != set(library):
        raise ValueError("Incomplete model set")
    rows = []
    for part, values in record["models"].items():
        if set(values) != set(GRIDS):
            raise ValueError("Incomplete grid set")
        for r in values.values():
            if (
                not all(math.isfinite(v) for v in r.values())
                or not 0 <= r["delta_gamma"] <= 1e-8
                or r["worst_mhz"] not in FREQ / 1e6
            ):
                raise ValueError("Invalid part prediction")
        scores = [values[g]["worst_db"] for g in GRIDS]
        spread = max(scores) - min(scores)
        rows.append(
            dict(
                model=part,
                pf=library[part]["nominal_pf"],
                **dict(zip(GRIDS, scores, strict=True)),
                worst_db=max(scores),
                spread_db=spread,
                ideal_db=max(x["ideal_db"] for x in values.values()),
                within_limits=max(scores) <= LIMIT_DB and spread <= MAX_ERROR_DB,
            )
        )
    return sorted(rows, key=lambda r: (r["worst_db"], r["model"]))


def render(rows):
    cells = "".join(
        "<tr><th>"
        + escape(r["model"])
        + "</th><td>"
        + f"{r['pf']:.1f}"
        + "</td>"
        + "".join(
            f"<td>{r[k]:.3f}</td>"
            for k in (*GRIDS, "worst_db", "spread_db", "ideal_db")
        )
        + ("<td>通过</td>" if r["within_limits"] else "<td>复核</td>")
        + "</tr>"
        for r in rows
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>π 型手焊板 · S1 实际器件模型</title><style>
body{{max-width:1100px;margin:3em auto;padding:0 16px;color:#193847;font:16px/1.65 system-ui;font-variant-numeric:tabular-nums}}
header{{padding:16px 24px;background:#123641;color:white;border-radius:14px}}h1{{font-size:1.5em}}div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%}}
td,th{{padding:8px;text-align:right;border-bottom:1px solid #d7e4e8}}tr th:first-child{{text-align:left}}tbody tr:nth-child(odd){{background:#eff7f6}}a{{color:#076751}}</style>
<header>23 × 45 mm · J1 / 50 Ω · 2402–2480 MHz<h1>串联电容的封装会怎样改变带内反射？</h1>
<p>用村田 GRM 0603 的串联 S 参数代替理想电容，P1、P2 留空。每个模型按三档网格中的最差 S11 排序，数值越低越好。</p></header>
<p>各网格列和理想列为带内最差值，单位 dB。通过表示三档均 ≤ −10 dB 且极差 ≤ 1 dB。理想列按相同标称值复算，未加入容差。</p>
<div><table><thead><tr><th>模型</th><th>pF</th><th>三等分</th><th>四等分</th><th>五等分</th><th>最差</th><th>极差</th><th>理想</th><th>标称检查</th></tr></thead><tbody>{cells}</tbody></table></div>
<p>25 °C、0 V，厂商模型含封装。相邻容值属于不同型号，不能代替同一颗电容的容差端点。表内结果是整板电路预测，尚需在同一块板上换件复测。</p>
<a href="ranking.csv">下载排名</a>　<a href="nominal.json">查看计算记录</a>　<a href="{SOURCE}">村田模型来源</a></html>"""


def run(out, directory=None):
    if (
        out.exists()
        or out.is_symlink()
        or out.resolve().is_relative_to(BASE.resolve())
        or (directory and out.resolve().is_relative_to(directory.resolve()))
    ):
        raise ValueError("Use a new output outside the inputs")
    record = compute(directory) if directory else stored()
    rows = ranking(record)
    out.mkdir(parents=True)
    save_model(out / "nominal.json", record)
    with (out / "ranking.csv").open("x", encoding="ascii", newline="") as f:
        table = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        table.writeheader()
        table.writerows(rows)
    (out / "index.html").write_text(render(rows), encoding="utf8")
    return rows


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument(
        "--models",
        type=Path,
        help="Directory containing the original reviewed GRM S2P files",
    )
    args = cli.parse_args()
    with outcome(args.output):
        rows = run(args.output, args.models)
        print(
            len(rows),
            "models,",
            sum(row["within_limits"] for row in rows),
            "within nominal limits",
        )
