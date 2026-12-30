"""Local tools. Elicitation approval is never a model-supplied argument."""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Literal
from mcp.server.fastmcp import FastMCP, Context
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from toolkit import (
    execute,
    review_files,
    review_batches,
    prepare,
    approved,
    placement_job,
    place_reviewed,
    decline_placement,
)  # noqa: E402

server = FastMCP("antenna")
root = Path(os.environ["ANTENNA_WORKSPACE"]).resolve(strict=True)
READ = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False
)
lock = asyncio.Lock()


class Approval(BaseModel):
    approve: bool = Field(
        strict=True, description="Approve this one job and its new results folder"
    )


def accepted(response):
    return (
        getattr(response, "action", None) == "accept"
        and getattr(getattr(response, "data", None), "approve", None) is True
    )


async def submit(ctx, op, file, **options):
    request = dict(op=op, file=file, **options)
    async with lock:
        try:
            job = prepare(root, **request)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            return dict(status="missing_input", message=str(exc))
        details = json.dumps(
            {
                "operation": op,
                "solves_upper_bound": job["solves_upper_bound"],
                "args": job["arguments"],
                "input_sha256": job["digest"],
                "output": job["destination"],
                "separate_copper_review": job.get("review_copper", False),
            },
            ensure_ascii=False,
        )
        try:
            response = await ctx.elicit(
                message="Approve one local job? RF searches may run multiple solves (up to 2 hours). "
                + details,
                schema=Approval,
            )
        except Exception as exc:
            return dict(
                status="approval_required",
                reason="timeout" if isinstance(exc, TimeoutError) else "unavailable",
                message="Host approval unavailable. Review the request manually with authorize.py in a separate terminal.",
                request=request,
                plan=job,
            )
        if not accepted(response):
            return dict(
                status="declined",
                reason="cancelled"
                if getattr(response, "action", None) == "cancel"
                else "declined",
            )
        result = await asyncio.to_thread(approved, root, job, **request)
        if not (
            job.get("review_copper")
            and result.get("exit_code") == 0
            and result.get("decision", {}).get("stage") == "pending"
        ):
            return result
        proposal = await asyncio.to_thread(placement_job, root, job)
        result["review"] = proposal["review"]
        try:
            second = await ctx.elicit(
                message="Review the selected copper and approve a new PCB copy only. "
                + json.dumps(
                    {k: proposal[k] for k in ("review", "summary", "destination")},
                    ensure_ascii=False,
                ),
                schema=Approval,
            )
        except Exception as exc:
            return dict(
                result,
                status="approval_required",
                reason="timeout" if isinstance(exc, TimeoutError) else "unavailable",
                message="No copy created. Review index.html and confirm the exact proposal in a separate terminal.",
            )
        if not accepted(second):
            return await asyncio.to_thread(
                decline_placement, root, job, proposal, result
            )
        return await asyncio.to_thread(place_reviewed, root, job, proposal)


@server.tool(annotations=READ)
def inspect(file: str, depth_mm: float = 8) -> list:
    """Inspect all four edge strips, layers and unresolved items. 'conflicts' is top-only for older clients. Envelope hits never authorize placement. Check geometry_check and use joint for eligibility."""
    return execute(root, "inspect", file, depth=depth_mm)


@server.tool(annotations=READ)
def trace(file: str) -> list:
    """Trace labeled single-ended nets in a board. Review ambiguous and DC-shorted paths against a schematic before tuning."""
    return execute(root, "trace", file)


@server.tool(annotations=READ)
def screen(file: str) -> list:
    """Preflight a relative planar JSON configuration. Geometric validity alone cannot establish RF performance."""
    return execute(root, "screen", file)


@server.tool(annotations=READ)
def sweep(file: str) -> dict:
    """Read a passive S1P and return impedance, frequency bounds and point count. Ask for calibration evidence separately."""
    return execute(root, "sweep", file)


