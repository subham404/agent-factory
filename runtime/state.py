"""Run state: one atomic JSON file per run at runs/<run_id>/state.json.

Statuses: running, interrupt_requested, paused, awaiting_approval, done, blocked.

This module only stores and validates run state. Hand-off records live in
state["agent_invocations"] but are created, cancelled and checked by
runtime/handoff.py.
All mutations go through _mutate(), which takes a cross-process file lock,
loads the latest state, applies the change and replaces the file atomically.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = Path(os.environ.get("HARNESS_RUNS_DIR", ROOT / "runs"))
CONFIG_PATH = Path(os.environ.get("HARNESS_CONFIG", ROOT / "harness.config.json"))

STATUSES = {"running", "interrupt_requested", "paused", "awaiting_approval", "done", "blocked"}
STOP_STATUSES = STATUSES - {"running"}
GATE_DECISIONS = {"shipped", "blocked", "shipped_with_waiver"}
INPUT_SOURCES = {"user", "generated"}
OK_STATUSES = {"ok", "approved", "passed", "done"}
# max_agent_attempts has no default: it must be set in harness.config.json (see handoff.py).
DEFAULT_CONFIG = {"shipped_requires": ["reviewer", "tester"], "auto_approve_goal_updates": True}
DELEGATED_AGENTS = {"ba", "architect", "developer", "reviewer", "tester"}

_thread_lock = threading.RLock()


class StateError(Exception):
    """A rule of the run was violated (bad status change, missing run, ...)."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    return cfg


def run_dir(run_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id or ""):
        raise StateError(f"invalid run_id: {run_id!r}")
    return RUNS_DIR / run_id


def state_path(run_id: str) -> Path:
    return run_dir(run_id) / "state.json"


def atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def _file_lock(run_id: str):
    """Cross-process lock (CLI and MCP server may touch the same run)."""
    lock_path = run_dir(run_id) / ".lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _thread_lock, open(lock_path, "a+b") as fh:
        try:
            import fcntl  # POSIX

            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
        except ImportError:  # Windows
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


