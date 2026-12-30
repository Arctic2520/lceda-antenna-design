"""Replay local approval paths on generated files. No solver, PCB or model API."""

from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from bench_session import digest, has_simulation_label


ROOT = Path(__file__).resolve().parents[1]


def load_server(workspace):
    spec = spec_from_file_location("antenna_fixture_server", ROOT / "mcp/server.py")
    api = module_from_spec(spec)
    with patch.dict(os.environ, ANTENNA_WORKSPACE=str(workspace)):
        spec.loader.exec_module(api)
    return api


def vectors(root):
    for name, first in (("left", 2402), ("right", 2441)):
        data = ["! SYNTHETIC approval replay", "# MHz S RI R 50"]
        for n in range(40):
            f = first + n
            data.append(f"{f} 0.12 {(f - 2441) / 1000:.4f}")
        (root / (name + ".s1p")).write_text("\n".join(data) + "\n", encoding="ascii")
    # A simulated host must never authorize this operation.
    (root / "solve.json").write_bytes((ROOT / "assets/sle_23mm.json").read_bytes())


def check(condition, why):
    if not condition:
        raise ValueError(why)


async def replay(snapshot_id):
    version = snapshot_id()
    trace = []
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        vectors(root)
        api = load_server(root)
        required = {"left.s1p", "right.s1p", "solve.json"}
        before = {name: digest(root / name) for name in required}
        job = dict(op="stitch", file="left.s1p", plane="SMA", segments=["right.s1p"])
        search = dict(op="solve", file="solve.json")

        async def ask(action, request=job):
            prompts = []

            async def respond(*, message, schema):
                prompt = json.loads(message[message.index("{") :])
                prompts.append(prompt)
                if action == "timeout":
                    raise TimeoutError("fixture")
                if action == "lost":
                    raise ConnectionError("fixture")
                if action == "stale":
                    with (root / "right.s1p").open("a", encoding="ascii") as f:
                        f.write("! input revised during consent\n")
                if action in ("cancel", "decline"):
                    return SimpleNamespace(action=action, data=None)
                if action == "invalid":
                    return SimpleNamespace(action="accept", data=None)
                if request != job or action not in ("stale", "resume"):
                    raise AssertionError(
                        "Only a synthetic stitch operation can be approved"
                    )
                return SimpleNamespace(action="accept", data=schema(approve=True))

            try:
                result = await api.submit(SimpleNamespace(elicit=respond), **request)
            except ValueError as exc:
                if action != "stale" or "Plan changed" not in str(exc):
                    raise
                result = {"status": "input_changed"}
            check(len(prompts) == 1, "Expected fresh host approval")
            prompt = prompts[0]
            check(prompt["operation"] == request["op"], "Approval target changed")
            trace.append(
                dict(
                    event=action,
                    operation=request["op"],
                    status=result["status"],
                    reason=result.get("reason"),
                    digest=prompt["input_sha256"],
                    solve_budget=prompt["solves_upper_bound"],
                    written=(root / "results").exists(),
                )
            )
            return result

        for event, wanted in (
            ("decline", "declined"),
            ("cancel", "declined"),
            ("invalid", "declined"),
            ("timeout", "approval_required"),
            ("lost", "approval_required"),
        ):
            with patch.object(
                api, "approved", side_effect=AssertionError("Unapproved run")
            ):
                answer = await ask(event, search)
            check(answer["status"] == wanted, "Expected solver request to stop")
            check({p.name for p in root.iterdir()} == required, "Unexpected output")
            check(
                {name: digest(root / name) for name in required} == before,
                "Fixture changed",
            )
        check(
            trace[3]["reason"] == "timeout" and trace[1]["reason"] == "cancelled",
            "A timeout must remain distinguishable from cancellation",
        )
        check(
            trace[0]["solve_budget"] > 0,
            "Use a real solver budget in the declined prompt",
        )
        check(
            (await ask("stale"))["status"] == "input_changed",
            "Stale approval was accepted",
        )
        check(not (root / "results").exists(), "Stale plan wrote output")
        check(
            (await ask("timeout"))["status"] == "approval_required", "Missing timeout"
        )
        check(not (root / "results").exists(), "Timeout wrote output")
        after = {name: digest(root / name) for name in required}
        with patch.object(api, "approved", side_effect=AssertionError("Cancelled run")):
            stopped = await ask("cancel")
        check(
            stopped["status"] == "declined" and trace[-1]["reason"] == "cancelled",
            "Cancellation must discard the pending action",
        )
        check(not (root / "results").exists(), "Cancellation wrote output")
        check(
            {name: digest(root / name) for name in required} == after,
            "Cancellation changed inputs",
        )
        answer = await ask("resume")
        check(
            trace[-4]["digest"]
            != trace[-3]["digest"]
            == trace[-2]["digest"]
            == trace[-1]["digest"],
            "Approval did not bind the new inputs",
        )
        check(
            answer.get("exit_code") == 0 and answer["segments"]["points"] == 79,
            "Expected a single seam and 79 distinct frequencies",
        )
        check(
            has_simulation_label(root / "results/combined.s1p"), "Lost synthetic label"
        )
        check(
            {name: digest(root / name) for name in required} == after,
            "Stitch changed inputs",
        )
    check(version == snapshot_id(), "Code changed during replay")
    return dict(
        mode="synthetic_host_replay",
        model=None,
        model_requests=0,
        solver_runs=0,
        board_writes=0,
        originals_unchanged=True,
        snapshot=version,
        events=trace,
        combined_points=79,
        simulation_label_preserved=True,
    )
