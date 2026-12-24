# Agent Factory: architecture diagrams

Mermaid diagrams of the agent factory. GitHub, GitLab, VS Code (with a Mermaid preview extension) and IntelliJ (Markdown plugin with Mermaid enabled) render them in place. The demo script that walks through them is [demo-script.pdf](demo-script.pdf).

**The whole architecture on one page:** [architecture.png](architecture.png) (source: [diagrams/architecture.html](diagrams/architecture.html)).

![Agent Factory architecture](architecture.png)

## 1. Components

What runs where. Copilot is the model; the repo supplies prompts, one MCP tool and one hook.

```mermaid
flowchart LR
    user([User])

    subgraph ide["IntelliJ / VS Code: GitHub Copilot Chat"]
        orch["orchestrator<br/>.github/agents/orchestrator.agent.md"]
        subgraph workers["Workers (runSubagent, one at a time)"]
            ba[ba]
            arch[architect]
            dev[developer]
            tst[tester]
            rev[reviewer]
        end
        rules[".github/copilot-instructions.md<br/>skills/*/SKILL.md"]
    end

    subgraph hook["PreToolUse hook (every file tool call)"]
        hg[".github/hooks/harness_guard.py"] --> guard["runtime/guard.py<br/>policy + identify"]
    end

    subgraph mcp["MCP server 'harness'"]
        srv["mcp_server.py<br/>run_command()"] --> sbx["runtime/sandbox.py"]
    end

    subgraph podman["Rootless Podman"]
        ctr["harness-runner:latest<br/>--network=none, --cap-drop=ALL<br/>run folder mounted at /work"]
    end

    subgraph fs["workspace/runs/&lt;run-id&gt;/"]
        factory[".factory/<br/>state.json, log.md,<br/>context/, reports/,<br/>commands.log, guard_log.jsonl"]
        docs["docs/spec.md<br/>docs/design.md"]
        code["src/  tests/<br/>tests/acceptance/"]
    end


    user -- goal --> orch
    orch -- brief of paths --> workers
    workers -- report block --> orch
    rules -.-> orch & workers
    orch -- file tools --> hg
    workers -- file tools --> hg
    guard -- allow --> fs
    guard -. log .-> factory
    dev & tst -- harness/run_command --> srv
    rev -. reads test results<br/>in reports .-> factory
    sbx -- podman run --> ctr
    ctr <--> code
    sbx -. append .-> factory
```

## 2. Code: modules and functions (class diagram)

The only Python in the repo. Modules are drawn as classes; their public functions and constants are the members.

```mermaid
classDiagram
    direction LR

    class mcp_server {
        <<module>>
        +FastMCP mcp
        +run_command(run_id, command, cwd=".", timeout_s=300) dict
    }

    class sandbox {
        <<module runtime/sandbox.py>>
        +RUNS : Path
        +RUN_ID_RE : 3 digits + slug
        +MAX_OUTPUT = 20000
        +MAX_TIMEOUT_S = 3600
        +settings() dict
        +run_folder(run_id) Path
        +resolve_cwd(folder, cwd) str
        +check_command(command) list
        +podman_path(path, system) str
        +check_podman() None
        +build_run_args(run_id, folder, cwd, command, name) list
        +run_command(run_id, command, cwd, timeout_s) dict
        -_log(folder, command, cwd, exit_code, seconds, note)
    }

    class SandboxError {
        <<exception>>
    }

    class harness_guard {
        <<hook script .github/hooks/harness_guard.py>>
        +main() int
        +deny(reason) int
    }

    class guard {
        <<module runtime/guard.py>>
        +WORKERS
        +WRITE_POLICY : dict
        +WRITE_EXCLUDE : dict
        +last_snapshot(run_id) dict
        +active_runs() list
        +parse_payload(payload) tuple
        +identify(hook_agent, payload_agent, ...) str
        +check(agent, rid, tool, args, cwd, ...) None
        +decide(payload, hook_agent) tuple
        +log_decision(record) None
    }

    class Denied {
        <<exception>>
    }

    class StateJson {
        <<file .factory/state.json>>
        append-only array of snapshots
        seq, change, run_id, status
        goal_version, goal, goal_history
        attempts, max_agent_attempts
        active_agent, last_step, gate
    }

    mcp_server ..> sandbox : calls run_command
    sandbox ..> SandboxError : raises
    harness_guard ..> guard : decide()
    guard ..> Denied : raises
    guard ..> StateJson : reads active_agent
```

