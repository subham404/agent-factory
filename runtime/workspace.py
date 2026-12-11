"""Sandboxed workspace: per-run folders, the per-agent write policy and Docker commands.

Agents read and write files with Copilot's built-in tools; the preToolUse hook
(.github/hooks/, runtime/guard.py) confines those to the run's folder using
resolve/relative_to_run and check_write below. Commands still go through the
ws_run_command MCP tool (run_command below).

- Each run has its own workspace at <WORKSPACE>/runs/<run_id>/. Paths resolve under
  that folder; traversal, escaping symlinks and access to other runs are rejected.
- Write access is checked in Python per agent (WRITE_POLICY), not just in prompts.
- Commands run only inside Docker (no network, read-only root, dropped caps,
  non-root, resource limits). There is deliberately no host-shell fallback.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = Path(os.environ.get("HARNESS_WORKSPACE", ROOT / "workspace"))
DOCKER_IMAGE = os.environ.get("HARNESS_DOCKER_IMAGE", "python:3.12-slim")
# Headless Chromium needs more memory, processes and /dev/shm than plain Python.
DOCKER_MEMORY = os.environ.get("HARNESS_DOCKER_MEMORY", "2g")
DOCKER_PIDS = os.environ.get("HARNESS_DOCKER_PIDS", "512")
DOCKER_SHM = os.environ.get("HARNESS_DOCKER_SHM", "512m")
MAX_OUTPUT = 20000
MAX_READ = 200_000

WRITE_POLICY = {  # agent -> allowed path prefixes (relative to the workspace)
    "ba": ["docs/requirements.md"],
    "architect": ["docs/architecture.md"],
    "developer": ["src/"],
    "tester": ["tests/"],
}
COMMAND_AGENTS = {"developer", "tester"}


class WorkspaceError(Exception):
    pass


def run_root(run_id: str) -> Path:
    """The workspace folder of one run: <WORKSPACE>/runs/<run_id>."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id or ""):
        raise WorkspaceError(f"invalid run_id: {run_id!r}")
    return WORKSPACE / "runs" / run_id


def init_run_workspace(run_id: str, from_run: str | None = None) -> Path:
    """Create a run's workspace, empty or as a copy of an earlier run's workspace."""
    root = run_root(run_id)
    if root.exists():
        raise WorkspaceError(f"workspace for {run_id} already exists")
    if from_run:
        src = run_root(from_run)
        if not src.is_dir():
            raise WorkspaceError(f"no workspace for run {from_run}")
        shutil.copytree(src, root, symlinks=False,
                        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.tmp"))
    else:
        root.mkdir(parents=True)
    return root


def resolve(run_id: str, rel: str) -> Path:
    if not rel or os.path.isabs(rel):
        raise WorkspaceError("path must be relative to the workspace")
    base = run_root(run_id).resolve()
    target = (base / rel).resolve()
    if target != base and base not in target.parents:
        raise WorkspaceError(f"path escapes the workspace: {rel}")
    return target


def read_file(run_id: str, path: str) -> str:
    p = resolve(run_id, path)
    if not p.is_file():
        raise WorkspaceError(f"not a file: {path}")
    return p.read_text(encoding="utf-8", errors="replace")[:MAX_READ]


def list_files(run_id: str, path: str = ".") -> list[str]:
    run_root(run_id).mkdir(parents=True, exist_ok=True)
    base = run_root(run_id).resolve()
    root = resolve(run_id, path) if path not in {".", ""} else base
    if not root.exists():
        return []
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and not any(part.startswith(".") or part == "__pycache__" for part in p.parts):
            out.append(p.relative_to(base).as_posix())
    return out[:500]


def check_write(agent: str, rel: str) -> str:
    """Raise unless `agent` may write the workspace-relative path `rel` (WRITE_POLICY).
    Returns the normalised posix path. Shared by write_file and the Copilot hook guard."""
    allowed = WRITE_POLICY.get(agent)
    if not allowed:
        raise WorkspaceError(f"agent '{agent}' may not write files")
    norm = Path(rel).as_posix()
    if norm.startswith("./"):
        norm = norm[2:]
    if not any(norm == a or (a.endswith("/") and norm.startswith(a)) for a in allowed):
        raise WorkspaceError(f"agent '{agent}' may only write under {allowed}")
    return norm


def relative_to_run(run_id: str, target: Path) -> str:
    """Workspace-relative posix path of an absolute `target`, or raise if it is outside
    this run's folder (after resolving symlinks and '..')."""
    base = run_root(run_id).resolve()
    t = target.resolve()
    if t != base and base not in t.parents:
        raise WorkspaceError(f"path is outside this run's workspace ({base}): {target}")
    rel = t.relative_to(base).as_posix()
    return "." if rel in ("", ".") else rel


def write_file(run_id: str, path: str, content: str, agent: str) -> str:
    norm = check_write(agent, path)
    p = resolve(run_id, path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, p)  # atomic replace: safe to replay
    return f"wrote {norm} ({len(content)} chars)"


def run_command(run_id: str, command: str, agent: str, timeout: int = 120) -> dict:
    if agent not in COMMAND_AGENTS:
        raise WorkspaceError(f"agent '{agent}' may not run commands")
    if not shutil.which("docker"):
        raise WorkspaceError("docker not found. Commands only run inside Docker; there is no host fallback.")
    root = run_root(run_id)
    root.mkdir(parents=True, exist_ok=True)
    name = f"agent-factory-{uuid.uuid4()}"
    cmd = ["docker", "run", "--rm", "--name", name, "--network", "none", "--read-only",
           "--tmpfs", "/tmp", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--user", "65534:65534", "--pids-limit", DOCKER_PIDS, "--memory", DOCKER_MEMORY,
           "--shm-size", DOCKER_SHM, "--cpus", "1",
           "-v", f"{root.resolve()}:/workspace", "-w", "/workspace", "-e", "HOME=/tmp",
           DOCKER_IMAGE, "/bin/sh", "-c", command]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        return {"exit_code": None, "timed_out": True, "stdout": "", "stderr": f"timed out after {timeout}s"}
    return {"exit_code": r.returncode, "timed_out": False,
            "stdout": r.stdout[-MAX_OUTPUT:], "stderr": r.stderr[-MAX_OUTPUT:]}
