# Agent Factory

Use GitHub Copilot Chat in IntelliJ/VS Code as an agent factory. Copilot is the model, the agents are prompts in `.github/agents/`, and each run is a folder in this repo. The only code is one MCP tool that runs commands in a Podman container, and a PreToolUse guard hook that keeps the agents' file tools inside their paths.

## How it works

```
IntelliJ/VS Code Copilot Chat -> orchestrator -> ba -> architect -> developer -> tester -> reviewer -> gate
                            |  runSubagent, one worker at a time
                            v
         workspace/runs/<run-id>/        (built-in read, search and edit tools)
           .factory/state.json, log.md, reports/, context/   orchestrator only
           docs/  src/  tests/                     workers
                            |
         harness/run_command (mcp_server.py -> runtime/sandbox.py)
                            v
         podman run --rm --network=none ... -v <run folder>:/work harness-runner:latest <command>
```

- The **orchestrator** creates the run folder and keeps the run state in `.factory/state.json`: one JSON object with the run's status, timestamps, goal (with `goal_history` and `pending_goal`), `plan`, an append-only `log` (one entry per step: agent, task, result, status, attempt, invocation id), `agent_attempts`, append-only `agent_invocations` (one per delegation, `running` until the worker returns), `interrupt` and `gate`. Timestamps come from the `harness/now` MCP tool, never guessed. It appends one line per `log` entry to `.factory/log.md`, saves each worker's full report in `.factory/reports/NN-<agent>.md` (NN = the `log` entry's `seq`), and, before each `runSubagent` call, appends the exact brief it sends to `.factory/context/<agent>-context.md`. The brief is the only input a worker gets besides its agent file and the shared rules, so `context/` (input) and `reports/` (output) show what each worker started from and what it returned. It never writes specs, code, reviews or tests, and has no command tool.
- The **workers** get a brief made of paths (run folder, goal version, `docs/spec.md`, `docs/design.md`, findings with `path:line`). They read the sources themselves, write only their own paths, and end with a fixed report block (`STATUS`, `VERDICT`, `RESULT`, `FILES`, `COMMANDS`, `FINDINGS`, `QUESTIONS`).

  | Agent | May write | Job |
  |---|---|---|
  | ba | `docs/spec.md` | Problem, numbered behaviors, assumptions, out of scope, `AC-n` acceptance table |
  | architect | `docs/design.md` | Modules, interfaces, data, where tests go, `AC-n` coverage |
  | developer | `src/`, `tests/` | Tests first from `AC-n`, then the smallest code that passes; runs them |
  | tester | `tests/acceptance/` | Checks every `AC-n` by running it; browser checks only for pages |
  | reviewer | nothing | Reviews against spec and design; runs nothing, reads the test results in the developer's and tester's reports |

- **Code, part 1: the command tool.** `mcp_server.py` has one tool, `run_command(run_id, command, cwd=".", timeout_s=300)`, backed by `runtime/sandbox.py`. It checks the run id (`^\d{3}-[a-z0-9-]+$`) and that the folder exists, keeps `cwd` inside the run folder, and passes the argument list to `podman run` unchanged (never a host shell). It returns `exit_code`, `stdout`, `stderr` (last 20 000 characters each) and `timed_out`, and appends one line per call to `.factory/commands.log`.
- **Code, part 2: the guard hook.** Each agent file declares a `PreToolUse` hook (`.github/hooks/harness_guard.py --agent NAME` -> `runtime/guard.py`). It runs only for the six factory agents, never for default chat. Before every tool call it checks:
  - workers read, list and search only in their run folder (and read `skills/`), and write only their own paths (table above), never `.factory/`;
  - the orchestrator reads only under `workspace/runs/`, writes only a run's `.factory/` (not `commands.log` or `guard_log.jsonl`) and creates run folders;
  - `harness/run_command` is for the developer and tester only, the built-in terminal and host browser tools (Playwright MCP) are refused, and unknown tools are refused (fail closed; a crash in the guard also denies).

  The guard knows which worker is running from the `agent_invocations` entry with `status: "running"` in each run's `state.json`: the orchestrator opens it just before `runSubagent` and closes it right after. A worker with no `running` invocation in any run is refused. If the orchestrator's hook fires for a call into a run where a worker is active, the call counts as that worker's (except writes to that run's `state.json`, so the orchestrator can close the invocation); calls into other runs count as the orchestrator's, so a leftover `running` invocation in an old run never blocks a new one. (Runs with the older array-of-snapshots `state.json` still work: there the last snapshot's `active_agent` is used.) Every decision is appended to `.factory/guard_log.jsonl`; calls that do not belong to a run with a `.factory/` folder yet (for example while the orchestrator creates the run) go to `workspace/guard_log.jsonl`. If an agent reports a refusal without a reason, look there: Copilot clients differ in whether they show the hook's reason to the model.