## 3. One tool call, end to end (sequence)

A developer running its tests: a file write passes the guard, then the tests run in the container.

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant O as orchestrator
    participant S as state.json
    participant D as developer
    participant H as guard hook
    participant M as harness MCP (sandbox.py)
    participant P as Podman container

    U->>O: "Build a todo CLI"
    O->>O: save brief to .factory/context/developer-context.md
    O->>S: append snapshot: attempts.developer +1, active_agent = developer
    O->>D: runSubagent(brief = paths only)
    D->>H: createFile tests/test_todo.py
    H->>S: who is active in this run?
    H-->>D: allow (developer may write tests/)
    D->>M: run_command(run_id, ["python","-m","pytest","-q"])
    M->>M: check run id, cwd, argument list
    M->>P: podman run --rm --network=none -v run:/work ...
    P-->>M: exit_code, stdout, stderr
    M->>M: append .factory/commands.log
    M-->>D: {exit_code, stdout, stderr, timed_out}
    D-->>O: report block (STATUS, RESULT, FILES, COMMANDS, ...)
    O->>S: append snapshot: last_step +1, active_agent = null
    O->>O: save .factory/reports/NN-developer.md, append log.md
```

## 4. Pipeline and revision loop

Every fix goes back through developer, tester and reviewer. Each agent has at most 3 attempts per run.

```mermaid
flowchart LR
    start([goal]) --> ba[ba<br/>docs/spec.md] --> arch[architect<br/>docs/design.md] --> dev[developer<br/>src/, tests/]
    dev --> tst{tester<br/>tests/acceptance/}
    tst -- failed --> dev
    tst -- passed --> rev{reviewer<br/>read only}
    rev -- changes_needed --> dev
    rev -- approved --> ship([gate: shipped])
    tst -. failed, user waives .-> waive([gate: shipped_with_waiver])
    rev -. changes_needed, user waives .-> waive
    dev -. no attempts left / blocked .-> block([gate: blocked])
```

## 5. Run status (state diagram)

The `status` field of the last snapshot in `.factory/state.json`.

```mermaid
stateDiagram-v2
    [*] --> running : run start
    running --> interrupt_requested : user edits state.json
    interrupt_requested --> paused : before next delegation
    paused --> running : user sets running + "continue run id"
    running --> awaiting_approval : goal update (auto_approve off)
    awaiting_approval --> running : "approved, continue"
    running --> shipped : tester passed, reviewer approved
    running --> shipped_with_waiver : user names self as approver
    running --> blocked : out of attempts / cannot finish
    shipped --> running : goal update reopens run
    shipped_with_waiver --> running : goal update
    blocked --> running : goal update
    shipped --> [*]
    shipped_with_waiver --> [*]
    blocked --> [*]
```

## 6. Guard decision (activity)

What `runtime/guard.py` does for each built-in tool call by a factory agent.

```mermaid
flowchart TD
    call[PreToolUse payload<br/>tool, args, session_id] --> known{session's agent is one of<br/>the six factory agents?}
    known -- no --> deny0[deny: only factory agents<br/>work in this repo]
    known -- yes --> who[identify: orchestrator, or the worker<br/>named as active_agent in state.json]
    who --> tool{tool kind}
    tool -- runSubagent / todo --> ok
    tool -- harness/run_command --> cmd{developer<br/>or tester?}
    cmd -- yes --> ok
    cmd -- no --> deny7[deny: reviewer and others<br/>run no commands]
    tool -- playwright / browser --> deny3[deny: browser tests run in the container]
    tool -- terminal --> deny1[deny: use harness/run_command]
    tool -- file tool --> act{worker with no<br/>active delegation?}
    act -- yes --> deny6[deny: return STATUS blocked]
    act -- no --> kind{read or write?}
    kind -- read / list / search --> rd{inside run folder or skills/?<br/>src/ only for developer,<br/>tester, reviewer}
    rd -- no --> deny4[deny]
    rd -- yes --> ok
    kind -- write / mkdir --> wr{inside WRITE_POLICY<br/>and not WRITE_EXCLUDE?}
    wr -- no --> deny5[deny]
    wr -- yes --> ok[allow]
    tool -- anything else --> deny2[deny: fail closed]
    ok --> log[(guard_log.jsonl)]
    deny0 & deny1 & deny2 & deny3 & deny4 & deny5 & deny6 & deny7 --> log
```
