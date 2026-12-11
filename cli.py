"""Human-side CLI over the same runtime: start, status, log, interrupt, update-goal, resume,
cancel-handoff.

  python cli.py start "Build a CLI to-do app"
  python cli.py start "Add due dates" --from-run run-20261210-101500-ab12
  python cli.py log
  python cli.py interrupt --reason "scope changed"
  python cli.py update-goal "Build a to-do app with due dates" --reason "new requirement"
  python cli.py resume --approver subham
  python cli.py cancel-handoff --reason "worker crashed"   # unblocks the file guard
"""
from __future__ import annotations

import argparse
import json
import sys

from runtime import handoff as ho
from runtime import state as st
from runtime import workspace as ws


def print_log(state: dict) -> None:
    print(f"Run {state['run_id']}  status={state['status']}  goal v{state['goal']['version']}: "
          f"{state['goal']['text']}")
    if state["pending_goal"]:
        print(f"  pending goal v{state['pending_goal']['version']}: {state['pending_goal']['text']}")
    for e in state["log"]:
        print(f"{e['seq']:>3} {e['ts']} {e['agent']:<12} [{e['status']}] ({e['input_source']}) "
              f"{e['task']} -> {e['result'][:100]}")
    if state["gate"]:
        g = state["gate"]
        print(f"GATE: {g['decision']} by {g['approver']} - {g['reason']}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="harness")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("goal"); s.add_argument("--by", default="user")
    s.add_argument("--from-run", help="start from a copy of this run's workspace files")
    for name in ("status", "log"):
        c = sub.add_parser(name); c.add_argument("--run")
    i = sub.add_parser("interrupt"); i.add_argument("--run"); i.add_argument("--reason", default="")
    i.add_argument("--by", default="user")
    g = sub.add_parser("update-goal"); g.add_argument("goal"); g.add_argument("--run")
    g.add_argument("--by", default="user"); g.add_argument("--mode", default="replace")
    g.add_argument("--reason", default="")
    r = sub.add_parser("resume"); r.add_argument("--run"); r.add_argument("--approver", required=True)
    h = sub.add_parser("cancel-handoff"); h.add_argument("--run"); h.add_argument("--agent")
    h.add_argument("--reason", required=True)
    a = p.parse_args(argv)

    try:
        if a.cmd == "start":
            if a.from_run:
                st.load(a.from_run)  # must be a real run
                ws.run_root(a.from_run)
            rid = st.create_run(a.goal, a.by, a.from_run)["run_id"]
            ws.init_run_workspace(rid, a.from_run)
            print(rid)
            return 0
        rid = st.resolve_run_id(getattr(a, "run", None))
        if a.cmd == "status":
            print(json.dumps(st.summary(st.load(rid)), indent=2))
        elif a.cmd == "log":
            print_log(st.load(rid))
        elif a.cmd == "interrupt":
            st.request_interrupt(rid, a.by, a.reason); print("interrupt requested")
        elif a.cmd == "update-goal":
            new = st.update_goal(rid, a.goal, a.by, a.mode, a.reason)
            print(f"goal v{new['goal']['version']} applied; run continues" if new["status"] == "running"
                  else "new goal proposed; awaiting approval (run: cli.py resume --approver NAME)")
        elif a.cmd == "resume":
            st.resume(rid, a.approver); print("resumed")
        elif a.cmd == "cancel-handoff":
            done = ho.cancel(rid, a.reason, agent=a.agent)
            print(json.dumps(done, indent=2) if done else "no open hand-offs")
    except (st.StateError, ws.WorkspaceError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
