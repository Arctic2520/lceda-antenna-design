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
        self.assertEqual([row["written"] for row in events], [False] * 8 + [True])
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
                "cancel",
                "resume",
            ],
        )
        self.assertEqual(events[-2]["reason"], "cancelled")
        self.assertEqual(events[-2]["operation"], events[-1]["operation"])
        self.assertEqual(events[-2]["digest"], events[-1]["digest"])
        self.assertNotEqual(events[-4]["digest"], events[-1]["digest"])
        self.assertTrue(log["simulation_label_preserved"])
        self.assertEqual(log["combined_points"], 79)

    def test_clients_check_each_tool_permission_not_just_counts(self):
        from types import SimpleNamespace
        from rc_mcp import check_tools, READ_TOOLS, WRITE_TOOLS

        def tool(name, read):
            return SimpleNamespace(
                name=name,
                annotations=SimpleNamespace(
                    readOnlyHint=read,
                    idempotentHint=read,
                    destructiveHint=False,
                    openWorldHint=False,
                ),
                inputSchema={"properties": {}},
            )

        entries = {
            name: tool(name, name in READ_TOOLS) for name in READ_TOOLS | WRITE_TOOLS
        }
        items = list(entries.values())
        self.assertEqual(check_tools(items), entries)
        with self.assertRaises(ValueError):
            check_tools(items + items[:1])
        with self.assertRaises(ValueError):
            check_tools(items[:-1])
        entries["bench_preflight"].annotations, entries["place"].annotations = (
            entries["place"].annotations,
            entries["bench_preflight"].annotations,
        )
        with self.assertRaises(ValueError):
            check_tools(items)
        entries["bench_preflight"].annotations, entries["place"].annotations = (
            entries["place"].annotations,
            entries["bench_preflight"].annotations,
        )
        entries["solve"].inputSchema["properties"]["confirm"] = {}
        with self.assertRaises(ValueError):
            check_tools(items)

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
                    for tool in ("bench_preflight", "bench_batches"):
                        entry = next(t for t in tools if t.name == tool)
                        self.assertTrue(entry.annotations.readOnlyHint)
                        self.assertFalse(entry.annotations.destructiveHint)
                    for tool, args, field, want in (
                        ("bench_preflight", {"file": "link/A1.s1p"}, "status", "ready"),
                        (
                            "bench_preflight",
                            {"file": "changed/revb-evidence.json"},
                            "status",
                            "incomplete",
                        ),
                        ("bench_preflight", {"scenario": "motion"}, "status", "retest"),
                        (
                            "bench_batches",
                            {
                                "files": [
                                    "link/revb-evidence.json",
                                    "trial/revb-evidence.json",
                                ]
                            },
                            "status",
                            "blocked",
                        ),
                        ("bench_batches", {"demo": True}, "status", "separate"),
                    ):
                        answer = await client.call_tool(tool, args)
                        self.assertFalse(answer.isError, tool)
                        raw = answer.content[0].text
                        self.assertEqual(json.loads(raw)[field], want)
                        for term in (
                            "private-operator",
                            "board-k",
                            "cal-k",
                            "load-k",
                            "lot-k",
                            str(folder),
                            "sha256",
                            "GRM188",
                        ):
                            self.assertNotIn(term, raw)
                    for tool, args in (
                        ("bench_preflight", {"file": "../private-operator.s1p"}),
                        (
                            "bench_preflight",
                            {"file": "link/A1.s1p", "scenario": "motion"},
                        ),
                        ("bench_batches", {"files": ["link/A1.s1p", "trial/A1.s1p"]}),
                        (
                            "bench_batches",
                            {
                                "files": [
                                    "link/revb-evidence.json",
                                    "../private-operator.zip",
                                ]
                            },
                        ),
                        ("bench_batches", {"files": [], "demo": True}),
                    ):
                        rejected = await client.call_tool(tool, args)
                        self.assertTrue(rejected.isError)
                        self.assertNotIn("private-operator", rejected.content[0].text)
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
