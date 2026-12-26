"""Interactive fallback for clients that cannot request MCP form approval."""

import argparse
import json
import secrets
import sys
from pathlib import Path
from antenna import read
from toolkit import prepare, approved, placement_job, place_reviewed, decline_placement


def review(root, request):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Use a separate interactive terminal")
    if (
        request.get("op") not in {"solve", "place", "tune", "joint", "stitch"}
        or "fixture" in request
    ):
        raise ValueError("Unexpected operation")
    plan = prepare(root, **request)
    print(json.dumps(plan, indent=2, ensure_ascii=True))
    challenge = secrets.token_hex(4)
    if (
        input(
            f"Approve this job once by typing {challenge}, or press Enter to cancel: "
        ).strip()
        != challenge
    ):
        return {"status": "declined"}
    result = approved(root, plan, **request)
    if (
        plan.get("review_copper")
        and result.get("exit_code") == 0
        and result.get("decision", {}).get("stage") == "pending"
    ):
        proposal = placement_job(root, plan)
        print(json.dumps(proposal, indent=2, ensure_ascii=False))
        challenge = secrets.token_hex(4)
        if (
            input(
                f"Review index.html. Type {challenge} for a new PCB copy or press Enter to stop: "
            ).strip()
            != challenge
        ):
            return decline_placement(root, plan, proposal, result)
        return place_reviewed(root, plan, proposal)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("request", type=Path)
    a = parser.parse_args()
    print(json.dumps(review(a.root, read(a.request))))
