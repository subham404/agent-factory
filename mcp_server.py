"""MCP server "harness": run_command, which runs a command in Podman, and now, which
returns the current UTC time (the orchestrator's timestamps in state.json).

Run: python mcp_server.py
Agents call them as harness/run_command and harness/now. Refusals come back as
{"error": "..."}.
"""
from __future__ import annotations

from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

from runtime import sandbox

mcp = FastMCP("harness")


@mcp.tool()
def run_command(run_id: str, command: list[str], cwd: str = ".", timeout_s: int = 300) -> dict:
    """Run a command in a fresh rootless Podman container with the run folder
    workspace/runs/<run_id>/ mounted at /work (no network by default).

    command is an argument list, e.g. ["python", "-m", "pytest", "-q", "tests/"];
    it is not run through a shell, so use ["sh", "-c", "..."] for pipes or &&.
    cwd is relative to the run folder. Returns exit_code, stdout, stderr (last
    20 000 characters each) and timed_out.
    """
    try:
        return sandbox.run_command(run_id, command, cwd, timeout_s)
    except sandbox.SandboxError as exc:
        return {"error": str(exc)}


@mcp.tool()
def now() -> dict:
    """The current UTC time as {"utc": "2026-12-11T11:55:20+00:00"} (ISO 8601, seconds).
    Use it for every timestamp you write; never guess a time."""
    return {"utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat()}


if __name__ == "__main__":
    mcp.run()
