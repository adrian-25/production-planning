"""build_input: wraps build_moz_rsa_input.py (PSI .xlsb + last month's input -> new input) and VERIFIES what carried forward.

The builder has not been run since v1.3 and no December PSI exists yet, so this wrapper has been tested only on its refusal paths and on
verify_carry_forward() with workbooks I have; the builder itself was NOT run end to end by me.
Known defect (not fixed here, needs approval): the builder rewrites BOM with 7 columns and so drops the planner's To_Not_Constrain markers.
verify_carry_forward() reports that as an ERROR so the new input is never used silently.
"""
import pathlib
import subprocess

from .. import audit, config, xl
from .validate_input import validate_input


class BuildRefused(Exception):
    pass


def _markers(path):
    ws = xl.load(path, True)["BOM"]
    hm = xl.header_map(ws)
    c = next((c for h, c in hm.items() if "constrain" in h.lower()), None)
    if c is None:
        return None, 0
    n = sum(1 for r in range(4, ws.max_row + 1) if ws.cell(r, 1).value is not None and str(ws.cell(r, c).value or "").strip() != "")
    return c, n


def _sheet_rows(path, sheet):
    ws = xl.load(path, True)[sheet]
    return [tuple(ws.cell(r, c).value for c in range(1, ws.max_column + 1)) for r in range(3, ws.max_row + 1) if ws.cell(r, 1).value is not None]


def verify_carry_forward(previous, new) -> list[dict]:
    """Planner-owned content that must survive a month-on-month build."""
    F = []
    def add(sev, msg):
        F.append({"severity": sev, "message": msg})

    # cover bands + Plan_Policy
    pa = {r["Parameter"]: r["Value"] for _, r in xl.table(xl.load(previous, True)["Plan_Policy"])}
    pb = {r["Parameter"]: r["Value"] for _, r in xl.table(xl.load(new, True)["Plan_Policy"])}
    for k, v in pa.items():
        if k not in pb:
            add("ERROR", f"Plan_Policy row {k} did not carry forward")
        elif pb[k] != v:
            add("ERROR", f"Plan_Policy {k}: {v!r} -> {pb[k]!r}")
    # sheets that must be identical
    for sheet in ("Line_Types", "Line_Capacity", "Overtime", "Plant_Manpower", "Production_Minimums"):
        if _sheet_rows(previous, sheet) != _sheet_rows(new, sheet):
            add("ERROR", f"{sheet} differs from the previous input (it is planner-owned and must carry forward unchanged)")
    # SKU_Master plant flag columns
    ha, hb = xl.header_map(xl.load(previous, True)["SKU_Master"]), xl.header_map(xl.load(new, True)["SKU_Master"])
    for p in ("BML", "BEIRA", "NAMPULA"):
        if p in ha and p not in hb:
            add("ERROR", f"SKU_Master plant column {p} is missing in the new input")
    # BOM To_Not_Constrain
    ca, na = _markers(previous)
    cb, nb = _markers(new)
    if ca is not None and cb is None:
        add("ERROR", f"BOM To_Not_Constrain column ({na} markers in the previous input) is missing in the new input: those components would become constrained again")
    elif ca is not None and nb < na:
        add("ERROR", f"BOM To_Not_Constrain markers fell from {na} to {nb}")
    # Material_Policy rows other than Plan_Start_Date
    ma = {r["Parameter"]: r["Value"] for _, r in xl.table(xl.load(previous, True)["Material_Policy"])}
    mb = {r["Parameter"]: r["Value"] for _, r in xl.table(xl.load(new, True)["Material_Policy"])}
    for k, v in ma.items():
        if k != "Plan_Start_Date" and mb.get(k) != v:
            add("WARN", f"Material_Policy {k}: {v!r} -> {mb.get(k)!r}")
    return F


def build_input(psi_path, previous_input, out_path, approved_by: str, first_month: str | None = None, fy_start_year: int | None = None) -> dict:
    if not config.can(approved_by, "build_input"):
        audit.log("refuse", approved_by, tool="build_input", why="role")
        raise BuildRefused(f"{approved_by!r} may not approve an input build")
    if not psi_path or not pathlib.Path(psi_path).exists():
        audit.log("refuse", approved_by, tool="build_input", why="no PSI file", psi=str(psi_path))
        raise BuildRefused("No PSI workbook was provided. Nothing is built from a made-up PSI (for a test input use scripts/make_synthetic_dec_input.py).")
    if str(psi_path).lower().endswith(".xlsb") is False:
        raise BuildRefused("the builder reads a .xlsb PSI")
    psi_path, previous_input, out_path = (str(pathlib.Path(x).resolve()) for x in (psi_path, previous_input, out_path))
    cmd = [config.PYTHON, "-I", "-X", "utf8", str(config.BUILDER_FILE), psi_path, previous_input, out_path]
    if first_month:
        cmd += ["--first-month", first_month]
    if fy_start_year:
        cmd += ["--fy-start-year", str(fy_start_year)]
    audit.log("build_start", approved_by, psi=str(psi_path), previous=str(previous_input), out=str(out_path), cmd=cmd[3:])
    cp = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)  # noqa: S603 - fixed argv list, no shell, paths validated by safe_path
    if cp.returncode != 0:
        audit.log("build_failed", approved_by, stderr=cp.stderr[-1500:])
        raise BuildRefused("builder failed:\n" + cp.stderr[-1500:] + cp.stdout[-500:])
    carry = verify_carry_forward(previous_input, out_path)
    val = validate_input(out_path)
    res = {"output": str(out_path), "builder_stdout": cp.stdout[-2000:], "carry_forward": carry, "validation": {"ok": val["ok"], "counts": val["counts"]},
           "ok": val["ok"] and not any(f["severity"] == "ERROR" for f in carry)}
    audit.log("build_done", approved_by, out=str(out_path), ok=res["ok"], carry_errors=[f["message"] for f in carry if f["severity"] == "ERROR"])
    return res
