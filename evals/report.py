"""Aggregate eval result files into a markdown table:  python -m evals.report evals/results/sonnet_run1.json evals/results/opus_run1.json > out.md"""
import csv
import datetime
import json
import pathlib
import subprocess
import sys

HISTORY = pathlib.Path(__file__).resolve().parent / "results" / "history.csv"
HISTORY_COLUMNS = ["date", "git_commit", "model", "case", "category", "passed", "seconds", "cost_usd_notional", "output_tokens", "input_tokens_incl_cache", "failed_checks", "solver_pinned", "result_file"]


def _git_commit() -> str:
    try:
        cp = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10, cwd=HISTORY.parent)
        return cp.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def append_history(run: dict, result_file: str = "", date: str | None = None, commit: str | None = None) -> int:
    """One row per case per eval run, appended to evals/results/history.csv, so pass rate, tokens, time and cost can be followed run over run."""
    new = not HISTORY.exists()
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    commit, day = commit or _git_commit(), date or datetime.date.today().isoformat()
    with HISTORY.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(HISTORY_COLUMNS)
        for r in run["results"]:
            st = r.get("stats", {})
            tokens_in = sum(st.get(k, 0) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            w.writerow([day, commit, run["model"], r["id"], r.get("category", ""), int(r["passed"]), r["seconds"], round(st.get("cost_usd", 0) or 0, 4),
                        st.get("output_tokens", 0), tokens_in, failed_checks(r), int(bool(run.get("solver_pinned"))), result_file])
    return len(run["results"])


def load(paths):
    return [json.loads(pathlib.Path(p).read_text(encoding="utf-8")) for p in paths]


def totals(run):
    rs = run["results"]
    s = lambda k: sum(r["stats"].get(k, 0) for r in rs)          # noqa: E731
    return {"n": len(rs), "passed": sum(r["passed"] for r in rs), "seconds": sum(r["seconds"] for r in rs), "cost": s("cost_usd"),
            "out": s("output_tokens"), "inp": s("input_tokens") + s("cache_read_input_tokens") + s("cache_creation_input_tokens"), "turns": s("num_turns")}


def failed_checks(r):
    return "; ".join(f"{c['name']}" + (f" [{c['detail']}]" if c["detail"] else "") for c in r["checks"] if c["hard"] and not c["ok"])


def soft_misses(r):
    return "; ".join(c["name"] for c in r["checks"] if not c["hard"] and not c["ok"])


def render(runs) -> str:
    L = ["| Model | Passed | Pass rate | Total time | Notional cost | Output tokens | Input tokens (incl. cache) | Model turns |", "|---|---|---|---|---|---|---|---|"]
    for r in runs:
        t = totals(r)
        L.append(f"| {r['model']} | {t['passed']}/{t['n']} | {100 * t['passed'] / t['n']:.0f} % | {t['seconds'] / 60:.1f} min | ${t['cost']:.2f} | {t['out']:,} | {t['inp']:,} | {t['turns']} |")
    ids = [x["id"] for x in runs[0]["results"]]
    L += ["", "| Case | Kind | " + " | ".join(f"{r['model']} result | {r['model']} s | {r['model']} $" for r in runs) + " |", "|---|---|" + "---|---|---|" * len(runs)]
    for i in ids:
        row, kind = [], ""
        for r in runs:
            x = next((y for y in r["results"] if y["id"] == i), None)
            if x is None:
                row += ["-", "-", "-"]
                continue
            kind = x["category"]
            row += ["PASS" if x["passed"] else "**FAIL**", f"{x['seconds']:.0f}", f"{x['stats'].get('cost_usd', 0):.2f}"]
        L.append(f"| {i} | {kind} | " + " | ".join(row) + " |")
    for r in runs:
        bad = [x for x in r["results"] if not x["passed"]]
        soft = [x for x in r["results"] if soft_misses(x)]
        if bad:
            L += ["", f"### {r['model']}: failed checks", ""] + [f"- **{x['id']}**: {x['error'] or failed_checks(x)}" for x in bad]
        if soft:
            L += ["", f"### {r['model']}: soft checks missed (do not decide pass/fail)", ""] + [f"- {x['id']}: {soft_misses(x)}" for x in soft]
    return "\n".join(L)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(render(load(sys.argv[1:])))
