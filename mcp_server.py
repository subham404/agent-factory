"""MCP server "harness": one tool, run_command, that runs a command in Podman.

Run: python mcp_server.py
Agents call it as harness/run_command. Refusals come back as {"error": "..."}.
"""
from __future__ import annotations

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


if __name__ == "__main__":
    mcp.run()
