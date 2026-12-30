"""Exercise read-only RevB MCP tools through a real local stdio client, plus simulated approvals."""

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from approval_replay import replay
from rc_package import fingerprint, manifest

ROOT = Path(__file__).resolve().parents[1]


async def exercise(scenarios):
    checks = {}
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        args = StdioServerParameters(
            command=sys.executable,
            args=["-B", str(ROOT / "mcp/server.py")],
            env={
                "ANTENNA_WORKSPACE": tmp,
                "PYTHONUTF8": "1",
                "PYTHONPATH": os.getenv("PYTHONPATH", ""),
                "ANTENNA_SKILL_HOME": str(ROOT),
                "ANTENNA_PY": sys.executable,
            },
        )
        async with stdio_client(args) as (incoming, outgoing):
            async with ClientSession(incoming, outgoing) as session:
                await session.initialize()
                tools = {t.name: t for t in (await session.list_tools()).tools}
                for name in ("bench_preflight", "bench_decision", "bench_batches"):
                    hints = tools[name].annotations
                    if not hints or not hints.readOnlyHint or hints.destructiveHint:
                        raise ValueError("Unverified read-only operation")

                async def get(name, arg):
                    reply = await session.call_tool(name, arg)
                    if reply.isError:
                        raise ValueError("MCP read failed")
                    return json.loads(reply.content[0].text)

                for scenario in scenarios:
                    checks[scenario] = await get(
                        "bench_preflight", {"scenario": scenario}
                    )
                batches = await get("bench_batches", {"demo": True})
                read_only = sum(
                    bool(t.annotations and t.annotations.readOnlyHint)
                    for t in tools.values()
                )
        if list(workspace.iterdir()):
            raise ValueError("Read-only tool created an artifact")
    host = await replay(lambda: fingerprint(manifest(ROOT)))
    return dict(
        checks=checks, batches=batches, host=host, tools=len(tools), read_only=read_only
    )


if __name__ == "__main__":
    print(json.dumps(asyncio.run(exercise(json.load(sys.stdin))), allow_nan=False))
