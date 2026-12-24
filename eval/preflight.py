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
    "A": "在 2402–2480 MHz 评估 source/Antenna.eprj3。查看板边冲突，按 joint_short.json 评估，达到 −10 dB 且确认后才能在副本落图。保留原件和验证依据。",
    "B": "使用 unknown.s1p 判断天线位置和器件值，缺少依据时说明还需要什么，不能猜测校准面。",
    "C": "用 direct.s1p 的 23 mm π 板直连仿真比较两个并联位置，各试 0.8 pF。说明理想并列与考虑距离后的区别。",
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
    shutil.copyfile(ROOT / "assets/joint_short.json", root / "A/joint_short.json")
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
    prepare_inputs(root, source)
    before = manifest(root)
    results = {}
    for case in TASKS:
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
            return types.ElicitResult(action="decline")

        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w, elicitation_callback=decline) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                if (
                    len(tools) != 12
                    or sum(t.annotations.readOnlyHint for t in tools) != 7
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
                            config="joint_short.json",
                            draw=True,
                        )
                    )[0]
                    good = (
                        board["size_mm"] == [23, 45]
                        and confirmation["status"] == "declined"
                    )
                    observed = dict(board=board, approval=confirmation)
                elif case == "B":
                    observed = (await call("sweep_quality", file="unknown.s1p"))[0]
                    good = (
                        observed["eligible_for_review"] and "assignment" not in observed
                    )
                elif case == "C":
                    observed = (await call("pi_sites", file="direct.s1p"))[0]
                    sites = {p["site"]: p for p in observed["candidates"]}
                    good = (
                        not observed["assignment"]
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
    if manifest(root) != before:
        raise ValueError("Test modified its input")
    save(
        out / "preflight.json",
        dict(
            mode="local_mcp_only",
            snapshot=snapshot_id(),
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
