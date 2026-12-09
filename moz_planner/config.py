"""Paths, roles and the editable-cell allowlist. Nothing here touches the solver."""
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOLVER_DIR = ROOT / "solver"
SOLVER_FILE = SOLVER_DIR / "moz_rsa_solver_lines.py"
BUILDER_FILE = SOLVER_DIR / "build_moz_rsa_input.py"
RUNS_DIR = ROOT / "runs"
CHANGESETS_DIR = RUNS_DIR / "changesets"
INPUTS_DIR = RUNS_DIR / "inputs"
RUN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}")     # starts with a letter or digit: never ".", ".." or a hidden name
_CHANGESET_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")


def changeset_path(change_set_id: object) -> pathlib.Path | None:
    """The file of a change set, or None when the text is not a change-set id. An id is only ever 8 digits, 6 digits and 6 hex characters;
    anything else (a path, "..", a backslash) never reaches the file system, so a request cannot read or write outside runs/changesets."""
    if not isinstance(change_set_id, str) or not _CHANGESET_ID.fullmatch(change_set_id):
        return None
    return CHANGESETS_DIR / f"{change_set_id}.json"
OUTPUTS_DIR = RUNS_DIR / "outputs"
AUDIT_FILE = RUNS_DIR / "audit.jsonl"
PYTHON = sys.executable

MATERIAL_BANNER = ("Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - "
                   "NOT A RE-OPTIMIZED PROCUREMENT PLAN")

INPUT_SHEETS = ["Read_Me", "Run_Control", "SKU_Master", "Demand_Forecast", "Opening_Inventory_FG", "BOM",
                "Material_Master", "MP_Capacity", "Plant_Capacity", "Plant_PPP", "Plant_Manpower",
                "Production_Minimums", "Material_Policy", "Plan_Policy", "Input_Checks", "Line_Types",
                "Line_Capacity", "Overtime"]


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def solver_pinned_ok() -> tuple[bool, str]:
    """The solver is a black box: the vendored copy must match the recorded hash."""
    want = {}
    for line in (SOLVER_DIR / "SHA256SUMS").read_text().splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            want[name.strip().lstrip("*")] = digest
    got = sha256_file(SOLVER_FILE)
    ref = want.get("solver/" + SOLVER_FILE.name) or want.get(SOLVER_FILE.name)
    return got == ref, got


def load_roles() -> dict:
    return json.loads((ROOT / "config" / "roles.json").read_text(encoding="utf-8"))


def role_of(user: str) -> str:
    return load_roles()["users"].get(str(user).strip().lower(), "viewer")


def can(user: str, permission: str) -> bool:
    cfg = load_roles()
    return permission in cfg["permissions"].get(role_of(user), [])


def policy() -> dict:
    p = ROOT / "config" / "policy.json"
    base = {"allow_self_approval": False, "approval_timeout_s": 900}
    if p.exists():
        base.update(json.loads(p.read_text(encoding="utf-8")))
    return base


def allow_self_approval() -> bool:
    """A requester may not approve their own request unless policy says so (the demo harness sets MOZ_ALLOW_SELF_APPROVAL=1 and is logged as such)."""
    import os
    return os.environ.get("MOZ_ALLOW_SELF_APPROVAL") == "1" or bool(policy()["allow_self_approval"])


def load_editable() -> dict:
    return json.loads((ROOT / "config" / "editable_cells.json").read_text(encoding="utf-8"))


def editable_rule(sheet: str, column: str, key_values: dict | None = None):
    """Return the allowlist rule that covers (sheet, column), or None."""
    for rule in load_editable()["rules"]:
        if rule["sheet"] != sheet:
            continue
        for pat in rule["columns"]:
            ok = re.fullmatch(pat[6:], column) if pat.startswith("regex:") else pat == column
            if ok:
                return rule
    return None
