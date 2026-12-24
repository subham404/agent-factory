"""Copilot hook for this repo: only the six factory agents may use tools here, and each
only inside its run and write paths.

Declared once, repo-wide, in .github/hooks/hooks.json, so it runs for every Copilot chat
in this repo (default chat and other agents included). VS Code's PreToolUse input does
not name the agent, so the script handles three events (see runtime/sessions.py):

- SessionStart / SubagentStart / SubagentStop: record which agent owns the session
  (agent_type) and which subagent is running. Never blocks.
- PreToolUse: look up the session's current agent. One of orchestrator, ba, architect,
  developer, tester, reviewer -> the policy in runtime/guard.py decides. Any other agent
  (the default agent, Ask/Edit, other custom agents, built-in subagents) or an unknown
  session -> denied.

`--agent NAME` forces the agent instead of the session lookup (used by the tests).

Allows by printing {} (no decision, normal approval flow). Denies by printing a
permissionDecision "deny" with the reason, the reason also on stderr, and exit code 2.
Any error inside the guard denies (fail closed). Decisions are logged to
workspace/runs/<run_id>/.factory/guard_log.jsonl (else workspace/guard_log.jsonl).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

SESSION_EVENTS = {"SessionStart", "SubagentStart", "SubagentStop"}


def deny(reason: str) -> int:
    reason = f"[harness guard] {reason}"
    print(json.dumps({
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                               "permissionDecisionReason": reason},
    }))
    print(reason, file=sys.stderr)
    return 2


def not_factory_reason(agent: str) -> str:
    who = f"this chat's agent is '{agent}'" if agent else "this chat's agent is unknown"
    return ("only the six factory agents (orchestrator, ba, architect, developer, tester, "
            f"reviewer) may use tools in this repo; {who}. Start a new chat and pick "
            "'orchestrator' in the agent picker.")


def session_event(event: str, payload: dict) -> int:
    from runtime import guard, sessions
    sid = payload.get("session_id") or payload.get("sessionId")
    out: dict = {}
    try:
        if event == "SessionStart":
            sessions.start(sid, payload.get("agent_type"))
            agent = sessions.normalize_agent(payload.get("agent_type"))
            if agent not in guard.AGENTS:
                out = {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                              "additionalContext": "[harness guard] "
                                              + not_factory_reason(agent)}}
        elif event == "SubagentStart":
            sessions.push_subagent(sid, payload.get("agent_id"), payload.get("agent_type"))
        else:
            sessions.pop_subagent(sid, payload.get("agent_id"))
    except OSError:
        pass   # recording failed: PreToolUse then finds no agent and denies (fail closed)
    print(json.dumps(out))
    return 0


def main() -> int:
    try:
        from runtime import guard, sessions
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        event = payload.get("hook_event_name") or payload.get("hookEventName") or "PreToolUse"
        if event in SESSION_EVENTS:
            return session_event(event, payload)
        args = sys.argv[1:]
        if "--agent" in args[:-1]:
            agent = args[args.index("--agent") + 1]
        else:
            agent = sessions.current_agent(payload.get("session_id") or payload.get("sessionId"))
        if agent not in guard.AGENTS:
            reason = not_factory_reason(agent)
            tool, args_, _, _ = guard.parse_payload(payload)
            guard.log_decision({"ts": guard.now(), "agent": agent or "?", "hook_agent": agent,
                                "run_id": None, "tool": tool, "decision": "deny",
                                "reason": reason, "args_keys": sorted(args_)})
            return deny(reason)
        allowed, reason, record = guard.decide(payload, agent)
        guard.log_decision(record)
    except Exception as exc:  # fail closed: a broken guard must not let writes through
        return deny(f"guard error: {type(exc).__name__}: {exc}")
    if not allowed:
        return deny(reason)
    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
