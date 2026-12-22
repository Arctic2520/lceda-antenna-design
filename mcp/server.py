"""Start with a dedicated workspace containing only authorized inputs."""

import os
import sys
from pathlib import Path
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from toolkit import execute  # noqa: E402

server = FastMCP("antenna")
root = Path(os.environ["ANTENNA_WORKSPACE"]).resolve(strict=True)


@server.tool()
def inspect(file: str) -> list:
    """Inspect board edge and parts."""
    return execute(root, "inspect", file)


@server.tool()
def trace(file: str) -> list:
    """Trace labeled single-ended ports."""
    return execute(root, "trace", file)


@server.tool()
def screen(file: str) -> list:
    """Screen planar input geometry."""
    return execute(root, "screen", file)


@server.tool()
def sweep(file: str) -> dict:
    """Read S1P coverage."""
    return execute(root, "sweep", file)


@server.tool()
def solve(file: str, confirm: bool = False) -> dict:
    """Run an RF sweep only after confirmation."""
    return execute(root, "solve", file, confirm)


@server.tool()
def place(file: str, confirm: bool = False) -> dict:
    """Compare and place eligible copper on a project copy after confirmation."""
    return execute(root, "place", file, confirm)


@server.tool()
def tune(
    file: str, plane: str, lo: float = 2402, hi: float = 2480, confirm: bool = False
) -> dict:
    """Evaluate a calibrated sweep after confirmation. Frequencies in MHz."""
    return execute(root, "tune", file, confirm, plane, lo, hi)


if __name__ == "__main__":
    server.run(transport="stdio")