- Shared rules are in `.github/copilot-instructions.md`; skills (`skills/python-cli-basics`, `skills/frontend-basics`) are named in briefs and read by the workers.

## Setup

1. **Python 3.10+** for the command tool only: `pip install -r requirements.txt`.
2. **Podman.** Install it from podman.io (Podman Desktop or the CLI).
   - Windows and macOS: Podman runs in a VM. Run `podman machine init` once, then `podman machine start` (again after each reboot). On Windows the default WSL machine sees your drives at `/mnt/c/...`; the tool converts the run folder path for you. On macOS your home folder is shared with the VM by default; keep the repo under it.
   - Linux: rootless Podman works as is.
3. **Build the sandbox image** (Python 3.12 slim, Node and npx, headless Chromium with Playwright for Python and Node):

   ```
   podman build -t harness-runner:latest -f container/Containerfile container/
   ```

   The tool never pulls or builds images. If the image is missing it says so and gives this command.
4. **Enable the MCP servers in IntelliJ:** Settings > Tools > GitHub Copilot > Model Context Protocol (MCP) > Configure. Paste `mcp.json.example`, replacing `/ABSOLUTE/PATH/TO/` with this folder's absolute path. It defines one server, `harness` (`python mcp_server.py` with the `HARNESS_PODMAN_*` variables). There is no Playwright MCP server: browser tests are Playwright tests that run in the container. If the plugin expects a different top-level key (for example `mcpServers`), rename `servers` to match.
5. Restart the MCP servers or the chat. In the Copilot Chat tools picker you should see `harness/run_command`. Turn on `runSubagent`. Keep the built-in terminal and web tools **off**.

Settings (environment of the `harness` server):

| Variable | Default | Meaning |
|---|---|---|
| `HARNESS_PODMAN_BIN` | `podman` | Path to the Podman binary |
| `HARNESS_PODMAN_IMAGE` | `harness-runner:latest` | Image to run |
| `HARNESS_PODMAN_NETWORK` | `none` | `--network`; see below |
| `HARNESS_PODMAN_MEMORY` | `2g` | `--memory` |
| `HARNESS_PODMAN_PIDS` | `512` | `--pids-limit` |
| `HARNESS_PODMAN_SHM` | `1g` | `--shm-size` (Chromium needs a large `/dev/shm`) |
| `HARNESS_WORKSPACE` | `./workspace` | Folder that holds `runs/` |

Containers run rootless with `--userns=keep-id` (files they write are owned by you), `--cap-drop=ALL`, `--security-opt=no-new-privileges`, and the run folder mounted at `/work` with `:Z`. With the default `--network=none`, nothing can be installed during a run: use the tools in the image, or add them to the Containerfile and rebuild. For a run that really needs the network, set `HARNESS_PODMAN_NETWORK=slirp4netns` (or `pasta`) and restart the MCP server.

## Run a goal

1. Open Copilot Chat in agent mode and pick **orchestrator** in the agent dropdown (reopen the chat if it is missing).
2. Send a goal, for example: `Build a CLI to-do app with add, list and done commands.`
3. The orchestrator creates `workspace/runs/<NNN-slug>/` (for example `003-todo-cli`) and delegates one agent at a time. Follow `.factory/log.md`; full reports are in `.factory/reports/`, commands in `.factory/commands.log`.
4. The result is in the run folder: `docs/`, `src/`, `tests/`.

**Continue a run:** say `continue run 003-todo-cli`. The orchestrator reads `state.json`, `log.md` and the reports and resumes after the last finished step. It never starts a second run for a goal being continued.

