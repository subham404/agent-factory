"""Copilot preToolUse hook: keeps harness agents' built-in file tools inside their run.

Declared only in the frontmatter of the agents in .github/agents/ (agent-scoped hooks):
    python3 .github/hooks/harness_guard.py --agent developer
so it never runs for default chat or other agents.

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
