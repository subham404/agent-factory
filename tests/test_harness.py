import json

import pytest

from runtime import context as ctx
from runtime import handoff as ho
from runtime import state as st
from runtime import workspace as ws


@pytest.fixture(autouse=True)
def tmp_env(tmp_path, monkeypatch):
    monkeypatch.setattr(st, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(st, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(ws, "WORKSPACE", tmp_path / "workspace")
    monkeypatch.setattr(ctx, "BUDGET_TOKENS", 400)
    (tmp_path / "workspace").mkdir()


def latest_invocation(rid, agent):
    invs = [i for i in st.load(rid)["agent_invocations"] if i["agent"] == agent]
    return invs[-1]["id"] if invs else ctx.init_context(rid, agent, "t")["invocation_id"]


def log(rid, agent, status, key=None):
    return ho.log_outcome(rid, latest_invocation(rid, agent),
                          {"agent": agent, "task": "t", "result": "r", "status": status,
                           "task_key": key})


def test_state_is_atomic_json_and_logs_fields():
    rid = st.create_run("goal")["run_id"]
    log(rid, "ba", "ok")
    s = json.loads(st.state_path(rid).read_text())
    e = s["log"][0]
    assert {"ts", "agent", "task", "input_source", "result", "status"} <= e.keys()
    assert (st.run_dir(rid) / "run_log.md").exists()
    assert not list(st.run_dir(rid).glob("*.tmp"))


def test_goal_update_auto_applies_and_continues():
    rid = st.create_run("v1 goal")["run_id"]
    s = st.update_goal(rid, "v2 goal", reason="user asked in chat")  # while running
    assert s["status"] == "running" and s["goal"]["version"] == 2
    assert s["pending_goal"] is None
    assert s["goal_history"][0]["text"] == "v1 goal"
    assert "v1 -> v2" in s["resume_note"]
    c = st.check_interrupt(rid)
    assert not c["stop"] and c["goal_version"] == 2
    st.request_interrupt(rid, "user", "again")
    st.update_state(rid, status="paused")
    assert st.update_goal(rid, "v3 goal")["goal"]["version"] == 3
    with pytest.raises(st.StateError):  # a finished run cannot change goal
        st.update_state(rid, gate={"decision": "blocked", "reason": "r", "approver": "a"})
        st.update_goal(rid, "v4 goal")


@pytest.fixture
def manual_approval(tmp_path, monkeypatch):
    cfg = tmp_path / "manual.json"
    cfg.write_text(json.dumps({"auto_approve_goal_updates": False}))
    monkeypatch.setattr(st, "CONFIG_PATH", cfg)


def test_interrupt_goal_update_resume_flow(manual_approval):
    rid = st.create_run("v1 goal")["run_id"]
    with pytest.raises(st.StateError):
        st.update_goal(rid, "x")  # still running
    st.request_interrupt(rid, "user", "scope change")
    assert st.check_interrupt(rid)["stop"]
    st.update_state(rid, status="paused")
    st.update_goal(rid, "v2 goal", reason="new need")
    assert st.load(rid)["status"] == "awaiting_approval"
    with pytest.raises(st.StateError):
        st.update_state(rid, status="running")  # agents cannot resume
    s = st.resume(rid, "subham")
    assert s["status"] == "running" and s["goal"]["version"] == 2
    assert s["goal_history"][0]["text"] == "v1 goal"
    assert "v1 -> v2" in s["resume_note"]


def test_gate_rules():
    rid = st.create_run("g")["run_id"]
    with pytest.raises(st.StateError):
        st.update_state(rid, status="done")  # no gate
    with pytest.raises(st.StateError):
        st.update_state(rid, gate={"decision": "shipped", "reason": "r", "approver": "a"})
    with pytest.raises(st.StateError):
        st.update_state(rid, gate={"decision": "shipped_with_waiver", "reason": "demo",
                                   "approver": "developer"})
    assert st.load(rid)["status"] == "running"


def test_ship_with_evidence_and_blocked():
    rid = st.create_run("g")["run_id"]
    ctx.init_context(rid, "reviewer", "review")
    log(rid, "reviewer", "approved")
    ctx.init_context(rid, "tester", "test")
    log(rid, "tester", "passed")
    st.update_state(rid, gate={"decision": "shipped", "reason": "ok", "approver": "a"})
    rid2 = st.create_run("g2")["run_id"]
    st.update_state(rid2, gate={"decision": "blocked", "reason": "tests fail", "approver": "a"})
    assert st.load(rid2)["status"] == "blocked"


def test_agent_attempt_limit_is_per_agent_not_task_key():
    rid = st.create_run("g")["run_id"]
    for i in range(3):
        ctx.init_context(rid, "developer", f"task {i}")
        log(rid, "developer", "ok", key=f"task-{i}")
        log(rid, "developer", "ok")  # duplicate logs do not consume attempts
    with pytest.raises(st.StateError):
        ctx.init_context(rid, "developer", "different task")
    assert st.load(rid)["agent_attempts"] == {"developer": 3}
    ctx.init_context(rid, "reviewer", "review")


def test_failed_context_initialization_does_not_consume_attempt():
    rid = st.create_run("g")["run_id"]
    with pytest.raises(ctx.ContextBudgetError):
        ctx.init_context(rid, "ba", "x" * 5000)
    assert st.load(rid)["agent_attempts"] == {}


def test_attempt_limit_cannot_be_raised_above_three(tmp_path):
    st.CONFIG_PATH.write_text(json.dumps({"max_agent_attempts": 4}))
    rid = st.create_run("g")["run_id"]
    with pytest.raises(st.StateError, match="between 1 and 3"):
        ctx.init_context(rid, "developer", "implement")
    assert st.load(rid)["agent_attempts"] == {}


def test_state_module_does_not_manage_handoffs():
    rid = st.create_run("v1")["run_id"]
    inv = ctx.init_context(rid, "developer", "implement v1")["invocation_id"]
    st.update_goal(rid, "v2")
    st.request_interrupt(rid, "user", "stop")
    # goal_update and interrupt_request only change the run; the hand-off stays open
    assert st.load(rid)["agent_invocations"][0]["status"] == "open"
    assert st.load(rid)["agent_attempts"]["developer"] == 1
    assert "handoffs" not in st.check_interrupt(rid)
    with pytest.raises(st.StateError, match="CANCELLED"):
        ho.check(rid, inv, "developer")                   # but the fence refuses it


def test_orchestrator_cancels_stale_handoff_after_goal_change():
    rid = st.create_run("v1")["run_id"]
    ctx.init_context(rid, "ba", "requirements")
    log(rid, "ba", "ok")                                  # finished: counts
    old = ctx.init_context(rid, "developer", "implement v1")["invocation_id"]
    ho.check(rid, old, "developer")                       # live
    st.update_goal(rid, "v2", reason="changed in chat")
    with pytest.raises(st.StateError, match="CANCELLED: goal changed to v2"):
        ho.check(rid, old, "developer")
    with pytest.raises(st.StateError, match="CANCELLED"):
        ho.log_outcome(rid, old, {"agent": "developer", "task": "t", "result": "r",
                                  "status": "ok"})
    view = ho.overview(st.load(rid))["developer"]
    assert view["open_handoff"]["stale"] == "goal changed to v2"
    with pytest.raises(st.StateError, match="handoff_cancel"):
        ctx.init_context(rid, "developer", "implement v2")  # must cancel first
    cancelled = ho.cancel(rid, "goal changed", agent="developer")
    assert cancelled == [{"agent": "developer", "invocation_id": old, "attempt_given_back": True}]
    assert st.load(rid)["agent_attempts"] == {"ba": 1, "developer": 0}
    new = ctx.init_context(rid, "developer", "implement v2")["invocation_id"]
    assert ctx.get_context(rid, "developer")["invocation_id"] == new
    assert ctx.get_context(rid, "developer")["goal_version"] == 2
    ho.check(rid, new, "developer")


def test_interrupt_then_cancel_gives_attempt_back_and_resume_allows_new_handoff():
    rid = st.create_run("g")["run_id"]
    inv = ctx.init_context(rid, "tester", "test")["invocation_id"]
    st.request_interrupt(rid, "user", "stop")
    with pytest.raises(st.StateError, match="CANCELLED: run is interrupt_requested"):
        ho.check(rid, inv, "tester")
    assert st.check_interrupt(rid)["stop"]
    assert ho.cancel(rid, "interrupted")[0]["attempt_given_back"]
    st.update_state(rid, status="paused")
    st.resume(rid, "Alice")
    inv2 = ctx.init_context(rid, "tester", "test again")["invocation_id"]
    ho.check(rid, inv2, "tester")
    assert st.load(rid)["agent_attempts"]["tester"] == 1


def test_abandoned_handoff_without_goal_change_keeps_its_attempt():
    rid = st.create_run("g")["run_id"]
    first = ctx.init_context(rid, "architect", "design")["invocation_id"]   # e.g. killed by Esc
    assert not ho.cancel(rid, "subagent was stopped", invocation_id=first)[0]["attempt_given_back"]
    with pytest.raises(st.StateError, match="CANCELLED"):
        ho.check(rid, first, "architect")
    ctx.init_context(rid, "architect", "design again")
    assert st.load(rid)["agent_attempts"]["architect"] == 2


def test_attempt_limit_with_cancelled_handoffs():
    rid = st.create_run("g")["run_id"]
    for _ in range(2):
        ctx.init_context(rid, "ba", "requirements")
        log(rid, "ba", "ok")
    ctx.init_context(rid, "ba", "third")
    st.update_goal(rid, "updated goal")
    ho.cancel(rid, "goal changed")
    assert st.load(rid)["agent_attempts"]["ba"] == 2       # cancelled third given back
    ctx.init_context(rid, "ba", "for the new goal")
    ho.cancel(rid, "abandoned", agent="ba")                # no goal change: not given back
    with pytest.raises(st.StateError, match="attempt limit"):
        ctx.init_context(rid, "ba", "fourth")
    assert st.load(rid)["agent_attempts"]["ba"] == 3


def test_worker_fence_rejects_missing_or_foreign_invocation():
    rid = st.create_run("g")["run_id"]
    inv = ctx.init_context(rid, "developer", "build")["invocation_id"]
    with pytest.raises(st.StateError, match="invocation_id"):
        ho.check(rid, None, "developer")
    with pytest.raises(st.StateError, match="belongs to developer"):
        ho.check(rid, inv, "tester")
    with pytest.raises(st.StateError, match="invocation_id"):
        ho.log_outcome(rid, None, {"agent": "developer", "task": "t", "result": "r",
                                   "status": "ok"})


def test_waiver_requires_both_outcomes_and_human_approver():
    rid = st.create_run("g")["run_id"]
    ctx.init_context(rid, "reviewer", "review")
    log(rid, "reviewer", "changes_needed")
    gate = {"decision": "shipped_with_waiver", "reason": "accepted", "approver": "Alice"}
    with pytest.raises(st.StateError, match="tester"):
        st.update_state(rid, gate=gate)
    ctx.init_context(rid, "tester", "test")
    log(rid, "tester", "failed")
    with pytest.raises(st.StateError, match="human"):
        st.update_state(rid, gate={**gate, "approver": "developer"})
    with pytest.raises(st.StateError):
        st.update_state(rid, gate={**gate, "decision": "shipped"})
    assert st.update_state(rid, gate=gate)["status"] == "done"


def test_old_outcomes_do_not_allow_shipping():
    rid = st.create_run("g")["run_id"]
    ctx.init_context(rid, "developer", "implement")
    log(rid, "developer", "ok")
    for agent, verdict in (("reviewer", "approved"), ("tester", "passed")):
        ctx.init_context(rid, agent, "check")
        log(rid, agent, verdict)
    gate = {"decision": "shipped", "reason": "ok", "approver": "Alice"}
    ctx.init_context(rid, "developer", "fix")
    with pytest.raises(st.StateError, match="reviewer"):
        st.update_state(rid, gate=gate)
    for agent, verdict in (("reviewer", "approved"), ("tester", "passed")):
        ctx.init_context(rid, agent, "recheck")
        log(rid, agent, verdict)
    st.update_goal(rid, "changed goal")
    with pytest.raises(st.StateError, match="reviewer"):
        st.update_state(rid, gate=gate)
    for agent, verdict in (("reviewer", "approved"), ("tester", "passed")):
        ctx.init_context(rid, agent, "check new goal")
        log(rid, agent, verdict)
    assert st.update_state(rid, gate=gate)["status"] == "done"


def test_latest_agent_attempt_needs_an_outcome():
    rid = st.create_run("g")["run_id"]
    for agent, verdict in (("reviewer", "approved"), ("tester", "passed")):
        ctx.init_context(rid, agent, "check")
        log(rid, agent, verdict)
    ctx.init_context(rid, "reviewer", "recheck")
    with pytest.raises(st.StateError, match="reviewer"):
        st.update_state(rid, gate={"decision": "shipped", "reason": "ok", "approver": "Alice"})


def test_generic_ok_does_not_replace_review_or_test_verdict():
    rid = st.create_run("g")["run_id"]
    for agent in ("reviewer", "tester"):
        ctx.init_context(rid, agent, "check")
        log(rid, agent, "ok")
    for decision in ("shipped", "shipped_with_waiver"):
        with pytest.raises(st.StateError, match="reviewer.*tester"):
            st.update_state(rid, gate={"decision": decision, "reason": "ok", "approver": "Alice"})


def test_context_isolation_and_trimming():
    rid = st.create_run("g")["run_id"]
    ctx.init_context(rid, "developer", "build it", skills=["python-cli-basics"])
    with pytest.raises(st.StateError):
        ctx.get_context(rid, "tester")  # no sibling access
    for i in range(30):
        v = ctx.append_entry(rid, "developer", "note", f"entry {i} " + "x" * 80)
    assert v["trimmed_entries"] > 0
    assert v["entries"][-1]["content"].startswith("entry 29")
    assert v["header"]["task"] == "build it"
    assert v["estimated_tokens"] <= 400


def test_context_fails_loudly_when_essentials_too_big():
    rid = st.create_run("g")["run_id"]
    with pytest.raises(ctx.ContextBudgetError):
        ctx.init_context(rid, "ba", "x" * 5000)


def test_workspace_sandbox_and_write_policy():
    rid = st.create_run("g")["run_id"]
    with pytest.raises(ws.WorkspaceError):
        ws.read_file(rid, "../secret.txt")
    with pytest.raises(ws.WorkspaceError):
        ws.write_file(rid, "src/a.py", "x", "reviewer")
    with pytest.raises(ws.WorkspaceError):
        ws.write_file(rid, "src/a.py", "x", "tester")
    ws.write_file(rid, "src/a.py", "print(1)", "developer")
    assert ws.read_file(rid, "src/a.py") == "print(1)"
    assert (ws.WORKSPACE / "runs" / rid / "src" / "a.py").is_file()
    with pytest.raises(ws.WorkspaceError):
        ws.run_command(rid, "ls", "reviewer")
    with pytest.raises(ws.WorkspaceError):
        ws.run_root("../escape")


def test_each_run_has_its_own_workspace():
    first = st.create_run("v1")["run_id"]
    ws.init_run_workspace(first)
    ws.write_file(first, "docs/requirements.md", "v1 stories", "ba")
    ws.write_file(first, "src/app.py", "v1", "developer")
    second = st.create_run("unrelated")["run_id"]
    ws.init_run_workspace(second)
    assert ws.list_files(second) == []                     # starts clean
    with pytest.raises(ws.WorkspaceError, match="escapes"):
        ws.read_file(second, f"../{first}/src/app.py")     # no access to other runs
    third = st.create_run("continue v1", from_run=first)["run_id"]
    ws.init_run_workspace(third, from_run=first)
    assert ws.list_files(third) == ["docs/requirements.md", "src/app.py"]
    ws.write_file(third, "src/app.py", "v2", "developer")
    assert ws.read_file(first, "src/app.py") == "v1"       # the copy is independent
    assert st.load(third)["from_run"] == first
    with pytest.raises(ws.WorkspaceError, match="already exists"):
        ws.init_run_workspace(third)
