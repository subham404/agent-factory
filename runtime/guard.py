"""Policy behind Copilot's preToolUse hook (.github/hooks/harness_guard.py).

Harness agents read, search and write files with Copilot's built-in tools. This module
decides, before each tool call, whether the call stays inside the rules that the old
ws_read_file / ws_list_files / ws_write_file MCP tools enforced:

- reads, listings and searches: only inside the current run's folder,
  workspace/runs/<run_id>/ (no other runs, no harness code, no runs/ state);
- writes: inside that folder, only where WRITE_POLICY allows the agent
  (runtime/workspace.py), and only while the agent's hand-off is live; a stale hand-off
  is refused with the same "CANCELLED: ..." message the MCP server uses;
- the built-in terminal is refused; commands go through ws_run_command (Docker);
- any other tool that is not known to be harmless is refused (fail closed).

Scope: a repo-wide hook (.github/hooks/harness_guard.json) fires for every tool call
but enforces only when the payload names a harness agent (agentType / agent_type, sent
for subagents: the five workers). The orchestrator, selected directly and so not named
in its payload, has an agent-scoped hook in its frontmatter (--agent orchestrator).
Default chat and other agents are allowed straight away, so they keep full access.

Which agent is calling: the agent named in the hook payload (agent_type, agentName, ...)
if it is a harness agent, else the --agent of the hook that fired. A hook fired from the
orchestrator's scope while exactly one worker hand-off is open is the worker's call: the
orchestrator is blocked while its subagent runs, and its own hook may fire for the
subagent's tool calls.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import handoff as ho
from . import state as st
from . import workspace as ws

HARNESS_AGENTS = st.DELEGATED_AGENTS | {"orchestrator"}


def _key(name: str) -> str:
    n = (name or "").lower()
    for prefix in ("copilot_", "vscode_"):
        if n.startswith(prefix):
            n = n[len(prefix):]
    return re.sub(r"[^a-z0-9]", "", n)


# Tool names as they may appear in hook payloads, squashed by _key(): VS Code internal
# names (read_file, create_file, ...), tool-picker names (readFile, editFiles, ...) and
# Claude-style aliases used by the PascalCase PreToolUse event (Read, Write, Edit, ...).
READ_TOOLS = {"readfile", "read", "view"}
LIST_TOOLS = {"listdir", "listdirectory", "ls"}
GLOB_TOOLS = {"filesearch", "glob"}
GREP_TOOLS = {"grepsearch", "textsearch", "grep"}
WRITE_TOOLS = {"createfile", "write", "create", "editfile", "editfiles", "edit", "multiedit",
               "replacestringinfile", "multireplacestringinfile", "inserteditintofile",
               "strreplaceeditor", "strreplacebasededittool", "applypatch"}
MKDIR_TOOLS = {"createdirectory"}
TERMINAL_TOOLS = {"runinterminal", "bash", "powershell", "shell", "getterminaloutput",
                  "terminallastcommand", "terminalselection", "runtask", "createandruntask",
                  "runcommands", "execute"}
HARNESS_MCP_TOOLS = {"runstart", "rungetstate", "runupdatestate", "contextinit", "contextget",
                     "contextappend", "interruptrequest", "goalupdate", "handoffcancel",
                     "runresume", "wsruncommand"}
PASS_TOOLS = {"runsubagent", "task", "agent", "managetodolist", "todowrite", "think"}

PATH_KEYS = {"filePath", "file_path", "path", "dirPath", "dir_path", "directory",
             "notebook_path", "uri"}
PATCH_FILE_RE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File:\s*(.+?)\s*$|^\*\*\* Move to:\s*(.+?)\s*$",
                           re.MULTILINE)
GLOB_CHARS = re.compile(r"[*?\[{]")


class Denied(Exception):
    pass


# ------------------------------------------------------------------ payload
def parse_payload(payload: dict) -> tuple[str, dict, Path, str | None]:
    """(tool name, tool args, cwd, agent name if the payload names one)."""
    name = payload.get("tool_name") or payload.get("toolName") or ""
    args = payload.get("tool_input", payload.get("toolArgs"))
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except ValueError:
            args = {"_raw": args}
        if isinstance(args, str):
            args = {"_raw": args}
    if not isinstance(args, dict):
        args = {}
    cwd = Path(payload.get("cwd") or st.ROOT)
    agent = None
    for k in ("agent_type", "agentType", "agent_name", "agentName", "agent"):
        v = payload.get(k)
        if isinstance(v, str) and v.strip().lower() in HARNESS_AGENTS:
            agent = v.strip().lower()
            break
    return name, args, cwd, agent


def _open_handoffs(state: dict) -> list[dict]:
    return [i for i in state.get("agent_invocations", []) if i.get("status") == "open"]


def identify(hook_agent: str, payload_agent: str | None) -> tuple[str, str | None, dict | None]:
    """(agent, run_id, state). Agent "?" means several worker hand-offs are open while
    the orchestrator's hook fired, so the writing agent is unknown."""
    rid = st.current_run_id()
    state = None
    if rid:
        try:
            state = st.load(rid)
        except st.StateError:
            state = None
    if payload_agent:
        return payload_agent, rid, state
    if hook_agent == "orchestrator" and state is not None:
        agents = {i["agent"] for i in _open_handoffs(state)}
        if len(agents) == 1:
            return agents.pop(), rid, state
        if len(agents) > 1:
            return "?", rid, state
    return hook_agent, rid, state


