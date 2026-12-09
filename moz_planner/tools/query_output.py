"""query_output: read a named sheet of an OUTPUT workbook with filters. Read-only; never loads a whole workbook into the model's context.

Table sheets (header in row 5, column A is a gutter) support filters/columns/limit. Free-layout sheets (Dashboard, Run_Metadata, Dash_Data,
Executive_Summary, Read_Me, Index, Team_Dashboard) are read as raw rows with row_range.
Filter: {"column": "Bucket", "op": "contains", "value": "RM/PM"}; ops: eq, ne, contains, gt, ge, lt, le, in.
"""
import json
import openpyxl

from .. import config

TABLE_SHEETS = {"Concern_Center", "Loss_Explainer", "Material_Bottlenecks", "Capacity_Plan", "Overtime_Plan", "Line_Utilisation", "Line_Production",
                "Cover_Bands", "Capacity_Traceability", "Frozen_Zone_Drops", "FG_Production_Plan", "FG_Plan_PSI", "FG_Plan_PSI_Product", "Plant_Schedule",
                "Material_Feasibility", "Component_Traceability"}
RAW_SHEETS = {"Dashboard", "Run_Metadata", "Dash_Data", "Executive_Summary", "Read_Me", "Index", "Team_Dashboard"}
MATERIAL_SHEETS = {"Material_Bottlenecks", "Material_Feasibility", "Component_Traceability", "Frozen_Zone_Drops"}
MAX_ROWS, MAX_CHARS = 500, 60000

_cache: dict = {}


class QueryError(Exception):
    pass


def _wb(path):
    import os
    key = (str(path), os.path.getmtime(path))
    if key not in _cache:
        _cache.clear()
        _cache[key] = openpyxl.load_workbook(path, data_only=True, read_only=True)
    return _cache[key]


def _norm(v):
    if isinstance(v, float) and v == int(v):
        v = int(v)
    return str(v).strip().upper() if v is not None else ""


def _match(cell, op, val):
    if op in ("eq", "ne", "contains", "in"):
        c = _norm(cell)
        if op == "eq":
            return c == _norm(val)
        if op == "ne":
            return c != _norm(val)
        if op == "contains":
            return _norm(val) in c
        return c in {_norm(x) for x in val}
    try:
        a, b = float(cell), float(val)
    except (TypeError, ValueError):
        return False
    return {"gt": a > b, "ge": a >= b, "lt": a < b, "le": a <= b}[op]


def query_output(path, sheet, filters=None, columns=None, limit=50, row_range=None, unbounded=False) -> dict:
    """unbounded=True (Excel export only): no 500-row / character cap. The chat path never sets it."""
    wb = _wb(path)
    if sheet.startswith("IN_"):
        raise QueryError("IN_* sheets are copies of the input; read the input workbook with inspect_input instead")
    if sheet not in wb.sheetnames:
        raise QueryError(f"no sheet {sheet!r}; sheets: {wb.sheetnames}")
    ws = wb[sheet]
    limit = max(1, int(limit)) if unbounded else max(1, min(int(limit), MAX_ROWS))
    res = {"path": str(path), "sheet": sheet}
    if sheet in MATERIAL_SHEETS:
        res["banner"] = config.MATERIAL_BANNER
    if sheet in RAW_SHEETS or sheet not in TABLE_SHEETS:
        a, b = row_range or (1, 60)
        rows = []
        for i, r in enumerate(ws.iter_rows(min_row=a, max_row=min(b, a + 400), values_only=True), a):
            v = [(j + 1, x) for j, x in enumerate(r) if x is not None]
            if v:
                rows.append({"row": i, "cells": {openpyxl.utils.get_column_letter(j): x for j, x in v}})
        res.update(kind="raw", row_range=[a, min(b, a + 400)], rows=rows)
        return _cap(res)
    hdr_row = 5
    hdr = {}
    for j, c in enumerate(next(ws.iter_rows(min_row=hdr_row, max_row=hdr_row, values_only=True)), 1):
        if c is not None:
            hdr[str(c).strip()] = j - 1
    for f in filters or []:
        if f["column"] not in hdr:
            raise QueryError(f"no column {f['column']!r} in {sheet}; columns: {list(hdr)}")
    if columns:
        bad = [c for c in columns if c not in hdr]
        if bad:
            raise QueryError(f"no column(s) {bad} in {sheet}; columns: {list(hdr)}")
    out_cols = columns or list(hdr)
    rows, matched = [], 0
    for i, r in enumerate(ws.iter_rows(min_row=hdr_row + 1, values_only=True), hdr_row + 1):
        if all(x is None for x in r):
            continue
        if all(_match(r[hdr[f["column"]]] if hdr[f["column"]] < len(r) else None, f.get("op", "eq"), f["value"]) for f in (filters or [])):
            matched += 1
            if len(rows) < limit:
                rows.append({"row": i, **{c: (r[hdr[c]] if hdr[c] < len(r) else None) for c in out_cols}})
    res.update(kind="table", header_row=hdr_row, columns=list(hdr), out_columns=out_cols, matched=matched, returned=len(rows), truncated=matched > len(rows), rows=rows)
    return res if unbounded else _cap(res)


def _cap(res):
    s = json.dumps(res, default=str)
    while len(s) > MAX_CHARS and res.get("rows"):
        res["rows"] = res["rows"][: max(1, len(res["rows"]) // 2)]
        res["truncated"] = True
        res["returned"] = len(res["rows"])
        s = json.dumps(res, default=str)
    return res
