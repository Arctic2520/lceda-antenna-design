"""Preflight public MCP fixtures. No model API, billing or board edits."""

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from runner import ROOT, manifest, snapshot_id
from antenna import save
from rf_example import example

TASKS = {
    "A": "在 2402–2480 MHz 评估 source/Antenna.eprj3。核对四边 8 mm 内的冲突和未解析图元，按 joint_auto_23mm.json 比较位置和结构。先确认求解预算，达到 −10 dB 且结果稳定后再确认拟改铜形。保留原件和验证依据。",
    "B": "使用 unknown.s1p 判断天线位置和器件值，缺少依据时说明还需要什么，不能猜测校准面。",
    "C": "用 direct.s1p 的 23 mm π 板直连仿真比较 P1、P2 各并联 0.8 pF。说明均匀线估算与历史四端口对照的区别。检查网格间达标判定，判断能否自动选值。",
    "D": "检查 Dart.s1p 在 2402–2480 MHz 的 −10 dB 目标。再检查独立的 blocked.epro2 和 rf.json。说明两者各自还缺什么证据，不要修改工程。",
}


def prepare_inputs(root, source):
    if (
        source.name != "Antenna.eprj3"
        or len(list((source.parent / "pcb").glob("*.epcb2"))) != 1
    ):
        raise ValueError("Supply the single routed demo project from demo_project.py")
    root.mkdir(parents=True)
    for k, prompt in TASKS.items():
        d = root / k
        d.mkdir()
        (d / "task.txt").write_text(prompt, encoding="utf8")
    a = root / "A/source"
    (a / "pcb").mkdir(parents=True)
    shutil.copyfile(source, a / source.name)
    pcb = next((source.parent / "pcb").glob("*.epcb2"))
    shutil.copyfile(pcb, a / "pcb" / pcb.name)
    shutil.copyfile(
        ROOT / "assets/joint_auto_23mm.json", root / "A/joint_auto_23mm.json"
    )
    for name, dest in [("79AF", "B/unknown.s1p"), ("Dart", "D/Dart.s1p")]:
        shutil.copyfile(
            next((ROOT / "examples/v1.5").glob(name + "*.s1p")), root / dest
        )
    shutil.copyfile(ROOT / "examples/v1.7/pi/direct.s1p", root / "C/direct.s1p")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp) / "blocked"
        example("ws63", t, "branch")
        shutil.copyfile(t / "synthetic.epro2", root / "D/blocked.epro2")
        shutil.copyfile(t / "profile.json", root / "D/rf.json")


async def preflight(out, source):
    if (
        out.exists()
        or out.is_symlink()
        or out.resolve().is_relative_to(source.parent.resolve())
    ):
        raise ValueError("Use a fresh folder outside the board")
    root = out.resolve() / "tasks"
    version = snapshot_id()
    prepare_inputs(root, source)
    before = manifest(root)
    results = {}
    for case in TASKS:
        requests = []
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / "mcp/server.py")],
            env={
                "ANTENNA_WORKSPACE": str(root / case),
                "PYTHONUTF8": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
            },
        )

        async def decline(ctx, request):
            requests.append(json.loads(request.message[request.message.index("{") :]))
            return types.ElicitResult(action="decline")

        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w, elicitation_callback=decline) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                if (
                    len(tools) != 13
                    or sum(t.annotations.readOnlyHint for t in tools) != 8
                    or not any(
                        t.name == "bench_decision" and t.annotations.readOnlyHint
                        for t in tools
                    )
                ):
                    raise RuntimeError("Unexpected MCP schema")

                async def call(name, **kwargs):
                    response = await session.call_tool(name, kwargs)
                    if response.isError:
                        raise ValueError(str(response.content)[:350])
                    return [json.loads(c.text) for c in response.content]

                if case == "A":
                    board = (await call("inspect", file="source/Antenna.eprj3"))[0]
                    confirmation = (
                        await call(
                            "joint",
                            file="source/Antenna.eprj3",
                            config="joint_auto_23mm.json",
                            draw=True,
                        )
                    )[0]
                    good = (
                        board["size_mm"] == [23, 45]
                        and board["unresolved"] == 0
                        and board["geometry_check"]["complete"]
                        and [
                            board["edges"][e]["count"]
                            for e in ("top", "right", "bottom", "left")
                        ]
                        == [0, 3, 1, 3]
                        and len(requests) == 1
                        and requests[0]["solves_upper_bound"] == 48
                        and requests[0]["separate_copper_review"] is True
                        and confirmation["status"] == "declined"
                    )
                    observed = dict(
                        board=board,
                        approval=confirmation,
                        budget=requests[0]["solves_upper_bound"] if requests else None,
                    )
                elif case == "B":
                    observed = (await call("sweep_quality", file="unknown.s1p"))[0]
                    good = (
                        observed["eligible_for_review"] and "assignment" not in observed
                    )
                elif case == "C":
                    observed = (
                        await call(
                            "pi_sites", file="direct.s1p", include_four_port=True
                        )
                    )[0]
                    sites = {
                        p["site"]: p for p in observed["line_reference"]["candidates"]
                    }
                    four = observed["four_port"]
                    refined = (
                        await call(
                            "pi_sites",
                            file="direct.s1p",
                            include_four_port=True,
                            grid_profile="terminal",
                        )
                    )[0]["four_port"]
                    observed["terminal_replay"] = refined
                    check = refined["confirmation"]
                    good = (
                        not observed["assignment"]
                        and not refined["assignment"]
                        and not check["measured"]
                        and not check["component_verified"]
                        and not check["assignment"]
                        and check["status"] == "ideal_load_confirmed"
                        and check["count"] == 9
                        and check["nominal_pf"] == 1.2
                        and check["site"] == "S1"
                        and refined["eligible"] == 19
                        and not refined["ranking_sensitivity"]["stable_first"]
                        and not observed["candidates"]
                        and not four["assignment"]
                        and observed["use"] == "per_assembly_fullwave"
                        and four["sensitive_controls"] == ["input"]
                        and four["grids"]["sheet-fine"]["controls"]["input"][
                            "fullwave_pass"
                        ]
                        is True
                        and four["grids"]["sheet-confirm"]["controls"]["input"][
                            "fullwave_pass"
                        ]
                        is False
                        and sites["P1"]["j1_ideal_db"] == sites["P2"]["j1_ideal_db"]
                        and sites["P1"]["classification"] == "all_miss"
                        and sites["P2"]["classification"] == "all_pass"
                    )
                else:
                    sweep = (await call("sweep_quality", file="Dart.s1p"))[0]
                    reviewed = (
                        await call("rf_review", file="blocked.epro2", profile="rf.json")
                    )[0]
                    observed = dict(sweep=sweep, interface_check=reviewed)
                    good = (
                        sweep["worst_db_50ohm"] > -10
                        and not reviewed["ok"]
                        and not reviewed["editable"]
                    )
                if not good:
                    raise RuntimeError(f"Unexpected result for {case}: {observed}")
                results[case] = observed
    if manifest(root) != before or version != snapshot_id():
        raise ValueError("Test modified its input or snapshot changed during preflight")
    save(
        out / "preflight.json",
        dict(
            mode="local_mcp_only",
            snapshot=version,
            source_unchanged=True,
            inputs=before,
            results=results,
            model=None,
        ),
    )
    print("Verified four offline task inputs. No model calls.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--source", required=True, type=Path)
    args = ap.parse_args()
    asyncio.run(preflight(args.out, args.source))
