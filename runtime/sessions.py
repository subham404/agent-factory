"""Which agent owns a Copilot chat session, for the repo-wide guard hook.

The hook in .github/hooks/hooks.json runs for every Copilot chat in this repo. VS Code's
PreToolUse input names the tool and the session_id but not the agent, so the hook
records the agent when the session starts and looks it up on every tool call:

- SessionStart (agent_type = the agent picked in the chat): the session's main agent;
- SubagentStart (agent_id, agent_type = the subagent's name): pushed on top of it;
- SubagentStop (agent_id): popped again.

The current agent is the latest subagent still running, else the main agent. A session
with no record (for example a chat started before the hook existed) has no agent, and
the guard refuses its tool calls.

Records are small JSON files in workspace/.hook_sessions/<session_id>.json (gitignored).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from runtime import sandbox


def sessions_dir() -> Path:
    return sandbox.RUNS.resolve().parent / ".hook_sessions"


def normalize_agent(name: object) -> str:
    """'Orchestrator', 'orchestrator.agent.md' or '.github/agents/ba.agent.md' -> name."""
    n = str(name or "").strip().lower().replace("\\", "/").rsplit("/", 1)[-1]
    for suffix in (".agent.md", ".md"):
        if n.endswith(suffix):
            n = n[: -len(suffix)]
    return n


def _file(session_id: object) -> Path | None:
    sid = str(session_id or "").strip()
    if not sid:
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", sid)[:200]
    return sessions_dir() / f"{safe}.json"


def _load(session_id: object) -> dict:
    f = _file(session_id)
    if not f:
        return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(session_id: object, data: dict) -> None:
    f = _file(session_id)
    if not f:
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(f)


def start(session_id: object, agent_type: object) -> None:
    """SessionStart: a new chat with the agent picked in the chat view."""
    _save(session_id, {"agent": normalize_agent(agent_type), "subagents": []})


def push_subagent(session_id: object, agent_id: object, agent_type: object) -> None:
    """SubagentStart. Idempotent per agent_id (the hook may run twice for one event)."""
    data = _load(session_id)
    subs = [s for s in data.get("subagents", []) if s.get("id") != str(agent_id)]
    subs.append({"id": str(agent_id), "agent": normalize_agent(agent_type)})
    data["subagents"] = subs
    data.setdefault("agent", "")
    _save(session_id, data)


def pop_subagent(session_id: object, agent_id: object) -> None:
    """SubagentStop."""
    data = _load(session_id)
    if not data:
        return
    data["subagents"] = [s for s in data.get("subagents", []) if s.get("id") != str(agent_id)]
    _save(session_id, data)


def current_agent(session_id: object) -> str:
    """The agent making calls in this session now, or '' if the session is unknown."""
    data = _load(session_id)
    subs = data.get("subagents") or []
    if subs:
        return subs[-1].get("agent", "")
    return data.get("agent", "")