**Interrupt:** press Copilot's stop button. Or set `"interrupt"` in `.factory/state.json` to any non-null value, for example `{"type": "pause", "reason": "..."}`: the orchestrator sees it before its next delegation, sets `status` to `paused` and `last_interrupt_at`, and stops. To resume, say `continue run <id>`: it clears `interrupt` and goes on. If the chat was stopped mid-delegation, `continue run <id>` closes the unfinished invocation as `not_finished` and records it as a `blocked` step.

**Update the goal:** tell the orchestrator what changed ("also add --json to list"). It moves the old goal to `goal_history`, sets the new `goal` (version + 1, `mode: "update"`, approved by you), and replans from ba; results for older goal versions are stale. If the orchestrator itself thinks the goal should change, it puts its proposal in `pending_goal`, waits in `awaiting_approval`, and applies it only when you say `approved, continue`.

**Attempts:** each agent can be delegated at most 3 times per run (`agent_attempts` in `state.json`), across goal versions. The attempt is recorded before each delegation and never refunded. The developer gets one build and at most two fix rounds. Every fix goes through developer -> tester -> reviewer again.

**Gate:** every run ends with exactly one decision in `state.json` (`gate` with `decided_at`, the same `status`, and a final orchestrator `log` entry), logged:

- `shipped`: the tester passed and then the reviewer approved, both on the latest developer attempt for the current goal version.
- `shipped_with_waiver`: the tester failed or the reviewer asked for changes, and you accepted it in chat, naming yourself as approver and giving a reason.
- `blocked`: an agent could not finish or ran out of attempts, or no waiver was given.

## Limits

- **Write paths** are enforced by the guard hook, but only if Copilot runs it (see below). **Attempt limits, gates and interrupts** are followed by the agents and checked by the orchestrator, but no code enforces them.
- The guard runs only where Copilot runs agent-scoped `.github/agents` hooks. Hooks are documented for Copilot in VS Code (a preview feature: the workspace must be trusted and `chat.useHooks` must not be `false`) and the Copilot CLI. Check that your IntelliJ Copilot plugin runs them: after a first run, `.factory/guard_log.jsonl` must have entries for the workers. If it is missing or empty, file access is unguarded.
- Agent-scoped hooks must also fire for subagents started with `runSubagent`. If only the orchestrator's hook fires for a worker's calls, the guard treats calls into the worker's run as the worker's, but a call into another run would count as the orchestrator's: such a worker could then read other runs or write their `.factory/`.
- Tool names in hook payloads can change between Copilot versions. Unknown tools are refused; check `guard_log.jsonl` for the names Copilot sends and add them to the sets in `runtime/guard.py`.
- The `running` invocation is written by the orchestrator, a model. If it forgets to open one, the worker is refused (safe); if it forgets to close it after a crash, say `continue run <id>` (it closes it as `not_finished`) or change its `status` by hand. The agent name in the payload or `--agent` is self-declared, so the guard stops mistakes, not a deliberately misbehaving model.
- The hook runs `py` on Windows and `python3` elsewhere, as set in each agent's frontmatter.
- `state.json` is edited by the orchestrator with the built-in edit tool. It reads the file back after every write and checks that earlier `log` and `agent_invocations` entries are unchanged, but nothing stops a model from writing a wrong value or editing history.
- A running worker cannot be stopped from outside except with the stop button. Setting `interrupt_requested` takes effect only before the next delegation.
- The container is the hard boundary for commands: no network by default, no capabilities, resource limits, and only the run folder mounted. Browser tests run there too (Playwright with headless Chromium), so page code never runs on the host or with network access.
- Agent names, approvers and reports are self-declared; the factory cannot authenticate them.
- `workspace/` is gitignored, and Copilot's file and text search may skip ignored files. The agents are told to use `listDirectory` and `readFile` with exact paths.
- Copilot frontmatter support (`agents:` and `harness/...` tool names) varies by plugin version. If a tool name is rejected, open the tools picker and use the name it shows.

## Tests

`python -m pytest -q` covers the command tool with a mocked `subprocess`, and the guard (policy and the hook script end to end). The test marked `podman` runs `python -c "print(1)"` in a real container and is skipped when Podman or the image is not available.