@server.tool(annotations=READ)
def rf_review(
    file: str,
    profile: str | None = None,
    board: int | None = None,
    span: float = 14,
    depth: float = 8,
) -> dict:
    """Read-only RF inspection. Omit profile for native JLCEDA .eprj3/.epro2 sheet-to-pad, clearance and return checks (board index starts at 1, span and depth in mm). A profile selects the earlier single-board rule check or the KiCad reference schematic. No result authorizes changes."""
    if profile is not None and (board is not None or span != 14 or depth != 8):
        raise ValueError(
            "Board selection and clearance parameters require native inspection"
        )
    return execute(
        root, "rf_review", file, profile=profile, board=board, span=span, depth=depth
    )


@server.tool(annotations=READ)
def sweep_quality(file: str) -> dict:
    """Check the raw S1P range, units and passivity for 2402–2480 MHz. Do not infer the calibration plane or assign components from this check."""
    return execute(root, "sweep_quality", file)


@server.tool(annotations=READ)
def bench_decision(file: str) -> dict:
    """Recompute a RevB decision from a relative revb-evidence.json and sibling originals. Returns no identifiers. A trial is advisory and cannot authorize placement, a solve or a hardware change."""
    return execute(root, "bench_decision", file)


@server.tool(annotations=READ)
def bench_preflight(
    file: str | None = None,
    plane: Literal["J1", "SMA"] | None = None,
    scenario: str | None = None,
) -> dict:
    """Check each RevB file, frequency and missing record without modifying inputs. Use a relative A1.s1p, revb-evidence.json or original ZIP, and a known plane only. Alternatively use scenario alone (keep, motion, complete, candidate, calibration, restore, partial, small, worse or drift)."""
    return review_files(root, file, plane=plane, scenario=scenario)


@server.tool(annotations=READ)
def bench_batches(files: list[str] | None = None, demo: bool = False) -> dict:
    """Recompute 2–8 separate RevB batches from relative revb-evidence.json files or original ZIPs. Never merge sweeps or treat a comparison as authorization. Use demo alone for a synthetic example."""
    return review_batches(root, files, demo=demo)


@server.tool(annotations=READ)
def pi_sites(
    file: str,
    include_four_port: bool = False,
    grid_profile: Literal["historical", "terminal"] = "historical",
) -> dict:
    """Inspect the bundled 23 mm J1 simulation. Set include_four_port for historical controls or choose terminal for the three refined grids. No new solve or hardware assignment."""
    if grid_profile == "terminal":
        if not include_four_port:
            raise ValueError(
                "The terminal grid profile requires include_four_port=true"
            )
        return execute(root, "pi_terminal", file)
    return execute(root, "pi_compare" if include_four_port else "pi_sites", file)


@server.tool(annotations=WRITE)
async def solve(file: str, ctx: Context) -> dict:
    """Solve a planar JSON after host approval. Requires an unused results folder. Inspect status and convergence before use."""
    return await submit(ctx, "solve", file)


@server.tool(annotations=WRITE)
async def place(file: str, ctx: Context) -> dict:
    """Compare structures for a nested single-board eprj3. After host approval draw on a copy only if the solver and DRC permit."""
    return await submit(ctx, "place", file)


@server.tool(annotations=WRITE)
async def joint(
    file: str,
    config: str,
    ctx: Context,
    draw: bool = False,
    resume_plan: str | None = None,
) -> dict:
    """Compare edges, offsets and structures. Optionally resume from a separate previous/plan.json, rechecking completed runs before solving missing cases. With draw=True request host approval separately for the solver and exact copper. Only a new copy can change."""
    return await submit(
        ctx, "joint", file, config=config, draw=draw, resume_plan=resume_plan
    )


@server.tool(annotations=WRITE)
async def tune(
    file: str, manifest: str, ctx: Context, lo: float = 2402, hi: float = 2480
) -> dict:
    """Review a measured S1P in MHz with a separate verified manifest. Ask if absent. Connector-plane data permits only a baseline report."""
    return await submit(ctx, "tune", file, manifest=manifest, lo=lo, hi=hi)


@server.tool(annotations=WRITE)
async def stitch(file: str, segments: list[str], plane: str, ctx: Context) -> dict:
    """Merge the first S1P with ordered subsequent segments at SMA, J1 or bare_load. Confirm identical setup and shared endpoints first."""
    return await submit(ctx, "stitch", file, segments=segments, plane=plane)


if __name__ == "__main__":
    server.run(transport="stdio")
