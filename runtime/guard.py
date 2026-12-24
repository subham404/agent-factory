"""Policy behind the Copilot PreToolUse hook (.github/hooks/harness_guard.py).

Factory agents read, search and write files with Copilot's built-in tools. Before each
of their tool calls, this module decides whether the call stays inside the rules:

- workers (ba, architect, developer, tester, reviewer): read, list and search only in
  the run they are delegated to (plus read-only access to skills/); write only their own
  paths (WRITE_POLICY), never .factory/;
- orchestrator: read, list and search anywhere under workspace/runs/; write only a run's
  .factory/ (not commands.log or guard_log.jsonl, which code writes); create run folders;
- a run's src/ is read only by developer, tester and reviewer (READ_EXCLUDE): the
  orchestrator, ba and architect may not read, list or search it, and their searches
  must not cover a folder that contains it (a run folder or workspace/runs/ itself);
- harness/run_command is for the developer and tester only (the reviewer reads the test
  results in their reports); the built-in terminal is refused for everyone;
  browser tools on the host (Playwright MCP) are refused for every agent, since browser
  tests run in the container; any other unknown tool is refused.

Which run and which worker: every run's .factory/state.json is one JSON object kept by
the orchestrator. Its agent_invocations entry with status "running" (in the older
array-of-snapshots format: the last snapshot's "active_agent") names the worker the
orchestrator has delegated to (opened just before runSubagent, closed right after it
returns). A worker's calls belong to the run where it is the active agent;
with no such run, it has no delegation and is refused.

Which agent is calling: the agent named in the hook payload (agent_type, agentName, ...)
if it is a factory agent, else the --agent of the agent-scoped hook that fired. When the
orchestrator's hook fires, a call is treated as a worker's if it touches a run where that
worker is the active agent (Copilot may run the parent's hooks for a
subagent's calls); calls into other runs stay the orchestrator's, so a stale active_agent
in an old run never blocks a new one. The one exception: a write to the worker's run's
.factory/state.json is allowed, so the orchestrator can clear active_agent when the
worker returns.

The hook is declared only in the frontmatter of the six agents in .github/agents/, so
default chat and other agents never run it.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

from runtime import sandbox

WORKERS = ("ba", "architect", "developer", "tester", "reviewer")
AGENTS = set(WORKERS) | {"orchestrator"}

# Run-relative write paths per agent: "x/" means the folder and everything under it.
WRITE_POLICY = {
    "orchestrator": [".factory/"],
    "ba": ["docs/spec.md"],
    "architect": ["docs/design.md"],
    "developer": ["src/", "tests/"],
    "tester": ["tests/acceptance/"],
    "reviewer": [],
}
WRITE_EXCLUDE = {
    "orchestrator": [".factory/commands.log", ".factory/guard_log.jsonl"],
    "developer": ["tests/acceptance/"],
}
# Run-relative paths an agent may not read, list or search, though they are inside its
# read folders. "x/" means the folder and everything under it.
READ_EXCLUDE = {
    "orchestrator": ["src/"],
    "ba": ["src/"],
    "architect": ["src/"],
}
STATE_FILE = ".factory/state.json"
GUARD_LOG = ".factory/guard_log.jsonl"


def _key(name: str) -> str:
    n = (name or "").lower()
    n = n.rsplit("/", 1)[-1]          # tool-picker names: edit/createFile -> createfile
    for prefix in ("copilot_", "vscode_"):
        if n.startswith(prefix):
            n = n[len(prefix):]
    return re.sub(r"[^a-z0-9]", "", n)


# Tool names as they may appear in hook payloads, squashed by _key(): VS Code internal
# names (read_file, create_file, ...), tool-picker names (readFile, editFiles, ...) and
# Claude-style aliases (Read, Write, Edit, ...).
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
NOW_TOOL = "now"              # harness/now
COMMAND_TOOL = "runcommand"   # harness/run_command; note: "runcommands" is the terminal
COMMAND_AGENTS = ("developer", "tester")   # the only agents that run commands
PASS_TOOLS = {"runsubagent", "task", "agent", "managetodolist", "todowrite", "think"}

PATH_KEYS = {"filePath", "file_path", "path", "dirPath", "dir_path", "directory",
             "notebook_path", "uri"}
# File headers of an apply_patch body. Normally "*** Add File: <path>", but accept one to
# three asterisks so a model's slightly malformed patch is still checked, not waved through.
PATCH_FILE_RE = re.compile(r"^\s*\*{1,3}\s*(?:Add|Update|Delete) File:\s*(.+?)\s*$"
                           r"|^\s*\*{1,3}\s*Move to:\s*(.+?)\s*$", re.MULTILINE)
GLOB_CHARS = re.compile(r"[*?\[{]")


class Denied(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def runs_dir() -> Path:
    return sandbox.RUNS.resolve()


def skills_dir() -> Path:
    return (sandbox.ROOT / "skills").resolve()


# --------------------------------------------------------------- run state
def last_snapshot(run_id: str) -> dict | None:
    """The current state of a run, or None if unreadable: the state.json object, or the
    last element of the older array-of-snapshots format."""
    try:
        data = json.loads((runs_dir() / run_id / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        return data
    if isinstance(data, list) and data and isinstance(data[-1], dict):
        return data[-1]
    return None


def active_agent(state: dict | None) -> str | None:
    """The worker delegated to and not yet returned: the latest agent_invocations entry
    with status "running" (older format: the snapshot's active_agent)."""
    if not state:
        return None
    invocations = state.get("agent_invocations")
    if isinstance(invocations, list):
        running = [inv.get("agent") for inv in invocations
                   if isinstance(inv, dict) and inv.get("status") == "running"]
        return running[-1] if running else None
    return state.get("active_agent")


def active_runs() -> list[tuple[str, str]]:
    """(run_id, active worker) for every run whose last snapshot names an active worker."""
    root = runs_dir()
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if d.is_dir() and sandbox.RUN_ID_RE.fullmatch(d.name):
            agent = active_agent(last_snapshot(d.name))
            if agent in WORKERS:
                out.append((d.name, agent))
    return out


# ------------------------------------------------------------------ payload
def parse_payload(payload: dict) -> tuple[str, dict, Path, str | None]:
    """(tool name, tool args, cwd, agent name if the payload names a factory agent)."""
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
    cwd = Path(payload.get("cwd") or sandbox.ROOT)
    agent = None
    for k in ("agent_type", "agentType", "agent_name", "agentName", "agent"):
        v = payload.get(k)
        if isinstance(v, str) and v.strip().lower() in AGENTS:
            agent = v.strip().lower()
            break
    return name, args, cwd, agent


def identify(hook_agent: str, payload_agent: str | None,
             touched: set[str] | None = None) -> tuple[str, str | None, bool]:
    """(agent, run_id, via_orchestrator).

    touched: the run ids the call's paths point into. When the orchestrator's hook fires,
    the call counts as a worker's only if it touches a run where that worker is active;
    a call into any other run (or none) is the orchestrator's own. So a stale
    active_agent left in an old run never blocks the orchestrator in a new one.
    agent "?" means the call touches several runs that each have an active worker.
    run_id is the worker's delegated run (None for the orchestrator, or for a worker
    with no delegation). via_orchestrator: a worker's call seen by the orchestrator's hook.
    """
    actives = active_runs()
    if payload_agent:
        agent, via = payload_agent, False
    elif hook_agent == "orchestrator" and actives:
        hits = [(rid, a) for rid, a in actives if rid in (touched or set())]
        if len(hits) > 1:
            return "?", None, True
        if not hits:
            return "orchestrator", None, False
        rid, agent = hits[0]
        return agent, rid, True
    else:
        agent, via = hook_agent, False
    if agent == "orchestrator":
        return agent, None, via
    runs = [rid for rid, a in actives if a == agent]
    if len(runs) > 1:
        raise Denied(f"{agent} is the active agent in several runs ({', '.join(runs)}); "
                     "the orchestrator must clear active_agent in the stale ones")
    return agent, (runs[0] if runs else None), via


# -------------------------------------------------------------------- paths
def _to_path(value: str, cwd: Path) -> Path:
    v = value.strip()
    if v.lower().startswith("file:"):
        v = unquote(urlparse(v).path)
        if re.match(r"^/[A-Za-z]:", v):  # file:///c:/... on Windows
            v = v[1:]
    p = Path(v)
    return (p if p.is_absolute() else cwd / p).resolve()


def _rel(base: Path, target: Path) -> str | None:
    """Posix path of target relative to base, or None if outside (after resolving)."""
    if target == base:
        return "."
    if base in target.parents:
        return target.relative_to(base).as_posix()
    return None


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


def _paths(args: dict, tool_key: str) -> list[str]:
    out: list[str] = []
    _collect_paths(args, out)
    raw = args.get("_raw")
    raw_lines = raw.strip().splitlines() if isinstance(raw, str) else []
    raw_edit_patch = (tool_key == "edit" and set(args) == {"_raw"}
                      and len(raw_lines) >= 2 and raw_lines[0] == "*** Begin Patch"
                      and raw_lines[-1] == "*** End Patch")
    if tool_key == "applypatch" or raw_edit_patch:
        # the patch body may sit under any argument name (input, patch, patchText, ...)
        for text in _strings(args):
            out += [a or b for a, b in PATCH_FILE_RE.findall(text)]
    return out


def _strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _strings(v)]
    return []


