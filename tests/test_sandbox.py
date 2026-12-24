"""Tests for the only code in the factory: the Podman command tool."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from runtime import sandbox

RUN = "003-todo-cli"


@pytest.fixture
def runs(tmp_path, monkeypatch):
    runs = tmp_path / "workspace" / "runs"
    (runs / RUN / "src").mkdir(parents=True)
    monkeypatch.setattr(sandbox, "RUNS", runs)
    for var in ("HARNESS_PODMAN_BIN", "HARNESS_PODMAN_IMAGE", "HARNESS_PODMAN_NETWORK",
                "HARNESS_PODMAN_MEMORY", "HARNESS_PODMAN_PIDS", "HARNESS_PODMAN_SHM"):
        monkeypatch.delenv(var, raising=False)
    return runs


class FakePodman:
    """Stands in for subprocess.run: answers info / image exists / run / kill."""

    def __init__(self, info_rc=0, image_rc=0, run_rc=0, timeout=False, missing=False):
        self.info_rc, self.image_rc, self.run_rc = info_rc, image_rc, run_rc
        self.timeout, self.missing = timeout, missing
        self.calls: list[list[str]] = []

    def __call__(self, args, **kwargs):
        self.calls.append(list(args))
        if self.missing:
            raise FileNotFoundError(args[0])
        sub = args[1]
        if sub == "info":
            return subprocess.CompletedProcess(args, self.info_rc, "", "Cannot connect to Podman")
        if sub == "image":
            return subprocess.CompletedProcess(args, self.image_rc, "", "")
        if sub == "run":
            if self.timeout:
                raise subprocess.TimeoutExpired(args, kwargs["timeout"], output="partial", stderr="")
            return subprocess.CompletedProcess(args, self.run_rc, "x" * 25_000, "err")
        return subprocess.CompletedProcess(args, 0, "", "")

    def run_call(self):
        return next(c for c in self.calls if c[1] == "run")


@pytest.fixture
def podman(monkeypatch):
    fake = FakePodman()
    monkeypatch.setattr(sandbox.subprocess, "run", fake)
    return fake


# ------------------------------------------------------------------- run_id
@pytest.mark.parametrize("bad", ["", "3-todo", "003", "003_todo", "003-Todo", "../003-x",
                                 "003-todo/../../x", "run-20261211-115515-c321", None])
def test_bad_run_id_refused(runs, podman, bad):
    with pytest.raises(sandbox.SandboxError, match="invalid run_id"):
        sandbox.run_command(bad, ["true"])
    assert podman.calls == []


def test_missing_run_folder_refused(runs, podman):
    with pytest.raises(sandbox.SandboxError, match="no run folder"):
        sandbox.run_command("004-nope", ["true"])
    assert podman.calls == []


# ---------------------------------------------------------------------- cwd
@pytest.mark.parametrize("cwd", ["..", "../002-other", "src/../..", "src/..", "..\\x"])
def test_cwd_with_dotdot_refused(runs, podman, cwd):
    with pytest.raises(sandbox.SandboxError, match=r"'\.\.'"):
        sandbox.run_command(RUN, ["true"], cwd=cwd)
    assert podman.calls == []


@pytest.mark.parametrize("cwd", ["/etc", "\\Windows", "C:\\Windows", "C:/x", "c:rel"])
def test_absolute_cwd_refused(runs, podman, cwd):
    with pytest.raises(sandbox.SandboxError, match="relative"):
        sandbox.run_command(RUN, ["true"], cwd=cwd)
    assert podman.calls == []


def test_symlink_escape_refused(runs, podman, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        os.symlink(outside, runs / RUN / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symlinks here")
    with pytest.raises(sandbox.SandboxError, match="escapes"):
        sandbox.run_command(RUN, ["true"], cwd="link")
    assert podman.calls == []


def test_command_must_be_list_of_strings(runs, podman):
    for bad in ["python -c 1", [], ["python", 1]]:
        with pytest.raises(sandbox.SandboxError, match="list of strings"):
            sandbox.run_command(RUN, bad)


# -------------------------------------------------------------- podman run
def test_argument_list_reaches_podman_unchanged(runs, podman):
    command = ["sh", "-c", "echo $HOME && ls 'a b'; rm -rf /", "--flag=;|&"]
    out = sandbox.run_command(RUN, command, cwd="src")

    args = podman.run_call()
    assert args[-len(command):] == command
    assert args[-len(command) - 1] == "harness-runner:latest"
    expected_flags = ["--rm", "--network=none", "--userns=keep-id", "--cap-drop=ALL",
                      "--security-opt=no-new-privileges", "--memory=2g",
                      "--pids-limit=512", "--shm-size=1g"]
    for flag in expected_flags:
        assert flag in args
    name = args[args.index("--name") + 1]
    assert name.startswith(f"harness-{RUN}-")
    mount = args[args.index("-v") + 1]
    assert mount == f"{sandbox.podman_path((runs / RUN).resolve())}:/work:Z"
    assert args[args.index("-w") + 1] == "/work/src"

    assert out["exit_code"] == 0 and out["timed_out"] is False
    assert len(out["stdout"]) == sandbox.MAX_OUTPUT
    assert out["stderr"] == "err"


def test_env_overrides(runs, podman, monkeypatch):
    monkeypatch.setenv("HARNESS_PODMAN_BIN", "/opt/podman")
    monkeypatch.setenv("HARNESS_PODMAN_NETWORK", "pasta")
    monkeypatch.setenv("HARNESS_PODMAN_IMAGE", "my-runner:1")
    sandbox.run_command(RUN, ["true"])
    args = podman.run_call()
    assert args[0] == "/opt/podman"
    assert "--network=pasta" in args
    assert args[-2:] == ["my-runner:1", "true"]
    assert args[args.index("-w") + 1] == "/work"


def test_commands_log_appended(runs, podman):
    sandbox.run_command(RUN, ["python", "-c", "print(1)"])
    sandbox.run_command(RUN, ["true"])
    lines = (runs / RUN / ".factory" / "commands.log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert 'exit=0' in lines[0] and '["python", "-c", "print(1)"]' in lines[0]


def test_timeout_kills_container(runs, monkeypatch):
    fake = FakePodman(timeout=True)
    monkeypatch.setattr(sandbox.subprocess, "run", fake)
    out = sandbox.run_command(RUN, ["sleep", "999"], timeout_s=1)
    name = fake.run_call()[fake.run_call().index("--name") + 1]
    assert ["podman", "kill", name] in fake.calls
    assert out["timed_out"] is True and out["exit_code"] is None
    assert out["stdout"] == "partial"


def test_podman_not_running(runs, monkeypatch):
    fake = FakePodman(info_rc=125)
    monkeypatch.setattr(sandbox.subprocess, "run", fake)
    with pytest.raises(sandbox.SandboxError, match="Podman is not running: start it with `podman machine start`"):
        sandbox.run_command(RUN, ["true"])
    assert not any(c[1] == "run" for c in fake.calls)


def test_podman_not_installed(runs, monkeypatch):
    monkeypatch.setattr(sandbox.subprocess, "run", FakePodman(missing=True))
    with pytest.raises(sandbox.SandboxError, match="Podman not found"):
        sandbox.run_command(RUN, ["true"])


def test_image_missing(runs, monkeypatch):
    fake = FakePodman(image_rc=1)
    monkeypatch.setattr(sandbox.subprocess, "run", fake)
    with pytest.raises(sandbox.SandboxError, match=r"podman build -t harness-runner:latest -f container/Containerfile container/"):
        sandbox.run_command(RUN, ["true"])
    assert not any(c[1] in ("run", "pull", "build") for c in fake.calls)


def test_windows_path_conversion():
    assert sandbox.podman_path(Path("C:/Users/me/agent-factory/workspace/runs/003-x"),
                               system="Windows") == "/mnt/c/Users/me/agent-factory/workspace/runs/003-x"
    assert sandbox.podman_path(Path("/Users/me/runs/003-x"), system="Darwin") == str(Path("/Users/me/runs/003-x"))


def test_mcp_server_exposes_run_command_and_now():
    import asyncio
    import mcp_server
    tools = asyncio.run(mcp_server.mcp.list_tools())
    assert sorted(t.name for t in tools) == ["now", "run_command"]
    assert mcp_server.now()["utc"].endswith("+00:00")
    assert "error" in mcp_server.run_command("bad", ["true"])


# --------------------------------------------------------------- real podman
def _podman_ready() -> bool:
    if not shutil.which(os.environ.get("HARNESS_PODMAN_BIN", "podman")):
        return False
    try:
        sandbox.check_podman()
    except sandbox.SandboxError:
        return False
    return True


@pytest.mark.podman
@pytest.mark.skipif(not _podman_ready(), reason="Podman or the harness-runner image is not available")
def test_real_podman_runs_python(runs):
    out = sandbox.run_command(RUN, ["python", "-c", "print(1)"], timeout_s=120)
    assert out["exit_code"] == 0, out
    assert out["stdout"].strip() == "1"
