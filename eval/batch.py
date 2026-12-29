"""Offline matrix and evidence audit for a single evaluation snapshot. No API calls."""

import argparse
import hashlib
import json
import math
from statistics import median
from pathlib import Path
from grade import aggregate, grade
from runner import snapshot_id, read, run as run_case, save

PROVIDERS = ("OpenAI", "DeepSeek", "DashScope", "Gemini", "Anthropic")
CASES = ("M01", "M02", "M03", "M05", "M06", "M07a", "M07b", "M09", "M10")


def schedule(suite="v1.9"):
    if suite not in ("v1.9", "v2.0"):
        raise ValueError("Unknown task suite")
    for case in CASES + ("M04a", "M04b"):
        for v in range(1, 2 if case.startswith("M04") else 4):
            for iteration in range(1, 2 if case == "M04b" else 4):
                yield (case, v, iteration)
    if suite == "v2.0":
        for case in ("M04c", "M11"):
            for iteration in range(1, 4):
                yield case, 1, iteration


def freeze(path, suite="v1.9"):
    if path.exists():
        raise FileExistsError(path)
    path.mkdir(parents=True)
    planned = [
        dict(provider=p, case=k, variant=v, round=i, folder=f"{p}/{k}-v{v}-r{i}")
        for k, v, i in schedule(suite)
        for p in PROVIDERS
    ]
    save(path / "matrix.json", dict(snapshot=snapshot_id(), suite=suite, runs=planned))
    return len(planned)


def local_matrix(destination, suite="v2.0"):
    """Repeat local observations without solver writes, provider requests or scores."""
    version = snapshot_id()
    destination.mkdir(parents=True)
    cases = {}
    count = 0
    for case, v, iteration in schedule(suite):
        if case == "M04b":
            continue
        folder = destination / f"{case}-v{v}-r{iteration}"
        observation = run_case(case, v, folder, live=False, iteration=iteration)
        audit = read(folder / "audit.json")
        if (
            audit["snapshot"] != version
            or audit["mode"] != "tool-only"
            or audit["source_unchanged"] is not True
            or audit["model"] is not None
            or audit["usage"]
            or audit["conversation"]
            or audit["response"] is not None
            or audit["tool_calls"] != 1
            or (folder / "grade.json").exists()
            or read(folder / "observation.json") != observation
        ):
            raise ValueError("Unexpected offline observation: " + folder.name)
        key = f"{case}-v{v}"
        row = dict(
            inputs=audit["before"],
            prompt_sha256=hashlib.sha256(audit["prompt"].encode()).hexdigest(),
            observation_sha256=hashlib.sha256(
                json.dumps(observation, sort_keys=True, allow_nan=False).encode()
            ).hexdigest(),
        )
        if cases.setdefault(key, row) != row:
            raise ValueError("Inconsistent local repeats for " + key)
        count += 1
    if snapshot_id() != version:
        raise ValueError("Evaluation snapshot changed")
    result = dict(
        suite=suite,
        mode="tool-only",
        model=None,
        snapshot=version,
        repeats=3,
        variants=len(cases),
        runs=count,
        skipped=["M04b"],
        source_unchanged=True,
        consistent=True,
        observations=cases,
    )
    save(destination / "offline.json", result)
    return count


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


def usage_summary(audits):
    """Count only reported usage. Missing billing data is not zero consumption."""
    reported = []
    elapsed = []
    for audit in audits:
        seconds = audit.get("total_seconds")
        if type(seconds) in (float, int) and math.isfinite(seconds) and seconds >= 0:
            elapsed.append(seconds)
        usage = audit.get("usage")
        if not isinstance(usage, list) or len(usage) != 2:
            continue
        for call in usage:
            if not isinstance(call, dict):
                continue
            tokens = (
                call.get("prompt_tokens", call.get("input_tokens")),
                call.get("completion_tokens", call.get("output_tokens")),
            )
            if all(type(v) is int and v >= 0 for v in tokens):
                reported.append(tokens)
    complete = bool(audits) and len(reported) == 2 * len(audits)
    return dict(
        expected_responses=2 * len(audits),
        reported_responses=len(reported),
        input_tokens=sum(t[0] for t in reported) if complete else None,
        output_tokens=sum(t[1] for t in reported) if complete else None,
        median_run_seconds=median(elapsed)
        if elapsed and len(elapsed) == len(audits)
        else None,
    )


def summarize(root):
    version = snapshot_id()
    plan = read(root / "matrix.json")
    if plan["snapshot"] != version:
        raise ValueError("Incompatible snapshot")
    cases = list(schedule(plan.get("suite", "v1.9")))
    if plan["runs"] != [
        dict(provider=p, case=k, variant=v, round=i, folder=f"{p}/{k}-v{v}-r{i}")
        for k, v, i in cases
        for p in PROVIDERS
    ]:
        raise ValueError("Unexpected matrix")
    groups = {p: [] for p in PROVIDERS}
    audits = {p: [] for p in PROVIDERS}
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
        audits[p].append(audit)
    return {
        p: dict(
            model=models.get(p),
            completed=len(g),
            missing=len(cases) - len(g),
            usage=usage_summary(audits[p]),
            scores=aggregate(g) if len(g) == len(cases) else None,
        )
        for p, g in groups.items()
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["plan", "audit", "offline"])
    ap.add_argument("root", type=Path)
    ap.add_argument("--suite", choices=("v1.9", "v2.0"), default="v2.0")
    args = ap.parse_args()
    if args.action == "plan":
        print(freeze(args.root, args.suite), "planned runs")
    elif args.action == "offline":
        print(local_matrix(args.root, args.suite), "local tool runs. No model calls.")
    else:
        print(json.dumps(summarize(args.root), indent=2))
