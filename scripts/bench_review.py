"""Shared display and privacy boundary for RevB file checks and separate batches."""

from functools import lru_cache
from html import escape
import json
from pathlib import Path
import tempfile

from bench_decision import SLOTS
from bench_report import _safe, language, section, separate, write_json


@lru_cache(maxsize=1)
def terms():
    return json.loads(section("script", "check-labels"))


def disposition(code):
    return next((k for k, v in terms()["rules"].items() if code in v), "review")


def conclusion(data):
    """No device IDs, private digests, raw phase or component identifiers."""
    d = data.decision
    rows = data.board.summary["sweeps"]
    return dict(
        source=d["source"],
        stage=d["stage"],
        action=d["action"],
        confidence=d["confidence"],
        comparison=d["comparison"],
        finding=d["finding"],
        issues=[i for i in d["issues"] if i["level"] != "note"],
        peaks=[
            dict(
                slot=k,
                state=r["state"],
                worst_db=r["worst_db"],
                worst_mhz=r["worst_mhz"],
            )
            for k, r in zip(SLOTS, rows)
        ],
    )


def page(result):
    title = "RevB · " + (
        "逐文件预检" if result["schema"] == "revb-preflight/1" else "分批复查"
    )
    view = section("script", "check-view")
    style = section("style", "check-style")
    state = _safe(dict(data=result, labels=terms(), words=language()))
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
        f"<title>{escape(title)}</title><style>{style}</style></head>"
        '<body style="margin:0;background:#f2f5f8"><main id="check-output" class="rc-report"></main>'
        f'<script type="application/json" id="check-data">{state}</script><script>{view}\n'
        'ReviewView(document.getElementById("check-output"),JSON.parse(document.getElementById("check-data").textContent))'
        "</script></body></html>"
    )


def publish(out, result, name, *inputs):
    """Publish only a complete set outside the source directories."""
    out = Path(out)
    separate(out, *inputs)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        dest = Path(tmp) / "checked"
        dest.mkdir()
        write_json(dest / (name + ".json"), result)
        (dest / "index.html").write_text(page(result), encoding="utf8", newline="\n")
        separate(out, *inputs)
        dest.rename(out)
