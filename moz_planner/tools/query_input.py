"""query_input: read rows of an INPUT workbook sheet with filters (header row 3). Read-only. Used to find the current ('old') value before a change."""
from typing import Any

from .. import config, xl
from .query_output import MAX_ROWS, QueryError, _cap, _match


def query_input(path, sheet, filters=None, columns=None, limit=50, unbounded=False) -> dict:
    wb = xl.load(path, True)
    if sheet not in config.INPUT_SHEETS or sheet not in wb.sheetnames:
        raise QueryError(f"no input sheet {sheet!r}; input sheets: {config.INPUT_SHEETS}")
    ws = wb[sheet]
    hm = xl.header_map(ws)
    for f in filters or []:
        if f["column"] not in hm:
            raise QueryError(f"no column {f['column']!r} in {sheet}; columns: {list(hm)}")
    if columns and any(c not in hm for c in columns):
        raise QueryError(f"unknown column in {columns}; columns: {list(hm)}")
    cols = columns or list(hm)
    limit = max(1, int(limit)) if unbounded else max(1, min(int(limit), MAX_ROWS))
    rows: list[Any] = []
    matched = 0
    for r in range(4, ws.max_row + 1):
        if ws.cell(r, 1).value is None:
            continue
        if all(_match(ws.cell(r, hm[f["column"]]).value, f.get("op", "eq"), f["value"]) for f in (filters or [])):
            matched += 1
            if len(rows) < limit:
                rows.append({"row": r, **{c: ws.cell(r, hm[c]).value for c in cols}})
    res = {"path": str(path), "sheet": sheet, "header_row": 3, "columns": list(hm), "out_columns": cols, "matched": matched, "returned": len(rows),
           "truncated": matched > len(rows), "rows": rows}
    return res if unbounded else _cap(res)
