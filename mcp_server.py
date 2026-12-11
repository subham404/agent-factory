"""MCP server (stdio) exposing the harness tools to GitHub Copilot Chat.

Run: python mcp_server.py
All run_id arguments are optional and default to the current run (runs/CURRENT).
Errors are returned as {"error": "..."} so the agent can read and react to them.
"""
from __future__ import annotations

import functools

from mcp.server.fastmcp import FastMCP

from runtime import context as ctx
from runtime import handoff as ho
from runtime import state as st
from runtime import workspace as ws

mcp = FastMCP("harness")


def safe(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (st.StateError, ws.WorkspaceError, ctx.ContextBudgetError) as exc:
            return {"error": str(exc)}

    return wrapper


def tool(fn):
    return mcp.tool()(safe(fn))


# ------------------------------------------------------------------ run state
@tool
def run_start(goal: str, by: str = "user", from_run: str | None = None) -> dict:
    """Start a new run with a goal. Becomes the current run. Its files live in
    workspace/runs/<run_id>/. Pass from_run to start from a copy of an earlier run's
    files (to continue that work); otherwise the workspace starts empty."""
    return st.summary(start_run(goal, by, from_run))


def start_run(goal: str, by: str = "user", from_run: str | None = None) -> dict:
    if from_run:
        st.load(from_run)  # must be a real run
        ws.run_root(from_run)
    state = st.create_run(goal, by, from_run)
    ws.init_run_workspace(state["run_id"], from_run)
    return state


@tool
def run_get_state(run_id: str | None = None, full: bool = False) -> dict:
    """Get the run state: goal, plan, status, gate, recent log and handoffs (per agent:
    attempts used and any open hand-off, with stale set when it must be cancelled).
    Orchestrator: call it before every delegation. full=True returns everything."""
    s = st.load(st.resolve_run_id(run_id))
    return (s if full else st.summary(s)) | {"handoffs": ho.overview(s)}


@tool
def run_update_state(run_id: str | None = None, status: str | None = None,
                     plan: list[str] | None = None, agent: str | None = None,
                     task: str | None = None, input_source: str = "generated",
                     result: str = "", entry_status: str = "ok",
                     task_key: str | None = None, gate_decision: str | None = None,
                     gate_reason: str = "", gate_approver: str = "",
                     invocation_id: str | None = None) -> dict:
    """Log a step and/or update the run. To log: pass agent, task, result, entry_status
    (ok, approved, passed, changes_needed, failed, ...) and input_source (user|generated).
    Workers (ba, architect, developer, reviewer, tester) log their own outcome and must
    pass their invocation_id; a CANCELLED error means stop and return status cancelled.
    task_key identifies related work; it does not count attempts. status may be paused
    or done/blocked (after a gate). gate_decision: shipped | blocked |
    shipped_with_waiver, with reason and approver."""
    rid = st.resolve_run_id(run_id)
    log_entry = None
    if agent or task:
        log_entry = {"agent": agent, "task": task, "input_source": input_source,
                     "result": result, "status": entry_status, "task_key": task_key}
    if agent in st.DELEGATED_AGENTS:
        if status or plan is not None or gate_decision:
            raise st.StateError("workers only log their outcome; status, plan and gate "
                                "belong to the orchestrator")
        return st.summary(ho.log_outcome(rid, invocation_id, log_entry))
    gate = ({"decision": gate_decision, "reason": gate_reason, "approver": gate_approver}
            if gate_decision else None)
    return st.summary(st.update_state(rid, status=status, plan=plan, log_entry=log_entry,
                                      gate=gate))


# -------------------------------------------------------------------- context
@tool
def context_init(agent: str, task: str, skills: list[str] | None = None,
                 artifacts: list[str] | None = None, run_id: str | None = None) -> dict:
    """Orchestrator: prepare an agent's isolated context (task, skills from skills/,
    selected workspace artifacts) BEFORE each delegation. Returns invocation_id: put it
    in the delegation prompt. Each successful call consumes one of that agent's maximum
    three attempts. Refused while the agent still has an open hand-off: cancel it first
    with handoff_cancel. Never delegate if it fails."""
    return ctx.init_context(st.resolve_run_id(run_id), agent, task, skills, artifacts)


@tool
def context_get(agent: str, run_id: str | None = None) -> dict:
    """Get the context this agent was given: invocation_id, task, skills, artifacts and
    its entries."""
    return ctx.get_context(st.resolve_run_id(run_id), agent)


@tool
def context_append(agent: str, content: str, invocation_id: str, role: str = "note",
                   run_id: str | None = None) -> dict:
    """Append a note/result to this agent's own context. Oldest entries are trimmed
    automatically when the budget is exceeded. Refused with CANCELLED if the goal
    changed or the run was interrupted."""
    rid = st.resolve_run_id(run_id)
    ho.check(rid, invocation_id, agent)
    return ctx.append_entry(rid, agent, role, content)


# ------------------------------------------------------- interrupt / goal edit
@tool
def interrupt_request(reason: str = "", by: str = "user", run_id: str | None = None) -> dict:
    """Request that the running run stops at the next safe point."""
    return st.summary(st.request_interrupt(st.resolve_run_id(run_id), by, reason))


@tool
def goal_update(text: str, by: str = "user", mode: str = "replace", reason: str = "",
                run_id: str | None = None) -> dict:
    """Change the run's goal when the user asks for a new or changed goal in chat.
    By default (auto_approve_goal_updates) it applies at once: the old goal moves to
    goal_history, status becomes running and resume_note says what changed, so you
    continue immediately. A worker still running for the old goal is refused at its
    next write; call run_get_state and cancel its stale hand-off with handoff_cancel.
    If that setting is off, the run waits in awaiting_approval until a human calls
    run_resume."""
    return st.summary(st.update_goal(st.resolve_run_id(run_id), text, by, mode, reason))


@tool
def handoff_cancel(reason: str, agent: str | None = None, invocation_id: str | None = None,
                   run_id: str | None = None) -> dict:
    """ORCHESTRATOR ONLY: cancel open hand-offs (one agent's, one invocation_id, or all
    if neither is given). The worker is refused at its next write. The attempt is given
    back if the goal changed or an interrupt was requested after the hand-off opened."""
    return {"cancelled": ho.cancel(st.resolve_run_id(run_id), reason, agent, invocation_id)}


@tool
def run_resume(approver: str, run_id: str | None = None) -> dict:
    """HUMAN ONLY. Approve a pending goal (if any) and resume. Call this only after the
    user has explicitly said so in chat; pass their name as approver."""
    return st.summary(st.resume(st.resolve_run_id(run_id), approver))


# ------------------------------------------------------------ workspace tools
@tool
def ws_read_file(path: str, run_id: str | None = None) -> dict:
    """Read a file in the current run's workspace (workspace/runs/<run_id>/)."""
    return {"path": path, "content": ws.read_file(st.resolve_run_id(run_id), path)}


@tool
def ws_list_files(path: str = ".", run_id: str | None = None) -> dict:
    """List files in the current run's workspace (or a sub-path)."""
    return {"files": ws.list_files(st.resolve_run_id(run_id), path)}


@tool
def ws_write_file(path: str, content: str, agent: str, invocation_id: str) -> dict:
    """Write a file. Allowed paths depend on agent: ba=docs/requirements.md,
    architect=docs/architecture.md, developer=src/, tester=tests/. Pass your
    invocation_id; a CANCELLED error means stop and return status cancelled."""
    rid = st.resolve_run_id(None)
    ho.check(rid, invocation_id, agent)
    return {"result": ws.write_file(rid, path, content, agent)}


@tool
def ws_run_command(command: str, agent: str, invocation_id: str) -> dict:
    """Run a shell command inside a locked-down Docker container (developer/tester only).
    Pass your invocation_id; a CANCELLED error means stop and return status cancelled."""
    rid = st.resolve_run_id(None)
    ho.check(rid, invocation_id, agent)
    return ws.run_command(rid, command, agent)


if __name__ == "__main__":
    mcp.run()