def _run_of(path: Path) -> str | None:
    """The run id a resolved path belongs to, if it is inside a run folder."""
    rel = _rel(runs_dir(), path)
    if rel and rel != ".":
        first = rel.split("/")[0]
        if sandbox.RUN_ID_RE.fullmatch(first):
            return first
    return None


def _touched_runs(tool: str, args: dict, cwd: Path) -> set[str]:
    """Run ids that the call's paths (and search patterns' fixed folders) point into."""
    values = _paths(args, _key(tool))
    for k in ("query", "includePattern"):
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            pat = v.strip().replace("\\", "/")
            m = GLOB_CHARS.search(pat)
            values.append(pat[:m.start()] if m else pat)
    runs = set()
    for v in values:
        try:
            run = _run_of(_to_path(v, cwd))
        except (OSError, ValueError):
            continue
        if run:
            runs.add(run)
    return runs


def _read_bases(agent: str, rid: str | None) -> list[Path]:
    if agent == "orchestrator":
        return [runs_dir()]
    return [runs_dir() / rid, skills_dir()]


def _hint(agent: str, rid: str | None) -> str:
    if agent == "orchestrator":
        return "The orchestrator may only use files under workspace/runs/."
    return (f"{agent} may only use files under workspace/runs/{rid}/ "
            f"(for example workspace/runs/{rid}/docs/spec.md) and read skills/.")


