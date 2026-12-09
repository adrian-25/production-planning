"""Small workbook helpers shared by the tools. Mirrors how the solver reads the input (header row 3, data from row 4)."""
import calendar
import functools
import re

import openpyxl

MON = {m: i for i, m in enumerate(calendar.month_abbr) if m}
MONTH_HDR = re.compile(r"^\s*([A-Za-z]{3})[A-Za-z]*\s+(\d{4})\s*$")      # same pattern the solver uses for Demand_Forecast


@functools.lru_cache(maxsize=8)
def _load(path: str, mtime: float, data_only: bool):
    return openpyxl.load_workbook(path, data_only=data_only)


def load(path, data_only=True):
    """Cached load (keyed by path + mtime). Do not mutate the returned workbook; use load_fresh for edits."""
    import os
    p = str(path)
    return _load(p, os.path.getmtime(p), data_only)


def load_fresh(path, data_only=False):
    return openpyxl.load_workbook(str(path), data_only=data_only)


def header_map(ws, row=3) -> dict:
    return {str(ws.cell(row, c).value).strip(): c for c in range(1, ws.max_column + 1) if ws.cell(row, c).value is not None}


def horizon(ws_demand) -> tuple[list[tuple[int, int]], list[tuple[int, object]]]:
    """(months, stray) from the Demand_Forecast header row exactly like the solver: month columns from C until the first non-month header.
    stray = non-empty header cells after that point (column index, value)."""
    months, stray, stopped = [], [], False
    for c in range(3, ws_demand.max_column + 1):
        v = ws_demand.cell(3, c).value
        if v is None:
            continue
        m = MONTH_HDR.match(str(v))
        if not stopped and m and m.group(1).title() in MON:
            months.append((int(m.group(2)), MON[m.group(1).title()]))
        else:
            stopped = True
            stray.append((c, v))
    return months, stray


def month_abbr(m: int) -> str:
    return calendar.month_abbr[m]


def table(ws, header_row=3, first_data_row=None):
    """List of (row_number, {header: value}) for rows that have a value in column A."""
    hdr = {c: str(ws.cell(header_row, c).value).strip() for c in range(1, ws.max_column + 1) if ws.cell(header_row, c).value is not None}
    out = []
    for r in range(first_data_row or header_row + 1, ws.max_row + 1):
        if ws.cell(r, 1).value is None:
            continue
        out.append((r, {h: ws.cell(r, c).value for c, h in hdr.items()}))
    return out


def is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def int_like(v) -> bool:
    """A SAP/material code: an int, or a float with no fraction. A numeric-looking string is NOT int-like (that is the bug we catch)."""
    return (isinstance(v, int) and not isinstance(v, bool)) or (isinstance(v, float) and v == int(v))
