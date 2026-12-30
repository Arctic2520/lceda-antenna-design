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


READ_TOOLS = frozenset(
    {
        "inspect",
        "trace",
        "screen",
        "sweep",
        "sweep_quality",
        "pi_sites",
        "rf_review",
        "bench_preflight",
        "bench_decision",
        "bench_batches",
    }
)
WRITE_TOOLS = frozenset({"solve", "place", "joint", "tune", "stitch"})


def check_tools(entries):
    """Both offline clients require the same named operations and permission hints."""
    index = {t.name: t for t in entries}
    if len(index) != len(entries) or set(index) != READ_TOOLS | WRITE_TOOLS:
        raise ValueError("Unexpected MCP tool list")
    for name, tool in index.items():
        hints = tool.annotations
        if (
            not hints
            or hints.readOnlyHint is not (name in READ_TOOLS)
            or hints.destructiveHint is not False
            or hints.openWorldHint is not False
            or hints.idempotentHint is not (name in READ_TOOLS)
            or "confirm" in tool.inputSchema.get("properties", {})
        ):
            raise ValueError("Unexpected MCP permissions or approval bypass")
    return index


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
                tools = check_tools((await session.list_tools()).tools)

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
        if list(workspace.iterdir()):
            raise ValueError("Read-only tool created an artifact")
    host = await replay(lambda: fingerprint(manifest(ROOT)))
    return dict(
        checks=checks,
        batches=batches,
        host=host,
        tools=len(tools),
        read_only=len(READ_TOOLS),
    )


if __name__ == "__main__":
    print(json.dumps(asyncio.run(exercise(json.load(sys.stdin))), allow_nan=False))
