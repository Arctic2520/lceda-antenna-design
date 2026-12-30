"""Replay approval failures and a newly authorized merge with the evaluation snapshot."""

import argparse
import asyncio
from pathlib import Path

from runner import snapshot_id
from antenna import save
from approval_replay import replay as run_host


async def replay():
    return await run_host(snapshot_id)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path)
    out = ap.parse_args().output
    if out.exists() or out.is_symlink():
        ap.error("Choose a new folder")
    data = asyncio.run(replay())
    out.mkdir(parents=True)
    save(out / "host.json", data)
    print(
        "Verified cancellation, timeout, stale inputs and a newly approved synthetic stitch."
    )
