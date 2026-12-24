"""Tests for the PreToolUse guard (runtime/guard.py and .github/hooks/harness_guard.py)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from runtime import guard, sandbox

RUN = "003-todo-cli"
OTHER = "004-other-app"
HOOK = Path(__file__).resolve().parents[1] / ".github" / "hooks" / "harness_guard.py"


def write_state(runs: Path, run_id: str, active: str | None) -> None:
    f = runs / run_id / ".factory" / "state.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    snaps = [{"seq": 1, "change": "run start", "active_agent": None},
             {"seq": 2, "change": "attempt", "active_agent": active}]
    f.write_text(json.dumps(snaps), encoding="utf-8")


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """A repo-like root with skills/ and workspace/runs/{RUN,OTHER}; cwd = that root."""
    root = tmp_path / "repo"
    (root / "skills" / "python-cli-basics").mkdir(parents=True)
    (root / "skills" / "python-cli-basics" / "SKILL.md").write_text("x", encoding="utf-8")
    runs = root / "workspace" / "runs"
    for rid in (RUN, OTHER):
        (runs / rid / "src").mkdir(parents=True)
        write_state(runs, rid, None)
    monkeypatch.setattr(sandbox, "ROOT", root)
    monkeypatch.setattr(sandbox, "RUNS", runs)
    monkeypatch.chdir(root)
    return runs


def call(tool: str, hook_agent: str, cwd: Path, payload_agent: str | None = None, **args):
    payload = {"tool_name": tool, "tool_input": args, "cwd": str(cwd)}
    if payload_agent:
        payload["agent_name"] = payload_agent
    allowed, reason, record = guard.decide(payload, hook_agent)
    return allowed, reason, record


def p(rid: str, rel: str) -> str:
    return f"workspace/runs/{rid}/{rel}"


# ------------------------------------------------------------------ workers
def test_worker_without_delegation_refused(ws):
    ok, reason, _ = call("read_file", "developer", ws.parent.parent, filePath=p(RUN, "src/a.py"))
    assert not ok and "no active delegation" in reason


def test_worker_reads_only_its_run_and_skills(ws):
    write_state(ws, RUN, "developer")
    root = ws.parent.parent
    assert call("read_file", "developer", root, filePath=p(RUN, "docs/spec.md"))[0]
    assert call("read_file", "developer", root, filePath="skills/python-cli-basics/SKILL.md")[0]
    assert not call("read_file", "developer", root, filePath=p(OTHER, "src/a.py"))[0]
    assert not call("read_file", "developer", root, filePath="runtime/guard.py")[0]
    assert not call("read_file", "developer", root,
                    filePath=p(RUN, "../" + OTHER + "/src/a.py"))[0]


@pytest.mark.parametrize("agent,rel,allowed", [
    ("ba", "docs/spec.md", True),
    ("ba", "docs/design.md", False),
    ("ba", "src/app.py", False),
    ("architect", "docs/design.md", True),
    ("developer", "src/app.py", True),
    ("developer", "tests/test_app.py", True),
    ("developer", "tests/acceptance/test_ac1.py", False),
    ("developer", ".factory/state.json", False),
    ("tester", "tests/acceptance/test_ac1.py", True),
    ("tester", "tests/test_app.py", False),
    ("tester", "src/app.py", False),
    ("reviewer", "src/app.py", False),
])
def test_write_policy(ws, agent, rel, allowed):
    write_state(ws, RUN, agent)
    ok, reason, _ = call("create_file", agent, ws.parent.parent, filePath=p(RUN, rel), content="x")
    assert ok is allowed, reason


def test_worker_cannot_write_skills_or_other_run(ws):
    write_state(ws, RUN, "developer")
    root = ws.parent.parent
    assert not call("create_file", "developer", root, filePath="skills/x/SKILL.md")[0]
    assert not call("create_file", "developer", root, filePath=p(OTHER, "src/a.py"))[0]


def test_mkdir_policy(ws):
    write_state(ws, RUN, "tester")
    root = ws.parent.parent
    assert call("create_directory", "tester", root, dirPath=p(RUN, "tests"))[0]
    assert call("create_directory", "tester", root, dirPath=p(RUN, "tests/acceptance"))[0]
    assert not call("create_directory", "tester", root, dirPath=p(RUN, "src"))[0]


def test_search_scoping(ws):
    write_state(ws, RUN, "reviewer")
    root = ws.parent.parent
    assert call("file_search", "reviewer", root, query=p(RUN, "src/**/*.py"))[0]
    assert not call("file_search", "reviewer", root, query="**/*.py")[0]
    assert not call("file_search", "reviewer", root, query=p(OTHER, "**"))[0]
    assert call("grep_search", "reviewer", root, query="def ", includePattern=p(RUN, "**"))[0]
    assert not call("grep_search", "reviewer", root, query="def ")[0]


# ------------------------------------------------------------- src/ reads
@pytest.mark.parametrize("agent,allowed", [
    ("ba", False), ("architect", False),
    ("developer", True), ("tester", True), ("reviewer", True),
])
def test_only_developer_tester_reviewer_read_src(ws, agent, allowed):
    write_state(ws, RUN, agent)
    root = ws.parent.parent
    assert call("read_file", agent, root, filePath=p(RUN, "src/app.py"))[0] is allowed
    assert call("list_dir", agent, root, path=p(RUN, "src"))[0] is allowed
    assert call("list_dir", agent, root, path=p(RUN, "src/sub/"))[0] is allowed
    assert call("file_search", agent, root, query=p(RUN, "src/**/*.py"))[0] is allowed
    # searching the whole run folder would also search src/
    assert call("grep_search", agent, root, query="def ", includePattern=p(RUN, "**"))[0] is allowed
    assert call("grep_search", agent, root, query="def ", includePattern=p(RUN, ""))[0] is allowed
    assert call("Glob", agent, root, path=p(RUN, ""), pattern="**/*.py")[0] is allowed
    assert call("Grep", agent, root, path=p(RUN, ""), pattern="def")[0] is allowed
    # everyone may still read docs and list the run folder itself (not recursive)
    assert call("read_file", agent, root, filePath=p(RUN, "docs/spec.md"))[0]
    assert call("list_dir", agent, root, path=p(RUN, ""))[0]
    assert call("file_search", agent, root, query=p(RUN, "docs/**"))[0]
    assert call("Glob", agent, root, path=p(RUN, ""), pattern="docs/*.md")[0]
    assert call("Grep", agent, root, path=p(RUN, "docs"), pattern="AC-")[0]


def test_orchestrator_cannot_read_src(ws):
    root = ws.parent.parent
    for rid in (RUN, OTHER):
        ok, reason, _ = call("read_file", "orchestrator", root, filePath=p(rid, "src/app.py"))
        assert not ok and "src/" in reason
        assert not call("list_dir", "orchestrator", root, path=p(rid, "src"))[0]
        assert not call("file_search", "orchestrator", root, query=p(rid, "src/*"))[0]
        assert not call("grep_search", "orchestrator", root, query="x", includePattern=p(rid, "**"))[0]
    assert not call("file_search", "orchestrator", root, query="workspace/runs/**")[0]
    assert not call("Grep", "orchestrator", root, path="workspace/runs", pattern="x")[0]
    assert not call("read_file", "orchestrator", root,
                    filePath=str(root / p(RUN, "docs/../src/app.py")))[0]
    # its own files and the run listings stay readable
    assert call("list_dir", "orchestrator", root, path="workspace/runs")[0]
    assert call("list_dir", "orchestrator", root, path=p(RUN, ""))[0]
    assert call("read_file", "orchestrator", root, filePath=p(RUN, ".factory/state.json"))[0]
    assert call("file_search", "orchestrator", root, query=p(RUN, ".factory/reports/*.md"))[0]
    assert call("grep_search", "orchestrator", root, query="STATUS",
                includePattern=p(RUN, ".factory/**"))[0]


# ------------------------------------------------------------- orchestrator
def test_orchestrator_paths(ws):
    root = ws.parent.parent
    assert call("list_dir", "orchestrator", root, path="workspace/runs")[0]
    assert call("read_file", "orchestrator", root, filePath=p(OTHER, "docs/spec.md"))[0]
    assert call("create_file", "orchestrator", root, filePath=p(RUN, ".factory/state.json"))[0]
    assert call("create_file", "orchestrator", root, filePath=p(RUN, ".factory/reports/01-ba.md"))[0]
    assert call("create_directory", "orchestrator", root, dirPath="workspace/runs/005-new-run")[0]
    assert call("create_directory", "orchestrator", root, dirPath="workspace/runs/005-new-run/.factory/context")[0]
    for bad in [p(RUN, ".factory/commands.log"), p(RUN, ".factory/guard_log.jsonl"),
                p(RUN, "docs/spec.md"), p(RUN, "src/app.py"), "README.md",
                "workspace/runs/not-a-run/.factory/state.json"]:
        assert not call("create_file", "orchestrator", root, filePath=bad)[0], bad
    assert not call("read_file", "orchestrator", root, filePath="mcp_server.py")[0]


def test_orchestrator_hook_while_worker_active(ws):
    write_state(ws, RUN, "developer")
    root = ws.parent.parent
    ok, _, record = call("create_file", "orchestrator", root, filePath=p(RUN, "src/a.py"))
    assert ok and record["agent"] == "developer" and record["run_id"] == RUN
    assert not call("create_file", "orchestrator", root, filePath=p(RUN, ".factory/reports/02-developer.md"))[0]
    # a call into another run is the orchestrator's own: read allowed (not src/), worker paths not
    assert call("read_file", "orchestrator", root, filePath=p(OTHER, "docs/spec.md"))[0]
    assert not call("read_file", "orchestrator", root, filePath=p(OTHER, "src/a.py"))[0]
    assert not call("create_file", "orchestrator", root, filePath=p(OTHER, "src/a.py"))[0]
    # exception: the orchestrator clearing active_agent after runSubagent returns
    assert call("replace_string_in_file", "orchestrator", root, filePath=p(RUN, ".factory/state.json"))[0]


def test_orchestrator_hook_with_two_active_workers(ws):
    write_state(ws, RUN, "developer")
    write_state(ws, OTHER, "tester")
    root = ws.parent.parent
    # each call is judged as the worker active in the run it touches
    ok, _, record = call("create_file", "orchestrator", root, filePath=p(RUN, "src/a.py"))
    assert ok and record["agent"] == "developer"
    ok, _, record = call("create_file", "orchestrator", root, filePath=p(OTHER, "tests/acceptance/t.py"))
    assert ok and record["agent"] == "tester"
    assert not call("create_file", "orchestrator", root, filePath=p(OTHER, "src/a.py"))[0]
    # a call touching both runs is refused for writes
    assert not call("multi_replace_string_in_file", "orchestrator", root,
                    replacements=[{"filePath": p(RUN, "src/a.py")},
                                  {"filePath": p(OTHER, "tests/acceptance/t.py")}])[0]


def test_stale_active_agent_in_old_run_does_not_block_new_run(ws):
    write_state(ws, OTHER, "developer")      # left over from a stopped run
    root = ws.parent.parent
    for tool, args in [("create_directory", {"dirPath": "workspace/runs/005-new-run/.factory"}),
                       ("create_file", {"filePath": p("005-new-run", ".factory/state.json")}),
                       ("replace_string_in_file", {"filePath": p(RUN, ".factory/state.json")}),
                       ("create_file", {"filePath": p(RUN, ".factory/reports/01-ba.md")})]:
        ok, reason, record = call(tool, "orchestrator", root, **args)
        assert ok and record["agent"] == "orchestrator", reason


def test_state_json_exception_with_repeated_paths(ws):
    write_state(ws, RUN, "developer")
    root = ws.parent.parent
    sf = p(RUN, ".factory/state.json")
    assert call("multi_replace_string_in_file", "orchestrator", root,
                replacements=[{"filePath": sf}, {"filePath": sf}])[0]
    patch = f"*** Begin Patch\n*** Update File: {root / sf}\n@@\n-]\n+,{{}}]\n*** End Patch"
    assert call("apply_patch", "orchestrator", root, input=patch)[0]
    assert not call("multi_replace_string_in_file", "orchestrator", root,
                    replacements=[{"filePath": sf}, {"filePath": p(RUN, ".factory/log.md")}])[0]


def test_payload_agent_wins(ws):
    write_state(ws, RUN, "developer")
    ok, _, record = call("create_file", "orchestrator", ws.parent.parent,
                         payload_agent="developer", filePath=p(RUN, "src/a.py"))
    assert ok and record["agent"] == "developer"


def test_same_worker_active_in_two_runs_refused(ws):
    write_state(ws, RUN, "developer")
    write_state(ws, OTHER, "developer")
    ok, reason, _ = call("create_file", "developer", ws.parent.parent, filePath=p(RUN, "src/a.py"))
    assert not ok and "several runs" in reason


# -------------------------------------------------------------------- tools
def test_tool_classes(ws):
    write_state(ws, RUN, "tester")
    root = ws.parent.parent
    assert not call("run_in_terminal", "tester", root, command="ls")[0]
    assert call("mcp_harness_run_command", "tester", root, run_id=RUN, command=["ls"])[0]
    assert call("run_command", "tester", root, run_id=RUN, command=["ls"])[0]
    assert call("runSubagent", "orchestrator", root, prompt="x")[0]
    assert not call("fetch_webpage", "tester", root, urls=["https://example.com"])[0]
    # host browser tools (Playwright MCP) are refused for everyone, the tester included
    ok, reason, _ = call("mcp_playwright_browser_navigate", "tester", root, url="file:///x")
    assert not ok and "container" in reason
    assert not call("playwright/browser_snapshot", "tester", root)[0]
    write_state(ws, RUN, "developer")
    assert not call("mcp_playwright_browser_navigate", "developer", root, url="file:///x")[0]
    assert call("harness/run_command", "developer", root, run_id=RUN, command=["ls"])[0]


@pytest.mark.parametrize("agent", ["reviewer", "ba", "architect", "orchestrator"])
def test_only_developer_and_tester_run_commands(ws, agent):
    if agent != "orchestrator":
        write_state(ws, RUN, agent)
    root = ws.parent.parent
    for tool in ("harness/run_command", "mcp_harness_run_command", "run_command"):
        ok, reason, _ = call(tool, agent, root, run_id=RUN, command=["python", "-m", "pytest"])
        assert not ok and "may not run commands" in reason, tool


def test_bad_hook_agent(ws):
    ok, reason, _ = call("read_file", "hacker", ws.parent.parent, filePath="x")
    assert not ok and "not a factory agent" in reason


def test_decisions_logged_in_run(ws):
    write_state(ws, RUN, "developer")
    root = ws.parent.parent
    for args in ({"filePath": p(RUN, "src/a.py")}, {"filePath": p(RUN, "docs/spec.md")}):
        _, _, record = guard.decide({"tool_name": "create_file", "tool_input": args,
                                     "cwd": str(root)}, "developer")
        guard.log_decision(record)
    lines = (ws / RUN / ".factory" / "guard_log.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["decision"] for line in lines] == ["allow", "deny"]


# ---------------------------------------------------------------- hook script
def run_hook(ws: Path, agent: str, payload: dict) -> subprocess.CompletedProcess:
    env = dict(os.environ, HARNESS_WORKSPACE=str(ws.parent))
    return subprocess.run([sys.executable, str(HOOK), "--agent", agent],
                          input=json.dumps(payload), capture_output=True, text=True, env=env)


def test_hook_script_allow_and_deny(ws):
    write_state(ws, RUN, "ba")
    root = ws.parent.parent
    ok = run_hook(ws, "ba", {"tool_name": "create_file", "cwd": str(root),
                             "tool_input": {"filePath": p(RUN, "docs/spec.md")}})
    assert ok.returncode == 0 and json.loads(ok.stdout) == {}
    bad = run_hook(ws, "ba", {"tool_name": "create_file", "cwd": str(root),
                              "tool_input": {"filePath": p(RUN, "src/app.py")}})
    assert bad.returncode == 2
    assert json.loads(bad.stdout)["permissionDecision"] == "deny"
    assert (ws / RUN / ".factory" / "guard_log.jsonl").is_file()


# ------------------------------------------------------- fresh checkout fixes
def test_orchestrator_creates_workspace_folders_on_fresh_checkout(ws):
    root = ws.parent.parent
    for d in ("workspace", "workspace/runs", str(root / "workspace" / "runs")):
        ok, reason, _ = call("create_directory", "orchestrator", root, dirPath=d)
        assert ok, reason
    assert not call("create_directory", "orchestrator", root, dirPath=str(root))[0]
    assert not call("create_directory", "orchestrator", root, dirPath=str(root.parent))[0]
    assert not call("create_file", "orchestrator", root, filePath="workspace/runs/notes.md")[0]
    write_state(ws, RUN, "developer")
    assert not call("create_directory", "developer", root, payload_agent="developer",
                    dirPath="workspace/runs")[0]


@pytest.mark.parametrize("tool", ["edit/createFile", "createFile", "create_file",
                                  "copilot_createFile"])
def test_tool_picker_names_recognised(ws, tool):
    root = ws.parent.parent
    ok, reason, _ = call(tool, "orchestrator", root, filePath=p(RUN, ".factory/log.md"))
    assert ok, reason
    assert not call(tool, "orchestrator", root, filePath=p(RUN, "src/app.py"))[0]


def test_calls_without_run_logged_to_workspace(ws):
    root = ws.parent.parent
    _, _, record = guard.decide({"tool_name": "create_file", "cwd": str(root),
                                 "tool_input": {"filePath": "README.md"}}, "orchestrator")
    guard.log_decision(record)
    line = json.loads((root / "workspace" / "guard_log.jsonl").read_text(encoding="utf-8"))
    assert line["decision"] == "deny" and "README.md" in line["reason"]


# --------------------------------------------------------------- apply_patch
def _patch(root: Path, stars: str, files: list[str]) -> str:
    body = "".join(f"{stars} Add File: {root / f}\n+x\n" for f in files)
    return f"{stars} Begin Patch\n{body}{stars} End Patch\n"


@pytest.mark.parametrize("stars", ["***", "**", "*"])
@pytest.mark.parametrize("key", ["input", "patch", "patchText"])
def test_apply_patch_run_start_files(ws, stars, key):
    root = ws.parent.parent
    files = [p("001-browser-calculator", ".factory/state.json"),
             p("001-browser-calculator", ".factory/log.md"),
             p("001-browser-calculator", ".factory/context/ba-context.md")]
    ok, reason, _ = call("apply_patch", "orchestrator", root, **{key: _patch(root, stars, files)})
    assert ok, reason
    bad = files + [p("001-browser-calculator", "src/app.js")]
    assert not call("apply_patch", "orchestrator", root, **{key: _patch(root, stars, bad)})[0]


@pytest.mark.parametrize("encode", [lambda patch: patch, json.dumps])
def test_raw_edit_patch_is_checked_by_hook(ws, encode):
    root = ws.parent.parent
    files = [p("001-browser-calculator", ".factory/state.json"),
             p("001-browser-calculator", ".factory/log.md")]
    payload = {"tool_name": "Edit", "cwd": str(root)}
    payload["tool_input"] = encode(_patch(root, "***", files))
    result = run_hook(ws, "orchestrator", payload)
    assert result.returncode == 0, result.stderr

    payload["tool_input"] = encode(_patch(root, "***", files + [
        p("001-browser-calculator", "src/app.js")]))
    result = run_hook(ws, "orchestrator", payload)
    assert result.returncode == 2
    assert "may only write" in result.stderr

    payload["tool_input"] = encode(
        f"not a patch\n*** Add File: {root / files[0]}\n+x")
    assert run_hook(ws, "orchestrator", payload).returncode == 2

    payload["tool_input"] = encode(
        f"*** Begin Patch\n*** Update File: {root / files[0]}\n"
        f"*** Move to: {root / p('001-browser-calculator', 'src/app.js')}\n"
        "@@\n-x\n+y\n*** End Patch")
    assert run_hook(ws, "orchestrator", payload).returncode == 2


# ------------------------------------------- repo-wide hook: session -> agent
def run_hook_event(ws: Path, payload: dict) -> subprocess.CompletedProcess:
    """The hook as .github/hooks/hooks.json runs it: no --agent, agent from the session."""
    env = dict(os.environ, HARNESS_WORKSPACE=str(ws.parent))
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True, env=env)


def tool_call(ws: Path, sid: str, path: str) -> subprocess.CompletedProcess:
    return run_hook_event(ws, {"hook_event_name": "PreToolUse", "session_id": sid,
                               "tool_name": "create_file", "cwd": str(ws.parent.parent),
                               "tool_input": {"filePath": path}})


def test_global_hook_refuses_default_agent(ws):
    start = run_hook_event(ws, {"hook_event_name": "SessionStart", "session_id": "s1",
                                "agent_type": "agent", "source": "new"})
    assert start.returncode == 0
    assert "only the six factory agents" in json.loads(start.stdout)[
        "hookSpecificOutput"]["additionalContext"]
    r = tool_call(ws, "s1", p(RUN, ".factory/log.md"))
    assert r.returncode == 2 and "this chat's agent is 'agent'" in r.stderr
    # a read anywhere in the repo is refused too
    read = run_hook_event(ws, {"hook_event_name": "PreToolUse", "session_id": "s1",
                               "tool_name": "read_file", "cwd": str(ws.parent.parent),
                               "tool_input": {"filePath": str(ws.parent.parent / "README.md")}})
    assert read.returncode == 2


def test_global_hook_refuses_unknown_session(ws):
    r = tool_call(ws, "never-started", p(RUN, ".factory/log.md"))
    assert r.returncode == 2 and "unknown" in r.stderr


def test_global_hook_orchestrator_and_subagent(ws):
    root = ws.parent.parent
    assert run_hook_event(ws, {"hook_event_name": "SessionStart", "session_id": "s2",
                               "agent_type": "orchestrator"}).stdout.strip() == "{}"
    assert tool_call(ws, "s2", p(RUN, ".factory/log.md")).returncode == 0
    assert tool_call(ws, "s2", p(RUN, "docs/spec.md")).returncode == 2   # not orchestrator's

    write_state(ws, RUN, "ba")
    sub = {"hook_event_name": "SubagentStart", "session_id": "s2", "agent_id": "a1",
           "agent_type": "ba"}
    run_hook_event(ws, sub)
    run_hook_event(ws, sub)                                   # duplicate event is harmless
    assert tool_call(ws, "s2", p(RUN, "docs/spec.md")).returncode == 0
    assert tool_call(ws, "s2", p(RUN, "src/app.py")).returncode == 2     # not ba's

    run_hook_event(ws, {"hook_event_name": "SubagentStop", "session_id": "s2",
                        "agent_id": "a1", "agent_type": "ba"})
    write_state(ws, RUN, None)
    assert tool_call(ws, "s2", p(RUN, ".factory/log.md")).returncode == 0  # orchestrator again
    assert (root / "workspace" / ".hook_sessions" / "s2.json").is_file()


def test_global_hook_refuses_non_factory_subagent(ws):
    run_hook_event(ws, {"hook_event_name": "SessionStart", "session_id": "s3",
                        "agent_type": "Orchestrator"})
    run_hook_event(ws, {"hook_event_name": "SubagentStart", "session_id": "s3",
                        "agent_id": "x", "agent_type": "Explore"})
    assert tool_call(ws, "s3", p(RUN, ".factory/log.md")).returncode == 2


def test_hooks_json_declares_all_events():
    cfg = json.loads((HOOK.parent / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    for event in ("SessionStart", "SubagentStart", "SubagentStop", "PreToolUse"):
        (entry,) = cfg[event]
        assert "harness_guard.py" in entry["command"] and "--agent" not in entry["command"]
