# Agent Factory

Use GitHub Copilot Chat in IntelliJ as an agent factory. Copilot is the model, the agents are prompts in `.github/agents/`, and each run is a folder in this repo. The only code is one MCP tool that runs commands in a Podman container.

## How it works

```
IntelliJ Copilot Chat -> orchestrator -> ba -> architect -> developer -> tester -> reviewer -> gate
                            |  runSubagent, one worker at a time
                            v
         workspace/runs/<run-id>/        (built-in read, search and edit tools)
           .factory/state.json, log.md, reports/   orchestrator only
           docs/  src/  tests/                     workers
                            |
         harness/run_command (mcp_server.py -> runtime/sandbox.py)
                            v
         podman run --rm --network=none ... -v <run folder>:/work harness-runner:latest <command>
```

- The **orchestrator** creates the run folder and keeps the run state in `.factory/state.json` (status, goal and goal history, attempts per agent, last step, gate). It appends one line per step to `.factory/log.md` and saves each worker's full report in `.factory/reports/NN-<agent>.md`. It never writes specs, code, reviews or tests, and has no command tool.
- The **workers** get a brief made of paths (run folder, goal version, `docs/spec.md`, `docs/design.md`, findings with `path:line`). They read the sources themselves, write only their own paths, and end with a fixed report block (`STATUS`, `VERDICT`, `RESULT`, `FILES`, `COMMANDS`, `FINDINGS`, `QUESTIONS`).

  | Agent | May write | Job |
  |---|---|---|
  | ba | `docs/spec.md` | Problem, numbered behaviors, assumptions, out of scope, `AC-n` acceptance table |
  | architect | `docs/design.md` | Modules, interfaces, data, where tests go, `AC-n` coverage |
  | developer | `src/`, `tests/` | Tests first from `AC-n`, then the smallest code that passes; runs them |
  | tester | `tests/acceptance/` | Checks every `AC-n` by running it; browser checks only for pages |
  | reviewer | nothing | Reviews against spec and design; runs the tests itself |

- **The only code** is `mcp_server.py` with one tool, `run_command(run_id, command, cwd=".", timeout_s=300)`, backed by `runtime/sandbox.py`. It checks the run id (`^\d{3}-[a-z0-9-]+$`) and that the folder exists, keeps `cwd` inside the run folder, and passes the argument list to `podman run` unchanged (never a host shell). It returns `exit_code`, `stdout`, `stderr` (last 20 000 characters each) and `timed_out`, and appends one line per call to `.factory/commands.log`.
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
4. **Enable the MCP servers in IntelliJ:** Settings > Tools > GitHub Copilot > Model Context Protocol (MCP) > Configure. Paste `mcp.json.example`, replacing `/ABSOLUTE/PATH/TO/` with this folder's absolute path. It defines `harness` (`python mcp_server.py` with the `HARNESS_PODMAN_*` variables) and `playwright` (`npx @playwright/mcp@latest`, for the tester's browser checks). If the plugin expects a different top-level key (for example `mcpServers`), rename `servers` to match.
5. Restart the MCP servers or the chat. In the Copilot Chat tools picker you should see `harness/run_command` and the `playwright/browser_*` tools. Turn on `runSubagent`. Keep the built-in terminal and web tools **off**.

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

**Interrupt:** press Copilot's stop button. Or set `"status": "interrupt_requested"` in `.factory/state.json`: the orchestrator sees it before its next delegation, sets `paused` and stops. To resume a paused run, set `"status": "running"` and say `continue run <id>`.

**Update the goal:** tell the orchestrator what changed ("also add --json to list"). It records the new goal in `goal_history`, raises `goal_version`, and replans from ba; results for older goal versions are stale. With `"auto_approve_goal_updates": false` in `state.json` it waits in `awaiting_approval` until you say `approved, continue`.

**Attempts:** each agent can be delegated at most `max_agent_attempts` times per run (3, which you may lower in `state.json`, never raise), across goal versions. The attempt is recorded before each delegation and never refunded. The developer gets one build and at most two fix rounds. Every fix goes through developer -> tester -> reviewer again.

**Gate:** every run ends with exactly one decision in `state.json` (`gate` and `status`), logged:

- `shipped`: the tester passed and then the reviewer approved, both on the latest developer attempt for the current goal version.
- `shipped_with_waiver`: the tester failed or the reviewer asked for changes, and you accepted it in chat, naming yourself as approver and giving a reason.
- `blocked`: an agent could not finish or ran out of attempts, or no waiver was given.

## Limits

- Write paths, attempt limits, gates and interrupts are followed by the agents and checked by the orchestrator (it checks each worker's `FILES:` line against its allowed paths), but **no code enforces them**. A worker could write outside its paths with the built-in edit tools; the orchestrator would only notice afterwards.
- `state.json` is a file the orchestrator rewrites. It reads the file back after every write and stops if it is invalid, but nothing stops a model from writing a wrong value.
- A running worker cannot be stopped from outside except with the stop button. Setting `interrupt_requested` takes effect only before the next delegation.
- The container is the only hard boundary, and only for commands: no network by default, no capabilities, resource limits, and only the run folder mounted. The Playwright MCP browser runs on the host, outside the container.
- Agent names, approvers and reports are self-declared; the factory cannot authenticate them.
- `workspace/` is gitignored, and Copilot's file and text search may skip ignored files. The agents are told to use `listDirectory` and `readFile` with exact paths.
- Copilot frontmatter support (`agents:`, `harness/...` and `playwright/...` tool names) varies by plugin version. If a tool name is rejected, open the tools picker and use the name it shows.

## Tests

`python -m pytest -q` covers the command tool with a mocked `subprocess`. The test marked `podman` runs `python -c "print(1)"` in a real container and is skipped when Podman or the image is not available.
