"""Hand-offs: one record per delegation, stored in state["agent_invocations"].

The orchestrator drives them:
  - context_init opens a hand-off (attempt counted, invocation_id issued);
  - run_get_state shows each agent's open hand-off and whether it is stale;
  - handoff_cancel closes stale or abandoned hand-offs.

The worker passes its invocation_id on every write, command and log. check() is a
read-only fence: it refuses a worker whose hand-off was cancelled, whose goal version
is old, or whose run is no longer running. This is the only part that cannot be left
to the orchestrator, because the orchestrator is blocked while a worker runs.
"""
from __future__ import annotations

import uuid

from . import state as st

CANCELLED = "CANCELLED"


def _find(state: dict, invocation_id: str | None) -> dict | None:
    return next((i for i in state.get("agent_invocations", [])
                 if invocation_id and i.get("id") == invocation_id), None)


def stale_reason(state: dict, inv: dict) -> str | None:
    """Why this hand-off may no longer write, or None if it is live."""
    if inv.get("status") == "cancelled":
        return inv.get("cancel_reason") or "cancelled by the orchestrator"
    if inv.get("goal_version") != state["goal"]["version"]:
        return f"goal changed to v{state['goal']['version']}"
    if state["status"] != "running":
        return f"run is {state['status']}"
    return None


def max_agent_attempts() -> int:
    """Delegations allowed per agent per run, read from harness.config.json (no default)."""
    limit = st.config().get("max_agent_attempts")
    if limit is None:
        raise st.StateError(f"max_agent_attempts is not set in {st.CONFIG_PATH.name}")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise st.StateError(f"max_agent_attempts in {st.CONFIG_PATH.name} must be a whole "
                            f"number of 1 or more, got {limit!r}")
    return limit


def open_handoff(state: dict, agent: str) -> dict:
    """Open a hand-off inside an st._mutate callback. Raises if not allowed."""
    if state["status"] != "running":
        raise st.StateError(f"cannot delegate while run is {state['status']}")
    attempts = state.setdefault("agent_attempts", {})
    count = attempts.get(agent, 0)
    limit = max_agent_attempts()
    if count >= limit:
        raise st.StateError(f"agent attempt limit reached for {agent} ({limit} attempts); "
                            "stop delegating and decide blocked if required work remains.")
    for inv in state.setdefault("agent_invocations", []):
        if inv.get("agent") == agent and inv.get("status") == "open":
            raise st.StateError(f"{agent} still has an open hand-off {inv['id']}; "
                                "cancel it with handoff_cancel before delegating again.")
    attempts[agent] = count + 1
    inv = {"id": f"{agent}-{uuid.uuid4().hex[:8]}", "agent": agent, "attempt": count + 1,
           "status": "open", "goal_version": state["goal"]["version"],
           "log_count": len(state["log"]), "ts": st.now()}
    state["agent_invocations"].append(inv)
    return inv


def _live(state: dict, invocation_id: str | None, agent: str) -> dict:
    if not invocation_id:
        raise st.StateError(f"{agent} must pass the invocation_id from its context")
    inv = _find(state, invocation_id)
    if inv is None:
        raise st.StateError(f"unknown invocation_id {invocation_id!r}")
    if inv["agent"] != agent:
        raise st.StateError(f"invocation {invocation_id} belongs to {inv['agent']}, not {agent}")
    reason = stale_reason(state, inv)
    if reason:
        raise st.StateError(f"{CANCELLED}: {reason}. Stop now, write nothing more and return "
                            "status cancelled.")
    return inv


def check(run_id: str, invocation_id: str | None, agent: str) -> dict:
    """Fence for worker writes and commands. Raises CANCELLED when stale."""
    return _live(st.load(run_id), invocation_id, agent)


def log_outcome(run_id: str, invocation_id: str | None, log_entry: dict) -> dict:
    """A worker logs its own outcome. Only a live hand-off may log; logging closes it."""
    agent = log_entry.get("agent", "")

    def close(state: dict):
        inv = _live(state, invocation_id, agent)
        log_entry["invocation_id"] = inv["id"]
        if inv["status"] == "open":
            inv.update(status="done", closed_at=st.now())

    return st.update_state(run_id, log_entry=log_entry, extra=close)


def cancel(run_id: str, reason: str, agent: str | None = None,
           invocation_id: str | None = None) -> list[dict]:
    """Orchestrator: cancel open hand-offs (all, one agent's, or one id). The attempt is
    given back if the goal changed or an interrupt was requested after it opened;
    a hand-off abandoned for any other reason keeps its attempt."""
    if not (reason or "").strip():
        raise st.StateError("handoff_cancel needs a reason")
    cancelled = []

    def apply(state: dict):
        attempts = state.setdefault("agent_attempts", {})
        for inv in state.get("agent_invocations", []):
            if inv.get("status") != "open":
                continue
            if agent and inv["agent"] != agent or invocation_id and inv["id"] != invocation_id:
                continue
            interrupted = (state.get("last_interrupt_at") or "") >= inv["ts"]
            refund = inv["goal_version"] != state["goal"]["version"] or interrupted
            inv.update(status="cancelled", cancel_reason=reason.strip(), closed_at=st.now(),
                       refunded=refund)
            if refund and attempts.get(inv["agent"], 0) > 0:
                attempts[inv["agent"]] -= 1
            cancelled.append({"agent": inv["agent"], "invocation_id": inv["id"],
                              "attempt_given_back": refund})
        if cancelled:
            st._append_md(state["run_id"], f"- `{st.now()}` orchestrator cancelled "
                          f"{', '.join(c['agent'] for c in cancelled)}: {reason.strip()}\n")

    st._mutate(run_id, apply)
    return cancelled


def overview(state: dict) -> dict:
    """Per agent: attempts used and its open hand-off, flagged stale if it must be cancelled."""
    out = {}
    for agent in sorted(st.DELEGATED_AGENTS):
        invs = [i for i in state.get("agent_invocations", []) if i.get("agent") == agent]
        open_inv = next((i for i in reversed(invs) if i.get("status") == "open"), None)
        last = invs[-1] if invs else None
        out[agent] = {
            "attempts": state.get("agent_attempts", {}).get(agent, 0),
            "last_status": last.get("status", "done") if last else None,
            "open_handoff": ({"invocation_id": open_inv["id"],
                              "goal_version": open_inv["goal_version"],
                              "stale": stale_reason(state, open_inv)} if open_inv else None),
        }
    return out
