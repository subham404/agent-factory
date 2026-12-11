"""Per-agent context files: runs/<run_id>/context/<agent>.json.

An agent gets ONLY: its task, assigned skills, selected workspace artifacts and
its own entries. Never the parent or sibling conversation. Trimming drops the
oldest complete entries; the header (task, skills, artifacts) and the latest
entry are always kept. If the essentials alone exceed the budget, we fail
loudly. There is no hidden summarization.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import handoff as ho
from . import state as st
from .workspace import ROOT, WorkspaceError, resolve

SKILLS_DIR = Path(os.environ.get("HARNESS_SKILLS_DIR", ROOT / "skills"))
BUDGET_TOKENS = int(os.environ.get("HARNESS_CONTEXT_TOKENS", "12000"))
ARTIFACT_CHAR_LIMIT = 8000


class ContextBudgetError(Exception):
    pass


def estimate_tokens(obj) -> int:
    """Deliberately conservative: ~3 bytes per token. Not a real tokenizer."""
    return len(json.dumps(obj, ensure_ascii=False).encode("utf-8")) // 3 + 1


def _path(run_id: str, agent: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", agent or ""):
        raise st.StateError(f"invalid agent name: {agent!r}")
    return st.run_dir(run_id) / "context" / f"{agent}.json"


def _load_skill(name: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", name):
        raise st.StateError(f"invalid skill name: {name!r}")
    f = SKILLS_DIR / name / "SKILL.md"
    if not f.exists():
        raise st.StateError(f"skill not found in this repo: {name}")
    return {"name": name, "text": f.read_text(encoding="utf-8")}


def init_context(run_id: str, agent: str, task: str, skills: list[str] | None = None,
                 artifacts: list[str] | None = None) -> dict:
    if agent not in st.DELEGATED_AGENTS:
        raise st.StateError(f"unknown delegated agent: {agent!r}")
    if not (task or "").strip():
        raise st.StateError("context needs a task")
    arts = []
    for rel in artifacts or []:
        try:
            p = resolve(run_id, rel)
            text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
        except WorkspaceError as exc:
            raise st.StateError(str(exc)) from exc
        arts.append({"path": rel, "content": (text or "")[:ARTIFACT_CHAR_LIMIT],
                     "missing": text is None})
    ctx = {
        "run_id": run_id, "agent": agent, "created_at": st.now(),
        "invocation_id": None, "goal_version": None,
        "prompt_file": f".github/agents/{agent}.agent.md",
        "header": {"task": task.strip(), "skills": [_load_skill(s) for s in skills or []],
                   "artifacts": arts},
        "entries": [], "trimmed_entries": 0, "budget_tokens": BUDGET_TOKENS,
    }
    _fit(ctx)
    path = _path(run_id, agent)

    def prepare(state: dict):
        inv = ho.open_handoff(state, agent)  # raises if the hand-off is not allowed
        ctx["invocation_id"], ctx["goal_version"] = inv["id"], inv["goal_version"]
        st.atomic_write_json(path, ctx)

    st._mutate(run_id, prepare)
    return view(ctx)


def _size(ctx: dict) -> int:
    return estimate_tokens(ctx["header"]) + sum(estimate_tokens(e) for e in ctx["entries"])


def _fit(ctx: dict) -> None:
    budget = ctx["budget_tokens"]
    while _size(ctx) > budget and len(ctx["entries"]) > 1:
        ctx["entries"].pop(0)
        ctx["trimmed_entries"] += 1
    if _size(ctx) > budget:
        raise ContextBudgetError(
            f"essential context (~{_size(ctx)} tokens) exceeds budget {budget}. "
            "Select fewer or smaller artifacts/skills, or raise HARNESS_CONTEXT_TOKENS.")


def append_entry(run_id: str, agent: str, role: str, content: str) -> dict:
    path = _path(run_id, agent)
    with st._file_lock(run_id):
        if not path.exists():
            raise st.StateError(f"no context for {agent}; call context_init first")
        ctx = json.loads(path.read_text(encoding="utf-8"))
        ctx["entries"].append({"ts": st.now(), "role": role, "content": content})
        _fit(ctx)
        st.atomic_write_json(path, ctx)
    return view(ctx)


def get_context(run_id: str, agent: str) -> dict:
    path = _path(run_id, agent)
    if not path.exists():
        raise st.StateError(f"no context for {agent}; the orchestrator must call context_init first")
    return view(json.loads(path.read_text(encoding="utf-8")))


def view(ctx: dict) -> dict:
    return dict(ctx, estimated_tokens=_size(ctx))