def _check_read(agent: str, rid: str | None, value: str, cwd: Path) -> None:
    target = _to_path(value, cwd)
    if not any(_rel(b, target) is not None for b in _read_bases(agent, rid)):
        raise Denied(f"path is outside your allowed folders: {value}. {_hint(agent, rid)}")
    excluded = READ_EXCLUDE.get(agent)
    run = _run_of(target)
    if excluded and run:
        rel = _rel(runs_dir() / run, target)
        d = rel.rstrip("/") + "/"
        if any(d.startswith(x) if x.endswith("/") else rel == x for x in excluded):
            raise Denied(f"{agent} may not read {excluded} (only developer, tester and "
                         f"reviewer read the code): {value}")


def _check_search_base(agent: str, base: Path, what: str) -> None:
    """A search by an agent with READ_EXCLUDE must not start above an excluded folder,
    or its results would include it: deny a search base that is workspace/runs/ (or
    above it), a run folder itself, or a folder that contains an excluded path."""
    excluded = READ_EXCLUDE.get(agent)
    if not excluded:
        return
    runs = runs_dir()
    run = _run_of(base)
    if run is None:
        reaches = base == runs or base in runs.parents
    else:
        rel = _rel(runs / run, base)
        d = "" if rel == "." else rel.rstrip("/") + "/"
        reaches = any(x.startswith(d) for x in excluded)
    if reaches:
        raise Denied(f"{what} would also search {excluded}, which {agent} may not read; "
                     f"search a narrower folder (for example workspace/runs/<run-id>/docs/) "
                     f"or read files by exact path")


def _fixed_prefix(pattern: str) -> str:
    """The folder part of a glob before its first wildcard ('' if it starts with one)."""
    pat = pattern.strip().replace("\\", "/")
    m = GLOB_CHARS.search(pat)
    if not m:
        return pat
    head = pat[:m.start()]
    return head[:head.rfind("/") + 1]


