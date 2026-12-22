# Copilot Harness

Use GitHub Copilot Chat in IntelliJ as the agent harness, with only your own tools, agents and skills. Copilot is the model; this repo supplies the tools (MCP server), run state, per-agent context, run gates and interrupt/goal-update support.

```
IntelliJ Copilot Chat -> orchestrator agent -> ba / architect / developer / reviewer / tester
                              |  (runSubagent)
                              v
                  MCP server "harness" (mcp_server.py)
                              v
        runtime/state.py   runtime/context.py   runtime/workspace.py
        runs/<id>/state.json, run_log.md, context/<agent>.json     workspace/runs/<id>/
```

## Setup

1. `pip install -r requirements.txt` (Python 3.10+).
2. Docker is needed only for `ws_run_command`. Build the sandbox image (Python slim + Node/npx + headless Chromium): `docker build -t harness-runner:latest docker/`. The MCP configs set `HARNESS_DOCKER_IMAGE` to it; without that variable the plain `python:3.12-slim` image is used and browser tests will not run. Container limits can be tuned with `HARNESS_DOCKER_MEMORY`, `HARNESS_DOCKER_PIDS` and `HARNESS_DOCKER_SHM`. On Linux, make `workspace/runs/` writable by UID 65534 (`mkdir -p workspace/runs && chmod -R a+rwX workspace/runs`); new run folders must stay writable too, for example with a default ACL.
3. Open this folder as the project in IntelliJ and update the GitHub Copilot plugin.

## Enable the MCP server in IntelliJ

1. Open Settings > Tools > GitHub Copilot and find the MCP server configuration (Model Context Protocol, Configure).
2. Paste the contents of `mcp.json.example`, replacing `/ABSOLUTE/PATH/TO/` with this folder's absolute path. If the plugin expects a different top-level key (for example `mcpServers`), rename `servers` to match.
3. Restart the MCP server or the chat. In the Copilot Chat tools icon you should see the `harness` tools (`run_start`, `run_get_state`, ...).
4. In the tools list, turn on `runSubagent`. The agent files list the built-in file tools each agent may use (`read/readFile`, `search/listDirectory`, `search/fileSearch`, `search/textSearch`, `edit/editFiles`, `edit/createFile`, `edit/createDirectory`); keep the built-in terminal and web tools off.

## Run a goal

1. Open Copilot Chat, switch to agent mode and pick **orchestrator** from the agent dropdown (agents live in `.github/agents/`; reopen the chat if they are missing).
2. Send: `Build a CLI to-do app with add, list and done commands.`
3. Watch it delegate in order. Follow progress in `runs/<id>/run_log.md` or `python cli.py log`.
4. The run's files (`docs/`, `src/`, `tests/`) are in `workspace/runs/<id>/`. Each run starts with an empty workspace. To build on an earlier run instead, say so in chat ("continue run run-..."), and the orchestrator passes `from_run` to `run_start`, which copies that run's files first; from the CLI use `python cli.py start "goal" --from-run <run_id>`.

## Interrupt and update the goal

Before each delegation, the orchestrator checks the run status with `run_get_state`; if it is `interrupt_requested`, it cancels open hand-offs, changes the status to `paused`, and stops. The orchestrator drives the hand-offs: `context_init` opens one and returns an `invocation_id`, `run_get_state` lists open hand-offs and marks stale ones, and `handoff_cancel` closes them. Workers pass the `invocation_id` on every write, command and log. After an interrupt or goal change, the server refuses a running worker's next write or command with `CANCELLED`; it stops and returns `cancelled`. Reads are not checked, so a cancelled agent may finish a read before it stops. `runtime/state.py` only stores the run; the hand-off rules live in `runtime/handoff.py`.