def load(run_id: str) -> dict:
    path = state_path(run_id)
    if not path.exists():
        raise StateError(f"run not found: {run_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _mutate(run_id: str, fn):
    with _file_lock(run_id):
        state = load(run_id)
        result = fn(state)
        state["updated_at"] = now()
        atomic_write_json(state_path(run_id), state)
        return result if result is not None else state


# ---------------------------------------------------------------- run pointer
def current_run_id() -> str | None:
    pointer = RUNS_DIR / "CURRENT"
    return pointer.read_text(encoding="utf-8").strip() if pointer.exists() else None


def resolve_run_id(run_id: str | None) -> str:
    rid = run_id or current_run_id()
    if not rid:
        raise StateError("no run_id given and no current run; call run_start first")
    return rid


# ------------------------------------------------------------------ lifecycle
def create_run(goal: str, by: str = "user", from_run: str | None = None) -> dict:
    if not goal or not goal.strip():
        raise StateError("goal must not be empty")
    run_id = "run-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    ts = now()
    state = {
        "run_id": run_id,
        "from_run": from_run,
        "status": "running",
        "created_at": ts,
        "updated_at": ts,
        "goal": {"version": 1, "text": goal.strip(), "set_by": by, "set_at": ts,
                 "mode": "initial", "approved": True, "approved_by": by},
        "goal_history": [],
        "pending_goal": None,
        "resume_note": None,
        "plan": [],
        "log": [],
        "agent_attempts": {},
        "agent_invocations": [],
        "interrupt": None,
        "last_interrupt_at": None,
        "gate": None,
    }
    with _file_lock(run_id):
        atomic_write_json(state_path(run_id), state)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    (RUNS_DIR / "CURRENT").write_text(run_id, encoding="utf-8")
    _append_md(run_id, f"# Run {run_id}\n\nGoal v1 ({by}, {ts}): {goal.strip()}\n\n")
    return state


def _append_md(run_id: str, text: str) -> None:
    with open(run_dir(run_id) / "run_log.md", "a", encoding="utf-8") as fh:
        fh.write(text)


def _add_log(state: dict, agent: str, task: str, input_source: str, result: str,
             status: str, task_key: str | None = None, invocation_id: str | None = None) -> dict:
    if input_source not in INPUT_SOURCES:
        raise StateError(f"input_source must be one of {sorted(INPUT_SOURCES)}")
    if not agent or not task:
        raise StateError("log entry needs agent and task")
    entry = {"seq": len(state["log"]) + 1, "ts": now(), "agent": agent, "task": task,
             "task_key": task_key, "input_source": input_source,
             "result": (result or "")[:2000], "status": status or "unknown",
             "goal_version": state["goal"]["version"],
             "agent_attempt": state.get("agent_attempts", {}).get(agent, 0),
             "invocation_id": invocation_id}
    state["log"].append(entry)
    _append_md(state["run_id"],
               f"- `{entry['ts']}` **{agent}** [{entry['status']}] ({input_source}) "
               f"{task} -> {entry['result'][:200]}\n")
    return entry


def add_log_entry(state: dict, log_entry: dict) -> dict:
    return _add_log(state, input_source=log_entry.get("input_source", "generated"),
                    agent=log_entry.get("agent", ""), task=log_entry.get("task", ""),
                    result=log_entry.get("result", ""), status=log_entry.get("status", ""),
                    task_key=log_entry.get("task_key"),
                    invocation_id=log_entry.get("invocation_id"))


def update_state(run_id: str, status: str | None = None, plan: list | None = None,
                 log_entry: dict | None = None, gate: dict | None = None,
                 extra=None) -> dict:
    """extra(state) runs inside the same lock before the change is saved; callers
    such as runtime/handoff.py use it to validate or update their own records."""
    def apply(state: dict):
        if extra:
            extra(state)
        if log_entry:
            add_log_entry(state, log_entry)
        if plan is not None:
            state["plan"] = plan
        if gate:
            _apply_gate(state, **gate)
        if status:
            _apply_status(state, status)
        return None

    return _mutate(run_id, apply)


def _apply_status(state: dict, new: str) -> None:
    if new not in STATUSES:
        raise StateError(f"unknown status {new!r}; use one of {sorted(STATUSES)}")
    cur = state["status"]
    if new == cur:
        return
    if new == "running":
        raise StateError("a stopped run can only be resumed by a human through run_resume")
    if new in {"done", "blocked"}:
        if not state["gate"]:
            raise StateError("record a gate decision before finishing the run")
        if cur in {"done", "blocked"}:
            raise StateError(f"run already {cur}")
    if new == "paused" and cur not in {"interrupt_requested", "running"}:
        raise StateError(f"cannot pause from {cur}")
    if new == "interrupt_requested":
        raise StateError("use interrupt_request to request an interrupt")
    if new == "awaiting_approval":
        raise StateError("awaiting_approval is set by goal_update")
    state["status"] = new
    _append_md(state["run_id"], f"- `{now()}` status -> **{new}**\n")


def _apply_gate(state: dict, decision: str, reason: str, approver: str) -> None:
    if decision not in GATE_DECISIONS:
        raise StateError(f"decision must be one of {sorted(GATE_DECISIONS)}")
    if not (reason or "").strip() or not (approver or "").strip():
        raise StateError("a gate decision needs a reason and an approver")
    if state["status"] != "running":
        raise StateError(f"cannot decide a gate while run is {state['status']}")
    if decision in {"shipped", "shipped_with_waiver"}:
        # A waiver can accept failures, but it cannot replace review and testing.
        required = set(config()["shipped_requires"]) | {"reviewer", "tester"}
        invocations = state.get("agent_invocations", [])
        latest_developer = max(
            (i["log_count"] for i in invocations
             if i["agent"] == "developer" and i["goal_version"] == state["goal"]["version"]),
            default=0,
        )
        latest = {}
        for e in state["log"]:
            if (e.get("goal_version") == state["goal"]["version"]
                    and e["seq"] > latest_developer):
                latest[e["agent"]] = e
        def accepted(agent: str, status: str) -> bool:
            if agent == "reviewer":
                return status == "approved" or (decision == "shipped_with_waiver"
                                                and status == "changes_needed")
            if agent == "tester":
                return status == "passed" or (decision == "shipped_with_waiver"
                                              and status == "failed")
            return status in (OK_STATUSES if decision == "shipped"
                              else OK_STATUSES | {"failed", "changes_needed"})

        missing = [
            a for a in sorted(required)
            if not latest.get(a)
            or not accepted(a, latest[a]["status"])
            or not state.get("agent_attempts", {}).get(a)
            or latest[a].get("agent_attempt") != state["agent_attempts"][a]
        ]
        if missing:
            raise StateError(f"cannot {decision}: missing current agent outcomes from {missing}. "
                             "Run the required agents, or decide blocked.")
        if decision == "shipped_with_waiver" and approver.strip().lower() in (
                DELEGATED_AGENTS | {"orchestrator"}):
            raise StateError("a waiver requires an explicitly named human approver")
    state["gate"] = {"decision": decision, "reason": reason.strip(),
                     "approver": approver.strip(), "decided_at": now()}
    state["status"] = "blocked" if decision == "blocked" else "done"
    _append_md(state["run_id"], f"- `{now()}` GATE **{decision}** by {approver}: {reason.strip()}\n")


# ------------------------------------------------------- interrupt / goal edit
def request_interrupt(run_id: str, by: str = "user", reason: str = "") -> dict:
    def apply(state: dict):
        if state["status"] != "running":
            raise StateError(f"can only interrupt a running run (status is {state['status']})")
        state["status"] = "interrupt_requested"
        state["interrupt"] = {"requested_at": now(), "by": by, "reason": reason}
        state["last_interrupt_at"] = state["interrupt"]["requested_at"]
        _add_log(state, "human" if by == "user" else by, "interrupt requested", "user",
                 reason or "no reason given", "interrupt_requested")
        return None

    return _mutate(run_id, apply)


def check_interrupt(run_id: str) -> dict:
    s = load(run_id)
    return {"run_id": run_id, "stop": s["status"] in STOP_STATUSES, "status": s["status"],
            "goal_version": s["goal"]["version"], "resume_note": s["resume_note"],
            "reason": (s["interrupt"] or {}).get("reason", ""),
            "instruction": ("STOP: save progress via run_update_state, set status paused, "
                            "then end your turn." if s["status"] == "interrupt_requested"
                            else "Do not continue until a human resumes the run."
                            if s["status"] in STOP_STATUSES else
                            "ok to continue. Call run_get_state before delegating.")}


def update_goal(run_id: str, text: str, by: str = "user", mode: str = "replace",
                reason: str = "") -> dict:
    if mode not in {"replace", "amend"}:
        raise StateError("mode must be replace or amend")
    if not (text or "").strip():
        raise StateError("new goal must not be empty")

    auto = bool(config().get("auto_approve_goal_updates"))

    def apply(state: dict):
        allowed = {"paused", "interrupt_requested", "awaiting_approval"}
        if auto:
            allowed.add("running")  # a new chat message means the previous turn has ended
        if state["status"] not in allowed:
            raise StateError("a goal can only change while the run is stopped "
                             f"(status is {state['status']})")
        version = state["goal"]["version"] + 1
        state["pending_goal"] = {"version": version, "text": text.strip(), "set_by": by,
                                 "set_at": now(), "mode": mode, "reason": reason, "approved": False}
        who = "human" if by == "user" else by
        if auto:
            _add_log(state, who, f"goal changed to v{version} ({mode})", "user", text.strip(),
                     "goal_changed")
            _apply_pending(state, "auto (goal change requested in chat)")
            _add_log(state, "human", "run continues with new goal", "user",
                     state["resume_note"], "running")
        else:
            state["status"] = "awaiting_approval"
            _add_log(state, who, f"proposed goal v{version} ({mode})", "user", text.strip(),
                     "awaiting_approval")
        return None

    return _mutate(run_id, apply)


def _apply_pending(state: dict, approver: str) -> None:
    """Make the pending goal current. The old goal stays in goal_history."""
    pending = state["pending_goal"]
    old = dict(state["goal"], superseded_at=now())
    state["goal_history"].append(old)
    state["goal"] = dict(pending, approved=True, approved_by=approver, approved_at=now())
    state["pending_goal"] = None
    state["resume_note"] = (f"Goal changed v{old['version']} -> v{pending['version']} "
                            f"({pending['mode']}). Reason: {pending.get('reason') or 'n/a'}. "
                            "Decide what finished work to keep and what to redo.")
    state["status"] = "running"
    state["interrupt"] = None
    _append_md(state["run_id"], f"- `{now()}` goal v{pending['version']} approved by {approver}: "
                                f"{pending['text']}\n")


def resume(run_id: str, approver: str) -> dict:
    if not (approver or "").strip():
        raise StateError("resume needs the approver's name")

    def apply(state: dict):
        if state["status"] not in {"paused", "awaiting_approval", "interrupt_requested"}:
            raise StateError(f"nothing to resume (status is {state['status']})")
        if state["pending_goal"]:
            _apply_pending(state, approver)
        else:
            state["resume_note"] = "Resumed without a goal change."
            state["status"] = "running"
            state["interrupt"] = None
        _add_log(state, "human", "run resumed", "user", state["resume_note"], "running")
        return None

    return _mutate(run_id, apply)


# --------------------------------------------------------------------- views
def summary(state: dict, last_n: int = 10) -> dict:
    return {k: state.get(k) for k in ("run_id", "from_run", "status", "goal", "pending_goal", "resume_note",
                                  "plan", "gate", "interrupt")} | {
        "agent_attempts": state.get("agent_attempts", {}),
        "goal_history_versions": [g["version"] for g in state["goal_history"]],
        "log_total": len(state["log"]), "log_recent": state["log"][-last_n:]}
