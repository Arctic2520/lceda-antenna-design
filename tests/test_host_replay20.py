"""Exercise approval interruptions and the public read-only tool without model access."""

import asyncio
from importlib.util import find_spec
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from test_bench_report20 import ABR, ROOT, prepare, snapshot

SDK = find_spec("mcp")


@unittest.skipUnless(SDK and SDK.origin, "Optional MCP SDK")
class Host(unittest.TestCase):
    def test_approvals_fail_closed_and_recovery_checks_the_new_digest(self):
        sys.path.insert(0, str(ROOT / "eval"))
        self.addCleanup(sys.path.remove, str(ROOT / "eval"))
        from host_replay import replay

        log = asyncio.run(replay())
        self.assertEqual(log["solver_runs"], 0)
        self.assertEqual(log["model_requests"], 0)
        self.assertEqual(log["board_writes"], 0)
        events = log["events"]
        self.assertEqual([row["written"] for row in events], [False] * 7 + [True])
        self.assertEqual(
            [row["event"] for row in events],
            [
                "decline",
                "cancel",
                "invalid",
                "timeout",
                "lost",
                "stale",
                "timeout",
                "resume",
            ],
        )
        self.assertTrue(log["simulation_label_preserved"])
        self.assertEqual(log["combined_points"], 79)

    def test_client_can_read_but_not_override_the_decision(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def launch(folder):
            params = StdioServerParameters(
                command=sys.executable,
                args=["-B", str(ROOT / "mcp/server.py")],
                env={
                    "ANTENNA_WORKSPACE": str(folder),
                    "PYTHONUTF8": "1",
                    "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
                },
            )
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w) as client:
                    await client.initialize()
                    tools = (await client.list_tools()).tools
                    entry = next(t for t in tools if t.name == "bench_decision")
                    self.assertTrue(entry.annotations.readOnlyHint)
                    self.assertEqual(set(entry.inputSchema["properties"]), {"file"})
                    for name, want in [
                        ("link", "keep_link"),
                        ("trial", "try_series"),
                        ("test", "complete_record"),
                    ]:
                        path = f"{name}/revb-evidence.json"
                        answer = await client.call_tool(
                            "bench_decision", {"file": path}
                        )
                        self.assertFalse(answer.isError)
                        raw = answer.content[0].text
                        self.assertEqual(json.loads(raw)["action"], want)
                        for term in [
                            "private-operator",
                            "board-k",
                            "cal-k",
                            "load-k",
                            str(folder),
                        ]:
                            self.assertNotIn(term, raw)
                    failed = await client.call_tool(
                        "bench_decision", {"file": "changed/revb-evidence.json"}
                    )
                    self.assertTrue(failed.isError)
                    self.assertNotIn("private-operator", failed.content[0].text)

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ["link", "trial", "test", "changed"]:
                here = folder / name
                data = prepare(here, (-12.1, -12.2) if name == "link" else ABR[:2])
                data["facts"]["instrument"] = "private-operator"
                if name == "test":
                    data["facts"]["kind"] = "file_check"
                if name == "changed":
                    data["digests"]["L2"] = "a" * 64
                (here / "revb-evidence.json").write_text(
                    json.dumps(data), encoding="utf8"
                )
            before = snapshot(folder)
            asyncio.run(launch(folder))
            self.assertEqual(before, snapshot(folder))


if __name__ == "__main__":
    unittest.main()
