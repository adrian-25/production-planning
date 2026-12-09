"""Subprocess entry point for PREVIEW runs: the solver's own read_input / run_mode, without write_output.
usage: python -I -X utf8 solver_runner.py <input.xlsx> <both|constrained|unconstrained> <summary.json>
Imports the vendored solver unmodified. Fresh process every time because the solver keeps state in module globals."""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "solver"))
sys.path.insert(0, str(ROOT))
import moz_rsa_solver_lines as S                     # noqa: E402
from moz_planner.summary import summarize_objects    # noqa: E402


def main():
    inp, mode, out = sys.argv[1:4]
    D = S.read_input(inp)
    res_all = {}
    if mode in ("both", "unconstrained"):
        r, m = S.run_mode(D, inp, None, False)
        res_all["unconstrained"] = summarize_objects(S, D, r, m)
    if mode in ("both", "constrained"):
        r, m = S.run_mode(D, inp, None, True)
        res_all["constrained"] = summarize_objects(S, D, r, m)
    pathlib.Path(out).write_text(json.dumps(res_all, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