def _scoped_glob(agent: str, rid: str | None, pattern, cwd: Path, what: str) -> None:
    """A search glob must start with a fixed folder inside an allowed folder."""
    if not isinstance(pattern, str) or not pattern.strip():
        raise Denied(f"{what} must be limited to your folder. {_hint(agent, rid)}")
    pat = pattern.strip().replace("\\", "/")
    if ".." in pat.split("/"):
        raise Denied(f"'..' is not allowed in {what}")
    m = GLOB_CHARS.search(pat)
    fixed = pat[:m.start()] if m else pat
    fixed = fixed[:fixed.rfind("/") + 1] if m else fixed
    if not fixed.strip("/"):
        raise Denied(f"{what} '{pattern}' is not limited to your folder. {_hint(agent, rid)}")
    _check_read(agent, rid, fixed, cwd)
    _check_search_base(agent, _to_path(fixed, cwd), what)


def _relative_pattern(pattern, what: str) -> None:
    """A pattern applied under an already-checked folder must not climb out of it."""
    pat = str(pattern or "").strip().replace("\\", "/")
    if pat.startswith("/") or re.match(r"^[A-Za-z]:", pat) or ".." in pat.split("/"):
        raise Denied(f"{what} must be relative and must not contain '..': {pattern}")


def _allowed_file(agent: str, rel: str) -> bool:
    def hit(prefixes):
        return any(rel == p or (p.endswith("/") and rel.startswith(p)) for p in prefixes)
    return hit(WRITE_POLICY.get(agent, [])) and not hit(WRITE_EXCLUDE.get(agent, []))


def _allowed_dir(agent: str, rel: str) -> bool:
    """A folder may be created if it is on the way to, or inside, an allowed path."""
    if rel == ".":
        return agent == "orchestrator"   # the run folder itself
    d = rel.rstrip("/") + "/"
    if any(d.startswith(x) for x in WRITE_EXCLUDE.get(agent, []) if x.endswith("/")):
        return False
    return any(a.startswith(d) or (a.endswith("/") and d.startswith(a))
               for a in WRITE_POLICY.get(agent, []))


def _check_write(agent: str, rid: str | None, value: str, cwd: Path, mkdir: bool) -> str:
    """Raise unless agent may write this path. Returns the run-relative path."""
    target = _to_path(value, cwd)
    if agent == "orchestrator":
        if mkdir and target in (runs_dir(), runs_dir().parent):
            return "."   # workspace/ or workspace/runs/ on a fresh checkout
        run = _run_of(target)
        if not run:
            raise Denied(f"the orchestrator may only write inside workspace/runs/<run-id>/.factory/ "
                         f"(run ids look like 003-todo-cli): {value}")
        base = runs_dir() / run
    else:
        base = runs_dir() / rid
    rel = _rel(base, target)
    if rel is None:
        raise Denied(f"path is outside your run folder: {value}. {_hint(agent, rid)}")
    ok = _allowed_dir(agent, rel) if mkdir else _allowed_file(agent, rel)
    if not ok:
        allowed = WRITE_POLICY.get(agent) or ["nothing"]
        excluded = WRITE_EXCLUDE.get(agent)
        raise Denied(f"{agent} may only write {allowed}"
                     + (f" except {excluded}" if excluded else "") + f": {value}")
    return rel