1. **Interrupt:** stop the chat (Copilot's stop button, Esc in Claude Code), or run `python cli.py interrupt --reason "scope changed"`. The running agent is refused at its next write or command; the orchestrator sees `interrupt_requested` in its next `run_get_state`, cancels open hand-offs, and sets the status to `paused`.
2. **Update goal:** stop the chat if it is running, then tell the orchestrator what changed ("also add a TypeScript file for the browser script"). It calls `goal_update`, which keeps the old goal in `goal_history` and applies the new one at once, then cancels the stale hand-off with `handoff_cancel` (its attempt is given back) and replans from ba and runs every agent again for the new goal. You can also run `python cli.py update-goal "New goal text" --reason "why"`: the running agent is stopped at its next write, and the orchestrator cancels its hand-off and replans at its next `run_get_state`.
3. **Manual approval (optional):** set `"auto_approve_goal_updates": false` in `harness.config.json`. Then a goal change waits in `awaiting_approval` until you run `python cli.py resume --approver yourname` and send "continue" in chat.
4. **Plain resume after an interrupt** (no goal change): `python cli.py resume --approver yourname`, then send "continue" in chat.

## Run gates

The orchestrator ends every run with `shipped`, `blocked` or `shipped_with_waiver`, stored with reason and approver. Both shipping decisions require outcomes from reviewer and tester, plus the agents listed in `harness.config.json` (`shipped_requires`), for the current goal after the latest developer delegation. `shipped` requires the reviewer to report `approved` and the tester to report `passed`; a waiver can accept `changes_needed` and `failed` respectively but needs a reason and an explicitly named human approver. If required agents cannot complete their work, the run must be blocked. A run cannot become `done` without a gate.

Each agent may be delegated at most three times per run, across tasks and goal updates. `max_agent_attempts` can be set to a lower value in `harness.config.json`. Each successful `context_init` reserves an attempt before delegation. A hand-off the orchestrator cancels after a goal change or interrupt gets its attempt back; hand-offs that finish or fail, or that are cancelled for any other reason, keep theirs. The orchestrator must call it immediately before every `runSubagent` call and must not delegate if it fails.

## File access guard (Copilot hook)

Harness agents read, search and write files with Copilot's built-in file tools (read, list, file/text search, edit), only as listed in their agent file. A repo-wide `preToolUse` hook (`.github/hooks/harness_guard.json` -> `.github/hooks/harness_guard.py` -> `runtime/guard.py`) fires for every Copilot tool call but checks only calls whose payload names a harness agent (`agentType`/`agent_type`, which Copilot sends for subagents, so the five workers). The orchestrator is selected directly, so its payload names no agent; it keeps an agent-scoped hook in its frontmatter (`--agent orchestrator`). Default chat and other agents are allowed at once and not logged. The checks: reads and searches must stay inside `workspace/runs/<run_id>/`, writes must also match the agent's path in `WRITE_POLICY` and need a live hand-off, the built-in terminal is refused (use `ws_run_command`), and unknown tools are refused. Decisions are logged to `runs/<run_id>/guard_log.jsonl`.

- Hooks are documented for Copilot in VS Code and the Copilot CLI. Check that your IntelliJ Copilot plugin runs `.github/hooks/` hooks before relying on it there; if it does not, file access is unguarded.
- Hooks are a preview feature in VS Code. The workspace folder must be trusted, and the `chat.useHooks` setting must not be `false`, or the hook does not run and file access is unguarded.
- Workers are only recognised when Copilot puts `agentType`/`agent_type` in the subagent's hook payload. After a first run, check that `runs/<run_id>/guard_log.jsonl` has entries with `"hook_agent": "global"` for the workers; if it has none, your Copilot version does not send the field and worker file access is checked only by the orchestrator's hook, if it fires for subagents.
- The guard takes the calling agent from the hook payload when Copilot names a harness agent there, otherwise from the hook's `--agent`. When the orchestrator's hook fires while one worker hand-off is open, the call is treated as that worker's. If a worker crashed, cancel its hand-off: `python cli.py cancel-handoff --reason "..."`.
- Built-in tool names in hook payloads can change between Copilot versions. Unknown tools are refused; check `runs/<run_id>/guard_log.jsonl` for the names Copilot sends and add them to the sets in `runtime/guard.py`.
- The hook runs `py` on Windows (`powershell` in `harness_guard.json`, `windows:` in the orchestrator's frontmatter) and `python3` elsewhere (`bash` / `command:`).

## Swap in your existing tools

`runtime/workspace.py` holds the per-run folders, the write policy and the Docker command tool. Replace those functions with your own (keep the names), or add new `@tool` functions in `mcp_server.py` and list them in the agent files' `tools`.

## Limits to know

- `AGENTS.md.off` and `copilot-instructions.md.off` are advisory. The tools lists, disabling built-in tools, and Python checks in the MCP server provide safeguards (write paths, attempt limit, gate rules).
- The `agent` argument on `ws_run_command` is self-declared by the calling agent, and the hook guard identifies the agent from the payload or the open hand-off, so the write policy stops mistakes, not a deliberately misbehaving model.
- Delegation and human approval are cooperative: `runSubagent` is controlled by Copilot, not the MCP server, and agent names and approver identities are self-declared. The harness cannot authenticate a caller or prevent a direct `runSubagent` call that skips `context_init`.
- Copilot IDE frontmatter support (`agents:`, `harness/<tool>` names) varies by plugin version. If a tool name is rejected, open the tools picker and use the name it shows.
- No persistent memory exists beyond a run's files.

## Tests

`python -m pytest -q`
