"""Build the Copilot Harness architecture diagram and presentation PDF.

Usage:  python docs/presentation/build_presentation.py
Output (next to this file):
    architecture.png, architecture.svg        - the architecture diagram
    copilot-harness-presentation.pdf          - slides, each with its speaker script

Only needs matplotlib.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).resolve().parent

# Palette
INK = "#1f2937"
MUTED = "#6b7280"
LINE = "#9ca3af"
BG = "#ffffff"
C_CLIENT = ("#e0f2fe", "#0369a1")
C_ORCH = ("#fef3c7", "#b45309")
C_AGENT = ("#fff7ed", "#c2410c")
C_MCP = ("#ede9fe", "#6d28d9")
C_RT = ("#dcfce7", "#15803d")
C_STORE = ("#f1f5f9", "#475569")
C_SAND = ("#fee2e2", "#b91c1c")


# --------------------------------------------------------------------------- helpers
def box(ax, x, y, w, h, title, body="", colors=C_STORE, title_size=10, body_size=7.5, round_=0.012):
    fill, edge = colors
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={round_}",
                                fc=fill, ec=edge, lw=1.4, zorder=2))
    if body:
        ax.text(x + w / 2, y + h - 0.012, title, ha="center", va="top", fontsize=title_size,
                fontweight="bold", color=edge, zorder=3)
        ax.text(x + w / 2, y + h - 0.012 - title_size * 0.0042, body, ha="center", va="top",
                fontsize=body_size, color=INK, zorder=3, linespacing=1.35)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center", fontsize=title_size,
                fontweight="bold", color=edge, zorder=3)


def band(ax, y, h, label):
    ax.add_patch(FancyBboxPatch((0.01, y), 0.98, h, boxstyle="round,pad=0,rounding_size=0.01",
                                fc="#fafafa", ec="#e5e7eb", lw=1, zorder=0))
    ax.text(0.026, y + h / 2, label, ha="center", va="center", rotation=90, fontsize=7.5,
            color=MUTED, fontweight="bold", zorder=1, linespacing=1.3)


def arrow(ax, p, q, label="", color=LINE, style="-|>", ls="-", rad=0.0, lsize=7, loff=(0, 0)):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=11, color=color, lw=1.3,
                                 linestyle=ls, connectionstyle=f"arc3,rad={rad}", zorder=1.5))
    if label:
        mx, my = (p[0] + q[0]) / 2 + loff[0], (p[1] + q[1]) / 2 + loff[1]
        ax.text(mx, my, label, fontsize=lsize, color=MUTED, ha="center", va="center", zorder=4,
                bbox=dict(boxstyle="round,pad=0.15", fc=BG, ec="none"))


# --------------------------------------------------------------------------- diagram
def draw_architecture(ax):
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # Layer bands (top to bottom)
    band(ax, 0.875, 0.115, "CLIENT")
    band(ax, 0.625, 0.240, "AGENTS\n.github/agents")
    band(ax, 0.425, 0.195, "MCP SERVER\nmcp_server.py")
    band(ax, 0.255, 0.170, "RUNTIME\nruntime/")
    band(ax, 0.010, 0.235, "STORAGE\n& SANDBOX")

    # 1 Clients
    box(ax, 0.36, 0.89, 0.28, 0.065, "GitHub Copilot Chat", "IntelliJ / VS Code, agent mode, runSubagent",
        C_CLIENT, 9, 7)

    # 2 Agents
    box(ax, 0.33, 0.78, 0.34, 0.07, "orchestrator",
        "plans, delegates, owns the gate  |  writes nothing", C_ORCH, 10, 7.5)
    workers = [("ba", "docs/requirements.md"), ("architect", "docs/architecture.md"),
               ("developer", "src/  + syntax check"), ("reviewer", "read-only verdict"),
               ("tester", "tests/  + runs all tests")]
    wx0, ww, gap = 0.06, 0.155, 0.025
    worker_centers = []
    for i, (name, writes) in enumerate(workers):
        x = wx0 + i * (ww + gap)
        box(ax, x, 0.645, ww, 0.07, name, writes, C_AGENT, 9.5, 7)
        worker_centers.append(x + ww / 2)
        arrow(ax, (0.5, 0.78), (x + ww / 2, 0.716), color=C_ORCH[1])
    ax.text(0.2, 0.775, "delegate (foreground)\nwith an invocation_id", fontsize=7, color=C_ORCH[1],
            ha="center", va="center", zorder=4)

    arrow(ax, (0.5, 0.89), (0.5, 0.851), color=C_CLIENT[1])

    # 3 MCP server tool groups, each listing the agents that call its tools
    groups = [
        ("Run & gate", "run_start\nrun_get_state\nrun_update_state\nrun_resume (human only)",
         "orchestrator\nrun_update_state: also every worker"),
        ("Hand-off & interrupt", "context_init  |  handoff_cancel\ninterrupt_request\ngoal_update\n"
                                 "stale invocation_id -> CANCELLED",
         "orchestrator\ninterrupt_request: human"),
        ("Context", "context_get\ncontext_append",
         "context_get: all agents\ncontext_append: ba, architect,\ndeveloper, reviewer, tester"),
        ("Workspace & files", "ws_run_command  (Docker)\nCopilot built-in read | search | edit,\n"
                              "checked by a PreToolUse hook",
         "ws_run_command: developer, tester\nread / search: all agents\n"
         "edit: ba, architect, developer, tester"),
    ]
    gx0, gw, ggap = 0.06, 0.205, 0.02
    gy, gh = 0.433, 0.18
    for i, (t, b, callers) in enumerate(groups):
        x = gx0 + i * (gw + ggap)
        box(ax, x, gy, gw, gh, t, b, C_MCP, 9, 7.2)
        ax.plot([x + 0.012, x + gw - 0.012], [gy + 0.066, gy + 0.066], color=C_MCP[1], lw=0.6,
                alpha=0.35, zorder=3)
        ax.text(x + gw / 2, gy + 0.061, "called by", ha="center", va="top", fontsize=6.3,
                color=C_AGENT[1], fontweight="bold", zorder=3)
        ax.text(x + gw / 2, gy + 0.048, callers, ha="center", va="top", fontsize=6.5,
                color=C_AGENT[1], zorder=3, linespacing=1.3)

    # 4 Runtime
    rt = [("state.py", "run state, attempts,\ngate rules, atomic writes"),
          ("handoff.py", "open / check / cancel\nhand-offs, stale detection"),
          ("context.py", "per-agent context,\nskills, 12k-token trim"),
          ("guard.py", "hook policy: run folder\nonly, WRITE_POLICY,\nlive hand-off, no terminal"),
          ("workspace.py", "WRITE_POLICY paths,\nDocker command runner")]
    rx0, rw, rgap = 0.06, 0.163, 0.0175
    rcent = []
    for i, (t, b) in enumerate(rt):
        x = rx0 + i * (rw + rgap)
        box(ax, x, 0.27, rw, 0.115, t, b, C_RT, 9.5, 6.8)
        rcent.append(x + rw / 2)
        arrow(ax, (x + rw / 2, 0.433), (x + rw / 2, 0.386), color=C_RT[1])

    # 5 Storage, config & sandbox
    box(ax, 0.06, 0.03, 0.43, 0.15, "runs/<run_id>/",
        "state.json  (goal, goal_history, plan, hand-offs, attempts, gate)\n"
        "run_log.md  (readable audit log)\ncontext/<agent>.json  (per-agent context)", C_STORE, 9.5, 7.2)
    box(ax, 0.2, 0.192, 0.165, 0.036, "harness.config.json  |  skills/", "", C_STORE, 7)
    box(ax, 0.52, 0.03, 0.2, 0.15, "workspace/runs/<run_id>/",
        "docs/requirements.md\ndocs/architecture.md\nsrc/     tests/\nisolated per run", C_STORE, 9, 7.2)
    box(ax, 0.75, 0.03, 0.21, 0.15, "Docker sandbox",
        "harness-runner: Python 3.12,\nNode, headless Chromium\n--network none, --read-only,\n"
        "--cap-drop ALL, uid 65534,\npids / memory / CPU limits", C_SAND, 9.5, 7)

    arrow(ax, (rcent[0], 0.27), (rcent[0], 0.181), color=C_STORE[1])
    arrow(ax, (rcent[1], 0.27), (rcent[1] + 0.06, 0.181), color=C_STORE[1])
    arrow(ax, (rcent[2], 0.27), (0.45, 0.181), color=C_STORE[1])
    arrow(ax, (rcent[3], 0.27), (0.62, 0.181), "files", color=C_STORE[1], loff=(-0.02, 0))
    arrow(ax, (rcent[4], 0.27), (0.86, 0.181), "commands", color=C_SAND[1], loff=(0.03, 0))
    arrow(ax, (0.721, 0.1), (0.749, 0.1), style="<|-|>", color=C_SAND[1])
    ax.text(0.735, 0.075, "mount", fontsize=6.5, color=C_SAND[1], ha="center")


def save_diagram():
    fig = plt.figure(figsize=(16, 10), facecolor=BG)
    ax = fig.add_axes([0.01, 0.01, 0.98, 0.93])
    draw_architecture(ax)
    fig.text(0.5, 0.97, "Agent Orchestrator - Architecture", ha="center", va="center", fontsize=18,
             fontweight="bold", color=INK)
    fig.savefig(OUT / "architecture.png", dpi=160, facecolor=BG)
    fig.savefig(OUT / "architecture.svg", facecolor=BG)
    plt.close(fig)


# --------------------------------------------------------------------------- slides
SLIDES = [
    {
        "title": "Copilot Harness",
        "subtitle": "Your own multi-agent software team on top of GitHub Copilot Chat",
        "bullets": ["Copilot (or Claude Code) is the model",
                    "This repo supplies the tools, run state, context, gates and interrupts",
                    "Six agents: orchestrator, ba, architect, developer, reviewer, tester"],
        "script": "Good morning everyone. Today I'm presenting Copilot Harness. The idea is simple: GitHub Copilot "
                  "Chat is already a capable model, but out of the box it is one assistant with whatever tools the "
                  "IDE gives it. This project turns it into a small, disciplined software team. Copilot supplies "
                  "the reasoning; my repository supplies everything around it: the tools it may use, the state of "
                  "each run, what each agent is allowed to see, the rules for shipping, and the ability to stop or "
                  "redirect work midway. The same setup also runs under Claude Code.",
    },
    {
        "title": "The problem",
        "bullets": ["One chat assistant does everything: requirements, code, review and tests blur together",
                    "No hard limits: it can write anywhere and run anything on the host",
                    "No record of who decided what, and no quality gate before 'done'",
                    "Hard to stop or change the goal mid-task without losing track",
                    "Context grows until it is noisy, expensive and unpredictable"],
        "script": "Why build this? When you ask a single chat assistant to build a feature, it plays every role at "
                  "once. Requirements, design, code, review and testing blur together, and the same model grades "
                  "its own homework. It can usually write anywhere and run commands on your machine. There is no "
                  "audit trail and no rule that says reviewer and tester must pass before something is called done. "
                  "And if you change your mind halfway through, it is hard to know what work is now stale. "
                  "Copilot Harness addresses each of these.",
    },
    {
        "title": "Architecture",
        "diagram": True,
        "script": "Here is the architecture in five layers. At the top is the client, Copilot Chat in the IDE or "
                  "Claude Code. Layer two is the agents: the "
                  "orchestrator plans and delegates to five specialist workers, each with a fixed write area. Layer "
                  "three is the MCP server called harness, with four groups of tools: run and gate, hand-off and "
                  "interrupt, context, and the sandboxed command runner. Agents read and write files with Copilot's "
                  "own built-in tools, but every such call first passes a hook declared on the harness agents. "
                  "Layer four is the Python runtime that enforces the rules: state, hand-offs, context, the file "
                  "guard behind that hook, and the workspace. At the "
                  "bottom is storage: the run's state and log, a per-run workspace with the docs, source and tests, "
                  "and a locked-down Docker sandbox where every command runs. The key point: rules are enforced in "
                  "Python, not just requested in prompts.",
    },
    {
        "title": "Six agents, one job each",
        "table": [("Agent", "Job", "May write"),
                  ("orchestrator", "Plans, delegates, decides the gate", "nothing"),
                  ("ba", "User stories and acceptance criteria", "docs/requirements.md"),
                  ("architect", "Components, data flow, key decisions", "docs/architecture.md"),
                  ("developer", "Implements the design, fixes findings", "src/  (+ syntax check)"),
                  ("reviewer", "Read-only review, returns a verdict", "nothing"),
                  ("tester", "Writes and runs all tests", "tests/  (+ commands)")],
        "note": "Every agent returns: status, findings, files_changed",
        "script": "The team has six roles. The orchestrator never writes code: it plans, delegates and makes the "
                  "final ship decision. The business analyst writes requirements with acceptance criteria. The "
                  "architect writes the design. The developer implements it in src. The reviewer is read-only and "
                  "returns a verdict. The tester writes and runs tests. Notice the third column: write access is "
                  "checked by the file guard hook on every write, so a reviewer cannot edit code, and "
                  "only the developer and tester can run commands: the developer just a quick syntax check, the "
                  "tester the whole test suite. Every agent answers in the same shape: status, "
                  "findings and files changed.",
    },
    {
        "title": "The custom tools (harness MCP server)",
        "table": [("Tool", "What it does", "Called by"),
                  ("run_start", "Creates a run and its workspace (empty or copied)", "orchestrator"),
                  ("run_get_state", "Status, goal version, plan, attempts, open hand-offs", "orchestrator"),
                  ("run_update_state", "Logs an outcome; sets plan, status or the gate", "orchestrator, workers"),
                  ("context_init", "Opens a hand-off: attempt, invocation_id, context", "orchestrator"),
                  ("context_get", "Returns the agent's task, skills, artifacts, id", "all agents"),
                  ("context_append", "Adds a note to the agent's own context", "workers"),
                  ("handoff_cancel", "Closes stale or abandoned hand-offs", "orchestrator"),
                  ("goal_update", "Replaces or amends the goal, keeps the old one", "orchestrator"),
                  ("interrupt_request", "Asks the run to stop; workers are refused", "human"),
                  ("run_resume", "Approves a pending goal and resumes the run", "human only"),
                  ("ws_run_command", "Runs a command in the Docker sandbox", "developer, tester")],
        "table_cols": [0.05, 0.25, 0.75],
        "table_step": 0.057,
        "table_font": 9.8,
        "table_mono": 0,
        "table_top": 0.785,
        "note": "File reads and writes use Copilot's built-in tools, checked by the PreToolUse hook (runtime/guard.py)",
        "script": "These are the eleven tools the harness MCP server provides. Most belong to the orchestrator: "
                  "run_start creates a run and its workspace, run_get_state shows where the run stands, "
                  "context_init opens a hand-off and returns the invocation id, handoff_cancel closes stale "
                  "ones, and goal_update changes the goal. Workers use context_get to read their task and "
                  "skills, context_append for notes, and run_update_state to log their own outcome. "
                  "interrupt_request and run_resume are for the human. ws_run_command runs a command for the "
                  "developer or tester in the Docker sandbox. Note what is not here: reading and writing files "
                  "uses Copilot's built-in tools, and a hook checks every such call.",
    },
    {
        "title": "The run loop",
        "flow": ["run_start", "run_get_state", "context_init", "delegate", "worker logs",
                 "gate"],
        "bullets": ["Order: ba -> architect -> developer -> reviewer -> tester",
                    "Reviewer or tester problems -> corrective task to developer (max_agent_attempts - 1 retries)",
                    "Each agent: at most max_agent_attempts delegations per run (harness.config.json)",
                    "Workers log their own outcome; the orchestrator logs only its decisions"],
        "script": "This is how a run flows. The orchestrator starts a run with the goal. Then, for each agent in "
                  "order, it does the same steps: read the run state, check for an interrupt and cancel any "
                  "stale hand-offs, open a hand-off with context_init, which returns an invocation id and reserves "
                  "an attempt, and finally delegate. The worker does its job and logs its own outcome against that "
                  "invocation id. If the reviewer or tester finds problems, the developer gets a corrective task, "
                  "within a limit. Each agent can be delegated only as many times per run as max_agent_attempts "
                  "in harness.config.json allows, currently three, which prevents endless loops. The run always "
                  "ends with a gate decision.",
    },
    {
        "title": "Hand-offs, interrupts and goal changes",
        "bullets": ["context_init opens a hand-off and returns an invocation_id",
                    "Workers pass it on every command, context append and log; the file guard checks writes against it",
                    "Stale hand-off (cancelled, goal changed, run not running) -> CANCELLED -> worker stops",
                    "Interrupt: stop button / Esc, or the interrupt_request tool",
                    "goal_update: old goal to goal_history, cancel stale hand-offs, replan from ba",
                    "Mode amend keeps the existing docs and updates them; cancelled attempts are refunded"],
        "script": "Real work changes direction, so the harness is built for it. Every delegation has an invocation "
                  "id. Workers send it with every command and log, and the file guard checks every file write against "
                  "the agent's open hand-off. If the hand-off has been cancelled, the goal version has moved on, or "
                  "the run is paused, the harness refuses with CANCELLED and the "
                  "worker stops cleanly. To interrupt, you press stop. To change the goal you simply "
                  "tell the orchestrator; it calls goal_update, keeps the old goal in history, cancels the stale "
                  "work and replans from the business analyst. Attempts lost to a cancellation are given back.",
    },
    {
        "title": "Run gates: nothing ships on vibes",
        "bullets": ["Every run ends with  shipped,  blocked  or  shipped_with_waiver",
                    "shipped: reviewer = approved AND tester = passed",
                    "Evidence must be for the current goal, after the latest developer delegation",
                    "shipped_with_waiver: accepts failures, needs a reason and a named human approver",
                    "If required agents cannot finish -> blocked",
                    "A run cannot become done without a gate (rules in harness.config.json)"],
        "script": "The gate is what makes this trustworthy. A run cannot just drift to done. It must end as "
                  "shipped, blocked, or shipped with a waiver. Shipped requires an approved review and passing "
                  "tests, and the evidence has to be fresh: for the current goal and after the developer's latest "
                  "change, so an old pass cannot be reused. A waiver is allowed, but it needs a written reason and "
                  "a named human approver, which is recorded. These rules live in the state module and the config "
                  "file, not in the prompt.",
    },
    {
        "title": "Safety and isolation",
        "bullets": ["Built-in file tools checked by a PreToolUse hook on each harness agent (runtime/guard.py)",
                    "Reads only in the run's folder; writes only in the agent's WRITE_POLICY path, live hand-off",
                    "Commands only in Docker: no network, read-only root, all capabilities dropped",
                    "Built-in terminal refused; non-root uid 65534, resource limits, no host fallback",
                    "Per-agent context with a token budget; old entries trimmed, never summarized",
                    "Atomic state writes and a readable run_log.md for audit"],
        "script": "On safety. Agents use Copilot's built-in file tools, but each harness agent declares a hook "
                  "that runs before every tool call. The hook's Python policy keeps reads inside the run's own "
                  "folder and allows writes only to the agent's own path while its hand-off is live; default chat "
                  "is not affected. The built-in terminal is refused. Commands never run on the host: they run in a Docker "
                  "container with no network, a read-only file system, all Linux capabilities dropped, a "
                  "non-root user and resource limits. If Docker is missing, the command is refused rather than "
                  "falling back to the host. Each agent sees only its own prompt, skills, task and chosen files, "
                  "within a token budget. And every step is written atomically to state and to a human-readable "
                  "log.",
    },
    {
        "title": "Live demo",
        "code": ["# one-time setup",
                 "pip install -r requirements.txt",
                 "docker build -t harness-runner:latest docker/",
                 "",
                 "# start (Copilot: pick the orchestrator agent | Claude Code:)",
                 "claude --agent orchestrator",
                 "> Build a CLI to-do app with add, list and done commands.",
                 "",
                 "# watch and steer: follow runs/<run_id>/run_log.md,",
                 "# press stop, then tell the orchestrator what changed",
                 "> Also add a 'remove' command.",
                 "",
                 "# results:  workspace/runs/<run_id>/{docs,src,tests}"],
        "script": "Let me show it working. Setup is two commands: install the Python dependencies and build the "
                  "sandbox image. I start the orchestrator and give it a goal: build a command-line to-do app. "
                  "Watch the run log: the analyst writes requirements, the architect the design, the developer the "
                  "code, then review and tests. Now I press stop, change my mind and ask for a remove command. The running "
                  "agent is refused at its next write, the orchestrator records the new goal and replans. At the "
                  "end you'll see the gate decision, and all the files in the run's workspace folder.",
    },
    {
        "title": "Honest limits",
        "bullets": ["Agent names and approver identities are self-declared, not authenticated",
                    "Delegation is cooperative: the client could skip context_init",
                    "Prompt files are advisory; the real safeguards are tool lists and Python checks",
                    "Copilot support for agent frontmatter (tools, hooks) varies by version",
                    "The file guard hook is a preview feature: it needs hooks enabled and a trusted folder",
                    "No memory beyond a run's own files"],
        "script": "I want to be clear about the limits. The harness stops mistakes, not a deliberately hostile "
                  "model: an agent declares its own name, and approvers are named, not authenticated. Delegation "
                  "itself is controlled by Copilot, so the server cannot force every call through context_init. "
                  "Support for agent settings varies between Copilot plugin versions, and the file guard relies on "
                  "Copilot hooks, a preview feature that must be enabled for the folder. And there is no long-term "
                  "memory beyond the files of a run.",
    },
    {
        "title": "Summary and next steps",
        "bullets": ["A disciplined agent team using the model you already have",
                    "Rules in code: write policy, sandbox, attempt limits, gates",
                    "Built for change: interrupts and goal updates are first-class",
                    "Next: plug in our own tools (replace workspace.py functions or add @tool)",
                    "Next: more skills, authenticated approvals, CI integration"],
        "closing": "Questions?",
        "script": "To sum up: Copilot Harness gives us a disciplined team of agents on top of the model we already "
                  "use, with the important rules enforced in code: who may write where, where commands run, how "
                  "many attempts are allowed, and what it takes to ship. It is designed for changing goals. Next "
                  "steps are to plug in our own internal tools, add more skills, and strengthen approvals. Thank "
                  "you; I'm happy to take questions.",
    },
]

PAGE_W, PAGE_H = 11.69, 8.27  # A4 landscape, inches
SLIDE_RECT = [0.04, 0.30, 0.92, 0.66]  # slide area (figure fraction)


def wrap(text, width):
    return "\n".join(textwrap.wrap(text, width))


def render_slide(pdf, n, s, total):
    fig = plt.figure(figsize=(PAGE_W, PAGE_H), facecolor=BG)

    # Slide frame
    ax = fig.add_axes(SLIDE_RECT)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((0, 0), 1, 1, boxstyle="round,pad=0,rounding_size=0.015",
                                fc=BG, ec="#d1d5db", lw=1.2, transform=ax.transAxes))
    ax.add_patch(plt.Rectangle((0, 0.985), 1, 0.015, fc=C_MCP[1], ec="none", transform=ax.transAxes))

    if n == 1:  # title slide
        ax.text(0.5, 0.64, s["title"], ha="center", fontsize=34, fontweight="bold", color=INK)
        ax.text(0.5, 0.53, s["subtitle"], ha="center", fontsize=15, color=C_MCP[1])
        for i, b in enumerate(s["bullets"]):
            ax.text(0.5, 0.38 - i * 0.075, b, ha="center", fontsize=11.5, color=MUTED)
    else:
        ax.text(0.04, 0.91, s["title"], ha="left", va="center", fontsize=21, fontweight="bold", color=INK)
        ax.plot([0.04, 0.2], [0.85, 0.85], color=C_MCP[1], lw=2.5)

        if s.get("diagram"):
            sub = fig.add_axes([SLIDE_RECT[0] + 0.01, SLIDE_RECT[1] + 0.005, SLIDE_RECT[2] - 0.02,
                                SLIDE_RECT[3] * 0.82])
            draw_architecture(sub)
            for t in sub.texts:  # shrink text to fit the smaller slide
                t.set_fontsize(t.get_fontsize() * 0.62)

        y = 0.75
        if s.get("flow"):
            steps = s["flow"]
            w, gap = 0.118, 0.014
            x0 = (1 - (len(steps) * w + (len(steps) - 1) * gap)) / 2
            for i, st_ in enumerate(steps):
                colors = C_ORCH if i < 4 else (C_AGENT if i < 6 else C_RT)
                box(ax, x0 + i * (w + gap), 0.62, w, 0.13, st_, "", colors, 9.5)
                if i:
                    arrow(ax, (x0 + i * (w + gap) - gap, 0.685), (x0 + i * (w + gap), 0.685), color=INK)
            ax.text(0.5, 0.57, "repeated for each agent", fontsize=8.5, color=MUTED, ha="center")
            y = 0.47

        if s.get("table"):
            rows = s["table"]
            cols = s.get("table_cols", [0.05, 0.22, 0.62])
            step = s.get("table_step", 0.093)
            size = s.get("table_font", 11.5)
            mono = s.get("table_mono", 2)
            top = s.get("table_top", 0.76)
            half = step * 0.38
            for r, row in enumerate(rows):
                ry = top - r * step
                if r == 0:
                    ax.add_patch(plt.Rectangle((0.04, ry - half), 0.92, 2 * half, fc=C_MCP[0], ec="none"))
                elif r % 2 == 0:
                    ax.add_patch(plt.Rectangle((0.04, ry - half), 0.92, 2 * half, fc="#f9fafb", ec="none"))
                for c, cell in enumerate(row):
                    ax.text(cols[c], ry, cell, va="center", fontsize=size,
                            fontweight="bold" if r == 0 or (c == 0 and mono != 0) else "normal",
                            color=C_MCP[1] if r == 0 else INK,
                            family="monospace" if c == mono and r else None)
            ax.text(0.05, 0.06, s["note"], fontsize=10.5, color=MUTED, style="italic")

        for b in s.get("bullets", []):
            ax.text(0.05, y, "•", fontsize=14, color=C_MCP[1], va="center")
            ax.text(0.075, y, b, fontsize=12.5, color=INK, va="center")
            y -= 0.095 if len(s["bullets"]) <= 5 else 0.098

        if s.get("code"):
            ax.add_patch(FancyBboxPatch((0.05, 0.05), 0.9, 0.75, boxstyle="round,pad=0,rounding_size=0.015",
                                        fc="#111827", ec="none"))
            for i, line in enumerate(s["code"]):
                color = "#9ca3af" if line.startswith("#") else ("#fbbf24" if line.startswith(">") else "#e5e7eb")
                ax.text(0.08, 0.76 - i * 0.05, line, family="monospace", fontsize=10.5, color=color, va="center")

        if s.get("closing"):
            ax.text(0.5, 0.1, s["closing"], ha="center", fontsize=20, fontweight="bold", color=C_MCP[1])

    fig.text(SLIDE_RECT[0] + SLIDE_RECT[2] - 0.008, SLIDE_RECT[1] + 0.012, f"{n} / {total}", ha="right",
             fontsize=8, color=MUTED, zorder=10)

    # Speaker script
    fig.text(0.04, 0.265, "SPEAKER SCRIPT", fontsize=9, fontweight="bold", color=C_MCP[1])
    words = len(s["script"].split())
    fig.text(0.96, 0.265, f"~{max(1, round(words / 130 * 60))} s", fontsize=8.5, color=MUTED, ha="right")
    fig.add_artist(plt.Line2D([0.04, 0.96], [0.255, 0.255], color="#e5e7eb", lw=1))
    fig.text(0.04, 0.235, wrap(s["script"], 138), fontsize=10.5, color=INK, va="top", linespacing=1.5)

    pdf.savefig(fig, facecolor=BG)
    plt.close(fig)


def build_pdf():
    path = OUT / "copilot-harness-presentation.pdf"
    with PdfPages(path) as pdf:
        for i, s in enumerate(SLIDES, 1):
            render_slide(pdf, i, s, len(SLIDES))
        d = pdf.infodict()
        d["Title"] = "Copilot Harness - Presentation"
        d["Subject"] = "Slides with speaker script"
    return path


if __name__ == "__main__":
    save_diagram()
    p = build_pdf()
    total_words = sum(len(s["script"].split()) for s in SLIDES)
    print(f"wrote {OUT / 'architecture.png'}, {OUT / 'architecture.svg'}, {p}")
    print(f"{len(SLIDES)} slides, ~{total_words / 130:.1f} min of speaking")
