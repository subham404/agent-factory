# AGENTS.md

This repo turns GitHub Copilot Chat into an agent factory. Copilot is the model. The orchestrator agent creates and manages each run as a folder, `workspace/runs/<run-id>/`, with Copilot's built-in file tools. The only code is one MCP tool, `harness/run_command` (`mcp_server.py`, `runtime/sandbox.py`), which runs commands in a rootless Podman container, and a PreToolUse guard hook (`.github/hooks/harness_guard.py` -> `runtime/guard.py`) declared in each factory agent's frontmatter, which keeps their file tools inside their run and write paths and logs to `.factory/guard_log.jsonl`.

## When these rules apply

Only while one of the six factory agents in `.github/agents/` is active: `orchestrator`, `ba`, `architect`, `developer`, `tester`, `reviewer`. Their rules are in `.github/copilot-instructions.md` and in each agent file.

In default chat or any other agent, do not create or change runs under `workspace/runs/` and do not call `harness/run_command` for factory work. Work on this repo's own code as usual. If the user wants a factory run, tell them to pick the `orchestrator` agent in Copilot's agent picker.

## Roles

| Agent | Job | Writes to |
|---|---|---|
| orchestrator | Creates the run, keeps `.factory/state.json` and `log.md`, delegates, decides the gate | `.factory/` |
| ba | Spec with numbered behaviors and an `AC-n` acceptance table | `docs/spec.md` |
| architect | Modules, interfaces, data, test plan, `AC-n` coverage | `docs/design.md` |
| developer | Tests first from `AC-n`, then the code; runs the tests | `src/`, `tests/` |
| tester | Checks every `AC-n` by running it | `tests/acceptance/` |
| reviewer | Read-only review; reads the test results in the developer's and tester's reports, runs nothing | nothing |

Pipeline: ba -> architect -> developer -> tester -> reviewer, then a gate: `shipped`, `shipped_with_waiver` or `blocked`. See `.github/agents/orchestrator.agent.md` for the full flow.