# -------------------------------------------------------------------- paths
def _to_path(value: str, cwd: Path) -> Path:
    v = value.strip()
    if v.lower().startswith("file:"):
        u = urlparse(v)
        v = unquote(u.path)
        if re.match(r"^/[A-Za-z]:", v):  # file:///c:/... on Windows
            v = v[1:]
    p = Path(v)
    return p if p.is_absolute() else cwd / p


def _collect_paths(obj, out: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in PATH_KEYS and isinstance(v, str) and v.strip():
                out.append(v)
            elif isinstance(v, (dict, list)):
                _collect_paths(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_paths(v, out)


def _patch_paths(args: dict) -> list[str]:
    text = next((v for k, v in args.items() if k in ("input", "patch", "_raw") and isinstance(v, str)), "")
    return [a or b for a, b in PATCH_FILE_RE.findall(text)]


def _hint(rid: str) -> str:
    return (f"Harness agents may only use files under workspace/runs/{rid}/ "
            f"(for example workspace/runs/{rid}/docs/requirements.md).")


def _inside(rid: str, value: str, cwd: Path) -> str:
    """Run-relative path of `value`, or Denied if it is outside the run folder."""
    try:
        return ws.relative_to_run(rid, _to_path(value, cwd))
    except ws.WorkspaceError as exc:
        raise Denied(f"{exc}. {_hint(rid)}") from exc


def _scoped_glob(rid: str, pattern: str | None, cwd: Path, what: str) -> None:
    """A search glob must start with a fixed folder inside the run folder."""
    if not pattern or not pattern.strip():
        raise Denied(f"{what} must be limited to the run folder. {_hint(rid)}")
    pat = pattern.strip().replace("\\", "/")
    if ".." in pat.split("/"):
        raise Denied(f"'..' is not allowed in {what}")
    m = GLOB_CHARS.search(pat)
    fixed = pat[:m.start()] if m else pat
    fixed = fixed[:fixed.rfind("/") + 1] if m else fixed
    if not fixed.strip("/"):
        raise Denied(f"{what} '{pattern}' is not limited to the run folder. {_hint(rid)}")
    _inside(rid, fixed, cwd)


def _relative_pattern(pattern, what: str) -> None:
    """A pattern applied under an already-checked folder must not climb out of it."""
    pat = str(pattern or "").strip().replace("\\", "/")
    if pat.startswith("/") or re.match(r"^[A-Za-z]:", pat) or ".." in pat.split("/"):
        raise Denied(f"{what} must be relative and must not contain '..': {pattern}")


def _dir_allowed(agent: str, rel: str) -> bool:
    if rel == ".":
        return False
    d = rel.rstrip("/") + "/"
    return any(a.startswith(d) or (a.endswith("/") and d.startswith(a))
               for a in ws.WRITE_POLICY.get(agent, []))


def _check_live(agent: str, state: dict | None) -> None:
    if state is None:
        raise Denied("no current run; the orchestrator must call run_start first")
    inv = next((i for i in reversed(state.get("agent_invocations", []))
                if i.get("agent") == agent and i.get("status") == "open"), None)
    if inv is None:
        raise Denied(f"{ho.CANCELLED}: {agent} has no open hand-off. Stop now, write nothing "
                     "more and return status cancelled.")
    reason = ho.stale_reason(state, inv)
    if reason:
        raise Denied(f"{ho.CANCELLED}: {reason}. Stop now, write nothing more and return "
                     "status cancelled.")


# ------------------------------------------------------------------ decision
def check(agent: str, rid: str | None, state: dict | None, tool: str, args: dict,
          cwd: Path) -> None:
    """Raise Denied if a harness `agent` may not make this tool call."""
    k = _key(tool)
    if k in PASS_TOOLS or k in HARNESS_MCP_TOOLS or "harness" in tool.lower():
        return
    if k in TERMINAL_TOOLS:
        raise Denied("the built-in terminal is not available to harness agents; "
                     "use ws_run_command (runs in Docker inside the run folder)")
    if not rid:
        raise Denied("no current run; the orchestrator must call run_start first")

    if k in READ_TOOLS or k in LIST_TOOLS:
        paths = []
        _collect_paths(args, paths)
        if not paths:
            raise Denied(f"{tool}: no path given. {_hint(rid)}")
        for p in paths:
            _inside(rid, p, cwd)
        return
    if k in GLOB_TOOLS:
        if "query" in args:                          # VS Code file_search(query)
            _scoped_glob(rid, args.get("query"), cwd, "the file search query")
        elif args.get("path"):                       # Claude/Copilot CLI glob(pattern, path)
            _inside(rid, args["path"], cwd)
            _relative_pattern(args.get("pattern"), "the search pattern")
        else:                                        # glob(pattern), path defaults to cwd
            _scoped_glob(rid, args.get("pattern"), cwd,
                         "the search pattern (or pass path inside the run folder)")
        return
    if k in GREP_TOOLS:
        if args.get("path"):                         # Claude/Copilot CLI grep(pattern, path, glob)
            _inside(rid, args["path"], cwd)
            _relative_pattern(args.get("glob"), "the search glob")
        elif "includePattern" in args:               # VS Code grep_search(includePattern)
            _scoped_glob(rid, args.get("includePattern"), cwd, "the search includePattern")
        else:                                        # grep(pattern, glob), path defaults to cwd
            _scoped_glob(rid, args.get("glob"), cwd,
                         "the search glob (or pass path inside the run folder)")
        return
    if k in WRITE_TOOLS or k in MKDIR_TOOLS:
        if agent not in ws.WRITE_POLICY:
            raise Denied(f"agent '{agent}' may not write files")
        paths = []
        _collect_paths(args, paths)
        if k == "applypatch":
            paths += _patch_paths(args)
        if not paths:
            raise Denied(f"{tool}: could not find the file path to check. {_hint(rid)}")
        for p in paths:
            rel = _inside(rid, p, cwd)
            if k in MKDIR_TOOLS:
                if not _dir_allowed(agent, rel):
                    raise Denied(f"agent '{agent}' may only write under {ws.WRITE_POLICY[agent]}")
            else:
                try:
                    ws.check_write(agent, rel)
                except ws.WorkspaceError as exc:
                    raise Denied(str(exc)) from exc
        _check_live(agent, state)
        return
    raise Denied(f"tool '{tool}' is not allowed for harness agents (the harness guard only "
                 "allows file read, list, search and edit tools it can check)")


def decide(payload: dict, hook_agent: str) -> tuple[bool, str, dict]:
    """(allowed, reason, log record) for a tool call of the harness agent whose
    agent-scoped hook fired (`hook_agent`, from --agent)."""
    tool, args, cwd, payload_agent = parse_payload(payload)
    hook_agent = (hook_agent or "").strip().lower()
    if hook_agent not in HARNESS_AGENTS:
        return False, (f"hook misconfigured: --agent must be one of {sorted(HARNESS_AGENTS)}, "
                       f"got {hook_agent!r}"), {"ts": st.now(), "agent": hook_agent, "tool": tool,
                                                "decision": "deny", "reason": "bad --agent",
                                                "args_keys": sorted(args)}
    agent, rid, state = identify(hook_agent, payload_agent)
    try:
        if agent == "?":
            # several open hand-offs: allow only reads inside the run, refuse writes
            if _key(tool) in WRITE_TOOLS | MKDIR_TOOLS:
                raise Denied("several hand-offs are open, so the writing agent is unknown; "
                             "the orchestrator must cancel stale hand-offs with handoff_cancel")
            check("reviewer", rid, state, tool, args, cwd)
        else:
            check(agent, rid, state, tool, args, cwd)
        allowed, reason = True, ""
    except Denied as exc:
        allowed, reason = False, str(exc)
    record = {"ts": st.now(), "agent": agent, "hook_agent": hook_agent, "tool": tool,
              "decision": "allow" if allowed else "deny", "reason": reason,
              "args_keys": sorted(args)}
    return allowed, reason, record


def log_decision(record: dict) -> None:
    """Append to runs/<run_id>/guard_log.jsonl (best effort). Shows the real tool names."""
    rid = st.current_run_id()
    if not rid:
        return
    try:
        with open(st.run_dir(rid) / "guard_log.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass
