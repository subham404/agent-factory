"""Copilot preToolUse hook: keeps harness agents' built-in file tools inside their run.

Two entry points:
- Repo-wide hook, .github/hooks/harness_guard.json (no --agent). It fires for every
  Copilot tool call in the repo. It enforces the rules only when the payload names a
  harness agent (agentType / agent_type), which Copilot sends for subagents, i.e. the
  five workers the orchestrator delegates to. Any other call (default chat, other
  agents) is allowed at once with {} and not logged.
- Agent-scoped hook in the orchestrator's frontmatter (--agent orchestrator). The
  orchestrator is selected directly, so its payload carries no agentType and the
  repo-wide hook cannot recognise it.

Reads the hook payload (JSON) on stdin. Allows by printing {} (no decision, normal
approval flow). Denies by printing a permissionDecision "deny" with the reason, the
reason also on stderr, and exit code 2. Any error inside the guard denies (fail closed).
The policy itself is in runtime/guard.py; decisions are logged to
runs/<run_id>/guard_log.jsonl for harness calls only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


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


def main() -> int:
    try:
        from runtime import guard
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        args = sys.argv[1:]
        agent = args[args.index("--agent") + 1] if "--agent" in args[:-1] else ""
        if agent:                       # agent-scoped hook (orchestrator frontmatter)
            allowed, reason, record = guard.decide(payload, agent)
        else:                           # repo-wide hook (.github/hooks/harness_guard.json)
            payload_agent = guard.parse_payload(payload)[3]
            if payload_agent is None:   # not a harness subagent: default chat, other agents
                print("{}")
                return 0
            allowed, reason, record = guard.decide(payload, payload_agent)
            record["hook_agent"] = "global"
        guard.log_decision(record)
    except Exception as exc:  # fail closed: a broken guard must not let writes through
        return deny(f"guard error: {type(exc).__name__}: {exc}")
    if not allowed:
        return deny(reason)
    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
