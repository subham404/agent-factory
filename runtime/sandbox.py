"""Run one command for a factory run inside a rootless Podman container.

This is the only code in the factory. Everything else (run state, logs, reports,
attempt limits, gates) is kept by the orchestrator agent in files under
workspace/runs/<run_id>/.factory/.

- run_id must look like 003-todo-cli and workspace/runs/<run_id>/ must exist.
- cwd is relative to the run folder; anything that leaves it is refused.
- command is an argument list handed to `podman run` unchanged (never a host shell).
- Each call appends one line to workspace/runs/<run_id>/.factory/commands.log,
  the only file this module writes.
- It never pulls or builds images.
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent
RUNS = Path(os.environ.get("HARNESS_WORKSPACE", ROOT / "workspace")) / "runs"

RUN_ID_RE = re.compile(r"^\d{3}-[a-z0-9-]+$")
MAX_OUTPUT = 20_000
MAX_TIMEOUT_S = 3600
BUILD_HINT = "podman build -t harness-runner:latest -f container/Containerfile container/"


class SandboxError(Exception):
    """A refusal or setup problem, returned to the agent as {"error": ...}."""


def settings() -> dict:
    """Podman settings, read from the environment on every call."""
    env = os.environ.get
    return {
        "bin": env("HARNESS_PODMAN_BIN", "podman"),
        "image": env("HARNESS_PODMAN_IMAGE", "harness-runner:latest"),
        "network": env("HARNESS_PODMAN_NETWORK", "none"),
        "memory": env("HARNESS_PODMAN_MEMORY", "2g"),
        "pids": env("HARNESS_PODMAN_PIDS", "512"),
        "shm": env("HARNESS_PODMAN_SHM", "1g"),
    }


# ----------------------------------------------------------------- validation
def run_folder(run_id: str) -> Path:
    """The resolved folder of an existing run, or raise."""
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise SandboxError(f"invalid run_id {run_id!r}: expected e.g. 003-todo-cli")
    runs = RUNS.resolve()
    folder = (RUNS / run_id).resolve()
    if folder.parent != runs:
        raise SandboxError(f"run folder for {run_id} escapes workspace/runs/")
    if not folder.is_dir():
        raise SandboxError(f"no run folder workspace/runs/{run_id}/")
    return folder


def resolve_cwd(folder: Path, cwd: str) -> str:
    """cwd as a posix path relative to the run folder ('.' for the folder itself)."""
    if not isinstance(cwd, str):
        raise SandboxError("cwd must be a string")
    cwd = cwd.strip() or "."
    if (cwd.startswith(("/", "\\")) or PureWindowsPath(cwd).drive
            or os.path.isabs(cwd)):
        raise SandboxError(f"cwd must be relative to the run folder: {cwd!r}")
    parts = PurePosixPath(cwd.replace("\\", "/")).parts
    if ".." in parts:
        raise SandboxError(f"cwd may not contain '..': {cwd!r}")
    target = (folder / Path(*parts)).resolve() if parts else folder
    if target != folder and folder not in target.parents:
        raise SandboxError(f"cwd escapes the run folder: {cwd!r}")
    if not target.is_dir():
        raise SandboxError(f"cwd is not a folder in the run: {cwd!r}")
    rel = target.relative_to(folder).as_posix()
    return rel if rel not in ("", ".") else "."


def check_command(command) -> list[str]:
    if (not isinstance(command, list) or not command
            or not all(isinstance(a, str) for a in command)):
        raise SandboxError('command must be a non-empty list of strings, e.g. ["python", "-m", "pytest", "-q"]')
    return command


# --------------------------------------------------------------------- podman
def podman_path(path: Path, system: str | None = None) -> str:
    """The run folder in the form Podman expects for -v.

    Windows: the podman machine (WSL) sees drive C: at /mnt/c, so C:\\x\\y -> /mnt/c/x/y.
    macOS and Linux: the host path is used as is (podman machine shares /Users).
    """
    system = system or platform.system()
    if system == "Windows":
        p = PureWindowsPath(str(path))
        if p.drive and p.drive[1:] == ":":
            rest = "/".join(p.parts[1:])
            return f"/mnt/{p.drive[0].lower()}/{rest}".rstrip("/")
        return p.as_posix()
    return str(path)


def _podman(args: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run([settings()["bin"], *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def check_podman() -> None:
    """Raise a clear error unless Podman answers and the image exists."""
    cfg = settings()
    try:
        info = _podman(["info", "--format", "{{.Host.Arch}}"], timeout=60)
    except FileNotFoundError:
        raise SandboxError(f"Podman not found ({cfg['bin']}): install Podman or set HARNESS_PODMAN_BIN")
    except subprocess.TimeoutExpired:
        raise SandboxError("Podman is not running: start it with `podman machine start`")
    if info.returncode != 0:
        detail = (info.stderr or info.stdout).strip()[-500:]
        raise SandboxError("Podman is not running: start it with `podman machine start`"
                           + (f" ({detail})" if detail else ""))
    image = _podman(["image", "exists", cfg["image"]], timeout=60)
    if image.returncode != 0:
        raise SandboxError(f"image {cfg['image']} not found: build it with `{BUILD_HINT}`")


def build_run_args(run_id: str, folder: Path, cwd: str, command: list[str],
                   name: str) -> list[str]:
    cfg = settings()
    workdir = "/work" if cwd == "." else f"/work/{cwd}"
    return [
        cfg["bin"], "run", "--rm",
        "--name", name,
        f"--network={cfg['network']}",
        "--userns=keep-id",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--memory={cfg['memory']}",
        f"--pids-limit={cfg['pids']}",
        f"--shm-size={cfg['shm']}",
        "--env", "HOME=/tmp",
        "-v", f"{podman_path(folder)}:/work:Z",
        "-w", workdir,
        cfg["image"],
        *command,
    ]


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _log(folder: Path, command: list[str], cwd: str, exit_code, seconds: float,
         note: str = "") -> None:
    log = folder / ".factory" / "commands.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} exit={exit_code} {seconds:.1f}s cwd={cwd} {json.dumps(command)}"
    with log.open("a", encoding="utf-8") as fh:
        fh.write(line + (f" ({note})" if note else "") + "\n")


def run_command(run_id: str, command: list[str], cwd: str = ".",
                timeout_s: int = 300) -> dict:
    """Run `command` in a fresh container with the run folder mounted at /work."""
    folder = run_folder(run_id)
    command = check_command(command)
    rel = resolve_cwd(folder, cwd)
    timeout_s = max(1, min(int(timeout_s), MAX_TIMEOUT_S))

    start = time.monotonic()
    try:
        check_podman()
    except SandboxError as exc:
        _log(folder, command, rel, "error", time.monotonic() - start, str(exc))
        raise

    name = f"harness-{run_id}-{uuid.uuid4().hex[:8]}"
    args = build_run_args(run_id, folder, rel, command, name)
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        try:
            _podman(["kill", name], timeout=60)
        except (subprocess.TimeoutExpired, OSError):
            pass
        _log(folder, command, rel, "timeout", time.monotonic() - start)
        stderr = _text(exc.stderr) + f"\ntimed out after {timeout_s}s; container {name} killed"
        return {"exit_code": None, "stdout": _text(exc.stdout)[-MAX_OUTPUT:],
                "stderr": stderr[-MAX_OUTPUT:], "timed_out": True}
    _log(folder, command, rel, r.returncode, time.monotonic() - start)
    return {"exit_code": r.returncode, "stdout": (r.stdout or "")[-MAX_OUTPUT:],
            "stderr": (r.stderr or "")[-MAX_OUTPUT:], "timed_out": False}
