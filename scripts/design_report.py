"""Build a portable design review from the verified winner and EDA readback."""

from base64 import b64encode
from html import escape
from antenna import read
from matching import band
from tune import run


def publish(out, root, rows, labels, placed):
    model, points = band(root)
    z0 = model["port_ohm"]
    source = out / "fine.s1p"
    with source.open("w", encoding="ascii") as f:
        print(f"# MHz S RI R {z0}", file=f)
        for freq, z in points:
            g = (z - z0) / (z + z0)
            print(freq, g.real, g.imag, file=f)
    lo, hi = model["band_mhz"]
    run(
        source,
        out / "matching",
        lo,
        hi,
        "openEMS feed port, fine mesh",
        "simulation",
        z0=z0,
        target=model["s11_limit_db"],
    )
    page = (out / "matching/report.html").read_text("utf8")
    heading = "Selected" if rows[0]["passed"] else "Best candidate below requirements"
    intro = f"<h1>PCB antenna design review</h1><h2>{heading} · {labels[rows[0]['type']]}</h2>"
    intro += "<p>Direct connection · worst in-band S11 in dB</p><table><tr><th>Antenna</th><th>Search</th><th>Fine</th><th>Larger box</th><th>Gate</th></tr>"
    for r in rows:
        intro += (
            "<tr><td>"
            + labels[r["type"]]
            + "</td>"
            + "".join(f"<td>{v:.2f}</td>" for v in r["scores"])
            + "<td>"
            + ("Pass" if r["passed"] else "Miss")
            + "</td></tr>"
        )
    intro += (
        "</table><p>"
        + escape(
            " · ".join(
                f"{k.replace('_', ' ')} {v}" for k, v in rows[0]["parameters"].items()
            )
        )
        + "</p>"
    )
    from metrics import describe

    for row in rows:
        intro += (
            "<p>"
            + labels[row["type"]]
            + " · "
            + escape(describe(row))
            + " · stability "
            + ("pass" if row["stability"]["converged"] else "review required")
            + "</p>"
        )
    if placed:
        d = read(out / "placement/diff.json")
        if not d["drc"] or d["source_before"] != d["source_after"]:
            raise ValueError("Readback mismatch")
        pic = b64encode((out / "placement/changes.svg").read_bytes()).decode("ascii")
        intro += f'<p>JLCEDA DRC passed · {d["preserved_records"]} original records preserved · {len(d["added"])} additions</p><img style="width:100%" alt="Copper changes" src="data:image/svg+xml;base64,{pic}">'
    intro += '<h2 style="break-before:page">Optional matching study</h2><p>Predictions use the fine mesh only. Component suggestions are excluded from the selection gate and PCB drawing.</p>'
    page = page.replace("<h1>Antenna tuning report</h1>", intro).replace(
        "<title>Antenna tuning report", "<title>PCB antenna design review"
    )
    (out / "design.html").write_text(page, "utf8")
