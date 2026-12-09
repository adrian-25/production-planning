"""Reading solver runs. Everything shown comes from the solver's own outputs; nothing is recomputed here."""
import functools
import pathlib

from moz_planner import summary
from moz_planner.agent.session import GateError, registry, resolve_run
from moz_planner.tools import compare_runs as cr
from moz_planner.tools import query_output as qo


def list_runs() -> list[dict]:
    rows = []
    for name, modes in registry().items():
        for mode, e in modes.items():
            rows.append({"run": f"{name}/{mode}", "name": name, "mode": mode, "kind": e["kind"], "input": e.get("input"),
                         "seconds": e.get("seconds"), "has_workbook": e["kind"] == "full"})
    return rows


@functools.lru_cache(maxsize=32)
def _summarize(path: str, mtime: float) -> dict:
    return summary.summarize_output(path)


def run_summary(run: str) -> dict:
    ref = resolve_run(run)
    if isinstance(ref, dict):
        return {"kind": "preview", "summary": ref, "note": "Preview run: summary only, no workbook and no cause buckets. Confirm with a full run."}
    p = pathlib.Path(ref)
    return {"kind": "full", "summary": _summarize(str(p), p.stat().st_mtime)}


def run_sheet(run: str, sheet: str, filters=None, columns=None, limit: int = 50, row_from=None, row_to=None) -> dict:
    ref = resolve_run(run)
    if isinstance(ref, dict):
        raise GateError("that run is a preview (no workbook)")
    return qo.query_output(ref, sheet, filters, columns, limit, (row_from, row_to) if row_from else None)


def workbook_path(run: str) -> pathlib.Path:
    ref = resolve_run(run)
    if isinstance(ref, dict):
        raise GateError("that run is a preview (no workbook to download)")
    return pathlib.Path(ref)


def compare(before: str, after: str, label_before: str = "before", label_after: str = "after") -> dict:
    return cr.compare_runs(resolve_run(before), resolve_run(after), label_before, label_after)
