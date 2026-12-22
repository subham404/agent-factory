# AGENTS.md

This repo turns GitHub Copilot Chat into an agent harness. Copilot is the model; the Python runtime in `runtime/` and the MCP server in `mcp_server.py` provide the tools, run state and context.

## When these rules apply

The rules in this file apply ONLY while one of the six harness agents is active: `orchestrator`, `ba`, `architect`, `developer`, `reviewer` or `tester` (from `.github/agents/` in Copilot, `.claude/agents/` in Claude Code).

Default chat, the default Copilot agent, default Claude Code sessions and any other agent are NOT part of the harness:

- Do not call any `harness` MCP tool (`harness/*` in Copilot, `mcp__harness__*` in Claude Code). Do not start, change, interrupt or resume runs, and do not touch `runs/`.
- Use the normal built-in tools (terminal, file edit, search, web) as usual, for example to work on this repo's own code.
- If the user wants a harness run, tell them to switch to the `orchestrator` agent (Copilot agent picker, or `claude --agent orchestrator`).

## Hard rule (harness agents only)

While a harness agent is active, use ONLY the tools, agents and skills defined in this repo:

- Tools: the `harness` MCP tools from `mcp_server.py`, and only those listed in the active agent's `tools`.
- Agents: the six harness agents.
- Skills: `skills/<name>/SKILL.md`, loaded through `context_init`.
  - `python-cli-basics`: conventions for small Python command-line apps.
  - `frontend-basics`: plain HTML, CSS and JavaScript front ends that work offline, with headless Chromium tests (Playwright, `node --test`).

Do not use built-in tools unless the active agent's definition lists them. Workers may use the built-in file read, search and edit tools listed in their agent file, only on paths under `workspace/runs/<run_id>/`. Never use the built-in terminal or web tools; commands go through `ws_run_command`.

## Roles

| Agent | Job | Writes to |
|---|---|---|
| orchestrator | Plans, delegates, decides the gate. Never writes code | nothing |
| ba | User stories and acceptance criteria | `docs/requirements.md` |
| architect | Components, data flow, key decisions | `docs/architecture.md` |
| developer | Implements the design, fixes findings | `src/` |
| reviewer | Read-only review, returns a verdict | nothing |
| tester | Writes and runs tests | `tests/` |

Each run has its own workspace at `workspace/runs/<run_id>/`; agent paths such as `docs/...`, `src/...` and `tests/...` live inside it (with built-in tools, write the full path, for example `workspace/runs/<run_id>/src/app.py`). Harness agents read, search and write files with Copilot's built-in file tools (read, list, file/text search, edit), only as listed in their agent file. A repo-wide `preToolUse` hook (`.github/hooks/harness_guard.json` -> `.github/hooks/harness_guard.py` -> `runtime/guard.py`) fires for every Copilot tool call but checks only calls whose payload names a harness agent (`agentType`/`agent_type`, which Copilot sends for subagents, so the five workers). The orchestrator is selected directly, so its payload names no agent; it keeps an agent-scoped hook in its frontmatter (`--agent orchestrator`). Default chat and other agents are allowed at once and not logged. The checks: reads and searches must stay inside `workspace/runs/<run_id>/`, writes must also match the agent's path in `WRITE_POLICY` and need a live hand-off, the built-in terminal is refused (use `ws_run_command`), and unknown tools are refused. Decisions are logged to `runs/<run_id>/guard_log.jsonl`. The rules are Python (`runtime/workspace.py`, `runtime/guard.py`), not just prompts, and one run cannot read or write another's. A new run starts empty, or from a copy of an earlier run's files with `run_start(from_run=...)`.

## Run loop

1. `run_start` with the goal (or `run_get_state` to continue).
2. For each agent in order ba, architect, developer, reviewer, tester, the orchestrator calls
   `run_get_state` and checks the run status before delegating. If status is `interrupt_requested`,
   it cancels open hand-offs with `handoff_cancel`, sets status to `paused`, and stops. It then
   checks the plan, attempts and open hand-offs, calls `context_init`, and delegates with
   `runSubagent` (Claude Code: the `Agent` tool, foreground only), passing the returned `invocation_id`.
3. Each worker logs its own outcome with `run_update_state` (agent, `invocation_id`). The orchestrator does not log it again; it logs only its own decisions as agent `orchestrator`.
4. Reviewer or tester problems: send developer a corrective task with the same `task_key`. Maximum 2 retries.
5. Finish with a gate decision: `shipped`, `blocked` or `shipped_with_waiver`, recorded through `run_update_state`. Shipping requires passing reviewer and tester evidence (see `harness.config.json`); a waiver needs a reason and a named approver.

## Return format (every agent)

`status`, `findings`, `files_changed`. Status `cancelled` means the agent was stopped by a goal change or interrupt and produced no result.

## Run state and context

- State: `runs/<run_id>/state.json` (atomic writes) and a readable `runs/<run_id>/run_log.md`.
- Each log entry: timestamp, agent, task, input_source (`user` or `generated`), result, status.
- Context: `runs/<run_id>/context/<agent>.json`. An agent sees only its own prompt, skills, task and selected files. Old entries are trimmed, never summarized.

## Interrupt and goal update

- Humans interrupt with `interrupt_request` (or `python cli.py interrupt`).
- The orchestrator checks status from `run_get_state` before each delegation. If status is `interrupt_requested`, set status `paused` and end the turn. Workers do not poll for interrupts.
- The orchestrator drives hand-offs (`runtime/handoff.py`): `context_init` opens one and returns an `invocation_id`, `run_get_state` shows each agent's open hand-off and whether it is stale, and `handoff_cancel` closes it. `context_init` refuses while the agent still has an open hand-off. `runtime/state.py` only stores state.
- Workers pass the `invocation_id` on `ws_run_command`, `context_append` and `run_update_state`. The server refuses those calls with `CANCELLED` when the hand-off was cancelled, the goal version changed, or the run is no longer running. File writes with built-in tools are refused the same way by the hook guard, based on the agent's open hand-off. The worker stops and returns status `cancelled`. Reads are not checked.
- While a worker hand-off is open, file calls checked by the orchestrator's hook are treated as that worker's. A hand-off left open after a crash can be cancelled with `handoff_cancel` or `python cli.py cancel-handoff --reason "..."`.
- A hand-off cancelled after a goal change or interrupt gets its attempt back; finished hand-offs and ones cancelled for other reasons keep theirs.
- When the user asks for a new or changed goal in chat, the orchestrator calls `goal_update`. With `auto_approve_goal_updates` on (the default in `harness.config.json`) it applies at once: the old goal moves to `goal_history`, the run is `running` again, and the orchestrator cancels stale hand-offs, replans from ba and re-runs every agent for the new goal with a fresh `context_init`. For mode `amend` it passes the existing docs as artifacts so they are updated, not rewritten.
- With that setting off, `goal_update` leaves the run in `awaiting_approval` until a human runs `python cli.py resume --approver NAME`. Agents never call `run_resume`.
- The orchestrator reads `resume_note` (it names the cancelled agents). If `run_get_state` shows a higher `goal_version` (goal changed from the CLI), it replans the same way.