# ------------------------------------------------------------------ decision
def check(agent: str, rid: str | None, tool: str, args: dict, cwd: Path,
          via_orchestrator: bool = False) -> None:
    """Raise Denied if a factory `agent` may not make this tool call."""
    k = _key(tool)
    low = tool.lower()
    if k in PASS_TOOLS:
        return
    if k == NOW_TOOL or ("harness" in low and k.endswith("harness" + NOW_TOOL)):
        return   # harness/now: the current UTC time, for state.json timestamps
    if "harness" in low or k == COMMAND_TOOL:
        if agent in COMMAND_AGENTS:
            return
        raise Denied(f"{agent} may not run commands: only {', '.join(COMMAND_AGENTS)} use "
                     "harness/run_command (the reviewer reads the test results in the "
                     "developer's and tester's reports)")
    if "playwright" in low or k.startswith("browser"):
        raise Denied("browser tools on the host are not used: write Playwright tests and run "
                     "them in the container with harness/run_command")
    if k in TERMINAL_TOOLS:
        raise Denied("the built-in terminal is not available to factory agents; "
                     "use harness/run_command (runs in Podman inside the run folder)")
    if agent != "orchestrator" and not rid:
        raise Denied(f"{agent} has no active delegation: no run's .factory/state.json "
                     f"has a running agent_invocations entry for it. Stop and return "
                     f"STATUS: blocked.")

    if k in READ_TOOLS or k in LIST_TOOLS:
        paths = _paths(args, k)
        if not paths:
            raise Denied(f"{tool}: no path given. {_hint(agent, rid)}")
        for p in paths:
            _check_read(agent, rid, p, cwd)
        return
    if k in GLOB_TOOLS:
        if "query" not in args:                      # Claude-style Glob(path, pattern)
            if not args.get("path"):
                raise Denied(f"the search path must be inside your folder. {_hint(agent, rid)}")
            _check_read(agent, rid, args["path"], cwd)
            _relative_pattern(args.get("pattern"), "the search pattern")
            _check_search_base(agent, _to_path(args["path"], cwd) / _fixed_prefix(
                str(args.get("pattern") or "")), "the search")
        else:                                        # VS Code file_search(query)
            _scoped_glob(agent, rid, args.get("query"), cwd, "the file search query")
        return
    if k in GREP_TOOLS:
        if args.get("path"):                         # Claude-style Grep(path, glob)
            _check_read(agent, rid, args["path"], cwd)
            _relative_pattern(args.get("glob"), "the search glob")
            _check_search_base(agent, _to_path(args["path"], cwd) / _fixed_prefix(
                str(args.get("glob") or "")), "the search")
        else:                                        # VS Code grep_search(includePattern)
            _scoped_glob(agent, rid, args.get("includePattern"), cwd,
                         "the search includePattern")
        return
    if k in WRITE_TOOLS or k in MKDIR_TOOLS:
        paths = _paths(args, k)
        if not paths:
            raise Denied(f"{tool}: could not find the file path to check. {_hint(agent, rid)}")
        state_file = (runs_dir() / rid / STATE_FILE).resolve() if rid else None
        if (via_orchestrator and k in WRITE_TOOLS
                and {_to_path(x, cwd) for x in paths} == {state_file}):
            return   # the orchestrator clearing active_agent after runSubagent returns
        for p in paths:
            _check_write(agent, rid, p, cwd, mkdir=k in MKDIR_TOOLS)
        return
    raise Denied(f"tool '{tool}' is not allowed for factory agents (the guard only allows "
                 "file read, list, search and edit tools it can check, and "
                 "harness/run_command)")


def decide(payload: dict, hook_agent: str) -> tuple[bool, str, dict]:
    """(allowed, reason, log record) for a tool call of the factory agent whose
    agent-scoped hook fired (`hook_agent`, from --agent)."""
    tool, args, cwd, payload_agent = parse_payload(payload)
    hook_agent = (hook_agent or "").strip().lower()
    record = {"ts": now(), "agent": hook_agent, "hook_agent": hook_agent, "run_id": None,
              "tool": tool, "decision": "deny", "reason": "", "args_keys": sorted(args)}
    if hook_agent not in AGENTS:
        record["reason"] = (f"hook misconfigured: --agent must be one of {sorted(AGENTS)}, "
                            f"got {hook_agent!r}")
        return False, record["reason"], record
    try:
        agent, rid, via = identify(hook_agent, payload_agent, _touched_runs(tool, args, cwd))
        record.update(agent=agent, run_id=rid)
        if agent == "?":
            # several workers active: allow only reads inside the active runs, no writes
            if _key(tool) in WRITE_TOOLS | MKDIR_TOOLS:
                raise Denied("several runs have an active worker, so the writing agent is "
                             "unknown; clear active_agent in the stale runs' state.json")
            check("orchestrator", None, tool, args, cwd)
        else:
            check(agent, rid, tool, args, cwd, via)
        allowed, reason = True, ""
    except Denied as exc:
        allowed, reason = False, str(exc)
    if record["run_id"] is None:   # orchestrator: log to the run its paths point into
        for p in _paths(args, _key(tool)):
            run = _run_of(_to_path(p, cwd))
            if run:
                record["run_id"] = run
                break
    record.update(decision="allow" if allowed else "deny", reason=reason)
    return allowed, reason, record


def log_decision(record: dict) -> None:
    """Append to workspace/runs/<run_id>/.factory/guard_log.jsonl (best effort).
    Calls that cannot be tied to a run with a .factory/ folder (for example while the
    orchestrator is still creating the run) go to workspace/guard_log.jsonl instead."""
    rid = record.get("run_id")
    factory = runs_dir() / rid / ".factory" if rid else None
    target = (factory / "guard_log.jsonl" if factory and factory.is_dir()
              else runs_dir().parent / "guard_log.jsonl")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass
