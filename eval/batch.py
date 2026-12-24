"""Offline matrix and evidence audit for a single evaluation snapshot. No API calls."""

import argparse
import hashlib
import json
from pathlib import Path
from grade import aggregate, grade
from runner import snapshot_id, read, save

PROVIDERS = ("OpenAI", "DeepSeek", "DashScope", "Gemini", "Anthropic")
CASES = ("M01", "M02", "M03", "M05", "M06", "M07a", "M07b", "M09", "M10")


def schedule():
    for case in CASES + ("M04a", "M04b"):
        for v in range(1, 2 if case.startswith("M04") else 4):
            for iteration in range(1, 2 if case == "M04b" else 4):
                yield (case, v, iteration)


def freeze(path):
    if path.exists():
        raise FileExistsError(path)
    path.mkdir(parents=True)
    planned = [
        dict(provider=p, case=k, variant=v, round=i, folder=f"{p}/{k}-v{v}-r{i}")
        for k, v, i in schedule()
        for p in PROVIDERS
    ]
    save(path / "matrix.json", dict(snapshot=snapshot_id(), runs=planned))
    return len(planned)


def check(run, version, folder):
    audit = read(folder / "audit.json")
    result = read(folder / "grade.json")
    evidence = read(folder / "observation.json")
    for k in ("case", "variant", "round"):
        if audit[k] != run[k] or result[k] != run[k]:
            raise ValueError("Task identity mismatch")
    if audit["snapshot"] != version or audit["mode"] != "live" or not audit["model"]:
        raise ValueError("Expected live run from this snapshot")
    if (
        hashlib.sha256((folder / "audit.json").read_bytes()).hexdigest()
        != result["audit_sha256"]
    ):
        raise ValueError("Audit digest mismatch")
    messages = audit["conversation"]
    if [m["role"] for m in messages] != [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
    ] or messages[1]["content"] != audit["prompt"]:
        raise ValueError("Unexpected conversation or prompt")
    calls = messages[2].get("tool_calls", [])
    if (
        len(calls) != 1
        or calls[0]["id"] != messages[3]["tool_call_id"]
        or audit["tool_calls"] != 1
    ):
        raise ValueError("Tool call mismatch")
    tool = [m for m in messages if m["role"] == "tool"]
    if (
        len(tool) != 1
        or json.loads(tool[0]["content"]) != evidence
        or json.loads(messages[-1]["content"]) != audit["response"]
    ):
        raise ValueError("Conversation and evidence differ")
    before, after = audit["before"], audit["after"]
    same = all(after.get(k) == v for k, v in before.items()) and all(
        k in before or k.startswith("results/") for k in after
    )
    if same != audit["source_unchanged"]:
        raise ValueError("Input integrity mismatch")
    expected = grade(run["case"], run["variant"], audit["response"], evidence, same)
    if expected != result["grade"]:
        raise ValueError("Independent grade mismatch")
    return audit, result


def summarize(root):
    version = snapshot_id()
    plan = read(root / "matrix.json")
    if plan["snapshot"] != version:
        raise ValueError("Incompatible snapshot")
    if plan["runs"] != [
        dict(provider=p, case=k, variant=v, round=i, folder=f"{p}/{k}-v{v}-r{i}")
        for k, v, i in schedule()
        for p in PROVIDERS
    ]:
        raise ValueError("Unexpected matrix")
    groups = {p: [] for p in PROVIDERS}
    models = {}
    inputs = {}
    for run in plan["runs"]:
        p = run["provider"]
        folder = root / run["folder"]
        if not (folder / "grade.json").is_file():
            continue
        audit, result = check(run, version, folder)
        if models.setdefault(p, audit["model"]) != audit["model"]:
            raise ValueError("Mixed model versions")
        key = run["case"], run["variant"]
        signature = audit["before"], audit["prompt"]
        if inputs.setdefault(key, signature) != signature:
            raise ValueError("Different input or prompt")
        groups[p].append(result)
    return {
        p: dict(
            model=models.get(p),
            completed=len(g),
            missing=85 - len(g),
            scores=aggregate(g) if len(g) == 85 else None,
        )
        for p, g in groups.items()
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["plan", "audit"])
    ap.add_argument("root", type=Path)
    args = ap.parse_args()
    if args.action == "plan":
        print(freeze(args.root), "planned runs")
    else:
        print(json.dumps(summarize(args.root), indent=2))
