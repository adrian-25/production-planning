"""Command line for the tool layer.  python -m moz_planner <command> ...

Every command prints JSON. Commands that change something or start a run need --user NAME (checked against config/roles.json); the CLI
trusts the typed name until Phase 3 adds real login, so treat it as a shared-terminal convenience, not security.
"""
import argparse
import json
import sys

from . import audit
from .tools import apply_changes as ac
from .tools import build_input as bi
from .tools import compare_runs as cr
from .tools import inspect_input as ii
from .tools import query_output as qo
from .tools import run_solver as rs
from .tools import validate_input as vi


def _p(x):
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(x, indent=2, default=str, ensure_ascii=False))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="moz_planner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("inspect"); s.add_argument("input")
    s = sub.add_parser("validate"); s.add_argument("input")
    s = sub.add_parser("propose"); s.add_argument("input"); s.add_argument("changes_json", help="path to a JSON list of changes"); s.add_argument("--user", required=True); s.add_argument("--reason", required=True)
    s = sub.add_parser("apply"); s.add_argument("change_set"); s.add_argument("--user", required=True)
    s = sub.add_parser("reject"); s.add_argument("change_set"); s.add_argument("--user", required=True); s.add_argument("--why", required=True)
    s = sub.add_parser("run"); s.add_argument("input"); s.add_argument("--name", required=True); s.add_argument("--mode", default="both"); s.add_argument("--preview", action="store_true"); s.add_argument("--user", required=True)
    s = sub.add_parser("query"); s.add_argument("output"); s.add_argument("sheet"); s.add_argument("--filter", action="append", default=[], help="Column:op:value"); s.add_argument("--columns"); s.add_argument("--limit", type=int, default=50); s.add_argument("--rows", help="a-b for raw sheets")
    s = sub.add_parser("compare"); s.add_argument("before"); s.add_argument("after")
    s = sub.add_parser("build"); s.add_argument("psi"); s.add_argument("previous"); s.add_argument("out"); s.add_argument("--user", required=True); s.add_argument("--first-month"); s.add_argument("--fy-start-year", type=int)
    s = sub.add_parser("audit"); s.add_argument("--last", type=int, default=20); s.add_argument("--verify", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "inspect":
            _p(ii.inspect_input(a.input))
        elif a.cmd == "validate":
            _p(vi.validate_input(a.input))
        elif a.cmd == "propose":
            _p(ac.propose_changes(a.input, json.load(open(a.changes_json, encoding="utf-8")), a.user, a.reason))
        elif a.cmd == "apply":
            _p(ac.apply_changes(a.change_set, a.user))
        elif a.cmd == "reject":
            _p(ac.reject_changes(a.change_set, a.user, a.why))
        elif a.cmd == "run":
            _p(rs.run_solver(a.input, a.mode, a.name, a.user, preview=a.preview))
        elif a.cmd == "query":
            fl = []
            for f in a.filter:
                c, op, v = f.split(":", 2)
                fl.append({"column": c, "op": op, "value": v})
            _p(qo.query_output(a.output, a.sheet, fl, a.columns.split(",") if a.columns else None, a.limit, tuple(int(x) for x in a.rows.split("-")) if a.rows else None))
        elif a.cmd == "compare":
            _p(cr.compare_runs(a.before, a.after))
        elif a.cmd == "build":
            _p(bi.build_input(a.psi, a.previous, a.out, a.user, a.first_month, a.fy_start_year))
        elif a.cmd == "audit":
            _p({"chain": audit.verify(), "events": audit.read(a.last)})
    except (ac.Refused, rs.RunRefused, bi.BuildRefused, qo.QueryError) as e:
        _p({"refused": str(e)})
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
