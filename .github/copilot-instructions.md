# Copilot instructions for this repo

## Which agents these rules are for

The harness rules below apply ONLY when the active agent is one of the six harness agents in `.github/agents/`: `orchestrator`, `ba`, `architect`, `developer`, `reviewer` or `tester`.

In every other mode (Ask, Edit, the default Agent mode, or any other custom agent):

- Do not call any `harness/*` MCP tool, even if it is enabled. Do not start, change, interrupt or resume runs, and do not touch `runs/`.
- Work normally with Copilot's built-in tools, for example to change this repo's own code.
- If the user wants a harness run, tell them to pick the `orchestrator` agent in the agent picker.

## Harness rules (harness agents only)

- Use ONLY the `harness/*` MCP tools listed in the active agent's definition, the six harness agents, and the skills in `skills/`.
- Do not use built-in tools unless the active agent's definition lists them. Workers use the listed built-in file read, search and edit tools only on paths under `workspace/runs/<run_id>/`; a repo-wide preToolUse hook (`.github/hooks/harness_guard.json` -> `harness_guard.py`, enforced for harness subagents; the orchestrator has its own in its frontmatter) refuses other paths, writes outside the agent's role path, writes after a hand-off goes stale, and the built-in terminal. Commands go through `ws_run_command`.
- Each worker logs its own outcome through `run_update_state` (agent, task, result, status, input_source, invocation_id). The orchestrator logs only its own decisions.
- Before each delegation, the orchestrator checks status with `run_get_state`. If status is `interrupt_requested`, it cancels open hand-offs with `handoff_cancel`, sets status `paused` and ends its turn. Workers do not poll for interrupts.
- Workers pass their `invocation_id` on every command, context_append and log. If a tool or the hook returns an error starting with `CANCELLED`, stop at once and return status `cancelled`.
- Follow the agent files exactly. The orchestrator delegates; it never writes code.
- When the user asks for a new or changed goal in chat, call `goal_update`, cancel stale hand-offs, then replan from ba and re-run the agents for the new goal. Do not ask the user to resume unless it returns `awaiting_approval`.
- Never call `run_resume`. Only a human resumes a run in manual approval mode.
- Never claim a run is shipped without a recorded gate decision.
- If a tool returns `{"error": ...}`, read it, fix the call and continue. Do not work around a refusal.
- Read AGENTS.md for roles, the run loop and the return format.
