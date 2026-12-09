import json
import shutil

import openpyxl
import pytest

from conftest import NOV_IN
from moz_planner import audit, config
from moz_planner.tools import apply_changes as ac

COMP = 10010186       # ACRA3 #33


def change(**kw):
    base = {"sheet": "Material_Master", "key": {"Component": COMP}, "column": "Receipts_Dec", "old": 0, "new": 5000,
            "reason": "supplier confirmed 5,000 for December", "source": "user_stated"}
    base.update(kw)
    return base


def cell(path, sheet, key_col, key, col):
    ws = openpyxl.load_workbook(path, data_only=True)[sheet]
    hm = {str(c.value): c.column for c in ws[3] if c.value}
    for r in range(4, ws.max_row + 1):
        if ws.cell(r, hm[key_col]).value == key:
            return ws.cell(r, hm[col]).value


def test_propose_then_apply_writes_new_version_and_keeps_original(sandbox):
    sha = config.sha256_file(NOV_IN)
    cs = ac.propose_changes(NOV_IN, [change()], "valter", "test")
    assert cs["status"] == "pending" and not cs["errors"]
    assert cs["diff"][0]["old"] == 0 and cs["diff"][0]["new"] == 5000
    assert not config.INPUTS_DIR.exists() or not list(config.INPUTS_DIR.glob("*"))      # proposing writes no input
    done = ac.apply_changes(cs["id"], "punyadeep")
    assert done["status"] == "applied"
    out = done["output_path"]
    assert out.endswith("_v1.xlsx") and config.sha256_file(NOV_IN) == sha              # original untouched
    assert cell(out, "Material_Master", "Component", COMP, "Receipts_Dec") == 5000
    rc = openpyxl.load_workbook(out, data_only=True)["Run_Control"]
    rows = [(rc.cell(r, 1).value, rc.cell(r, 4).value) for r in range(4, rc.max_row + 1)]
    assert (f"WHATIF_{cs['id']}", "N") in rows                                           # assumption row, Confirmed = N
    ok, msg = audit.verify()
    assert ok, msg
    assert [e["event"] for e in audit.read()] == ["propose", "apply"]
    ap = audit.read(event="apply")[0]
    assert ap["actor"] == "punyadeep" and ap["requested_by"] == "valter"


def test_second_apply_creates_v2_not_overwrite(sandbox):
    cs1 = ac.propose_changes(NOV_IN, [change()], "valter", "t1")
    d1 = ac.apply_changes(cs1["id"], "punyadeep")
    cs2 = ac.propose_changes(d1["output_path"], [change(old=5000, new=6000)], "valter", "t2")
    d2 = ac.apply_changes(cs2["id"], "punyadeep")
    assert d1["output_path"].endswith("_v1.xlsx") and d2["output_path"].endswith("_v2.xlsx")
    assert cell(d1["output_path"], "Material_Master", "Component", COMP, "Receipts_Dec") == 5000      # v1 kept as it was
    assert cell(d2["output_path"], "Material_Master", "Component", COMP, "Receipts_Dec") == 6000


@pytest.mark.parametrize("bad,needle", [
    ({"sheet": "BOM", "key": {"FG_Material": 40046556, "Component": COMP}, "column": "Qty_Per_FG_Unit", "old": 1, "new": 2}, "not an editable input"),
    ({"sheet": "Dashboard", "key": {"Component": COMP}, "column": "Fill", "old": 1, "new": 2}, "not an editable input"),
    ({"old": 123}, "currently holds"),
    ({"source": "model_estimate"}, "never from the assistant"),
    ({"source": "assumption_by_assistant"}, "never from the assistant"),
    ({"new": "a lot"}, "numbers only"),
    ({"new": -5}, "cannot be negative"),
    ({"reason": " "}, "reason is required"),
    ({"key": {"Component": 99999999}}, "no row"),
    ({"column": "Receipts_Jul"}, "does not exist"),
])
def test_refusals(sandbox, bad, needle):
    cs = ac.propose_changes(NOV_IN, [change(**bad)], "valter", "t")
    assert cs["status"] == "rejected" and needle in cs["errors"][0]["refused"]
    assert not (config.CHANGESETS_DIR.exists() and list(config.CHANGESETS_DIR.glob("*.json")))      # nothing applicable was saved
    assert audit.read(event="refuse")


def test_cover_band_must_stay_below_safety_stock(sandbox):
    ch = {"sheet": "Plan_Policy", "key": {"Parameter": "Cover_Band_8_Days"}, "column": "Value", "old": 25, "new": 35, "reason": "t", "source": "user_stated"}
    cs = ac.propose_changes(NOV_IN, [ch], "valter", "t")
    assert cs["status"] == "rejected" and "Safety_Stock_Days" in cs["errors"][0]["refused"]
    assert ac.propose_changes(NOV_IN, [dict(ch, new=28)], "valter", "t")["status"] == "pending"


def test_roles(sandbox):
    with pytest.raises(ac.Refused):
        ac.propose_changes(NOV_IN, [change()], "someone_unknown", "t")        # viewer
    cs = ac.propose_changes(NOV_IN, [change()], "valter", "t")
    with pytest.raises(ac.Refused):
        ac.apply_changes(cs["id"], "valter")                                   # planner cannot approve
    assert ac.apply_changes(cs["id"], "punyadeep")["status"] == "applied"


def test_apply_refuses_when_input_changed_after_proposal(sandbox, tmp_path):
    work = tmp_path / "in.xlsx"
    shutil.copy(NOV_IN, work)
    cs = ac.propose_changes(work, [change()], "valter", "t")
    wb = openpyxl.load_workbook(work)
    wb["Run_Control"]["E4"].value = "edited by hand"
    wb.save(work)
    with pytest.raises(ac.Refused, match="changed since"):
        ac.apply_changes(cs["id"], "punyadeep")


def test_apply_twice_refused(sandbox):
    cs = ac.propose_changes(NOV_IN, [change()], "valter", "t")
    ac.apply_changes(cs["id"], "punyadeep")
    with pytest.raises(ac.Refused, match="not pending"):
        ac.apply_changes(cs["id"], "punyadeep")


def test_workbook_with_formula_in_a_read_column_is_refused(sandbox, tmp_path):
    p = tmp_path / "f.xlsx"
    shutil.copy(NOV_IN, p)
    wb = openpyxl.load_workbook(p)
    wb["Material_Master"]["G5"].value = "=1+1"
    wb.save(p)
    with pytest.raises(ac.Refused, match="formula"):
        ac.propose_changes(p, [change()], "valter", "t")


def test_audit_chain_detects_tampering(sandbox):
    ac.propose_changes(NOV_IN, [change()], "valter", "t")
    ac.propose_changes(NOV_IN, [change(new=7)], "valter", "t")
    assert audit.verify()[0]
    lines = config.AUDIT_FILE.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["actor"] = "someone_else"
    lines[0] = json.dumps(rec)
    config.AUDIT_FILE.write_text("\n".join(lines) + "\n")
    assert not audit.verify()[0]


# ---- the planner's yellow cells ----
def _first_component(path):
    ws = openpyxl.load_workbook(path, data_only=True)["Material_Master"]
    hm = {str(c.value): c.column for c in ws[3] if c.value}
    for r in range(4, ws.max_row + 1):
        lt = ws.cell(r, hm["Lead_Time_Days"]).value
        if isinstance(lt, (int, float)) and ws.cell(r, 1).value is not None:
            return ws.cell(r, hm["Component"]).value, lt, ws.cell(r, hm["Receipts_Jan"]).value
    raise AssertionError("no component with a lead time")


def test_yellow_marking_is_read_from_the_workbook(sandbox):
    from conftest import DEC_HYBRID
    comp, lt, rec = _first_component(DEC_HYBRID)
    lead = change(key={"Component": comp}, column="Lead_Time_Days", old=lt, new=lt + 10, reason="supplier lead time is 10 days longer")
    receipt = change(key={"Component": comp}, column="Receipts_Jan", old=rec, new=1234, reason="supplier confirmed 1,234 for January")
    cs = ac.propose_changes(DEC_HYBRID, [lead, receipt], "valter", "yellow test")
    assert cs["status"] == "pending", cs["errors"]
    by = {d["column"]: d["yellow"] for d in cs["diff"]}
    assert by == {"Lead_Time_Days": True, "Receipts_Jan": False}          # lead time is a yellow column; receipts are not
    assert cs["non_yellow"] == 1
    assert audit.read(event="propose")[0]["non_yellow"] == 1


def test_a_workbook_without_yellow_marking_is_reported_as_unknown_not_as_outside(sandbox):
    cs = ac.propose_changes(NOV_IN, [change()], "valter", "no marking")
    assert cs["diff"][0]["yellow"] is None and cs["non_yellow"] == 0


def test_cells_outside_yellow_need_an_acknowledgement_to_apply(sandbox):
    from conftest import DEC_HYBRID
    comp, _, rec = _first_component(DEC_HYBRID)
    receipt = change(key={"Component": comp}, column="Receipts_Jan", old=rec, new=1234, reason="supplier confirmed 1,234 for January")
    cs = ac.propose_changes(DEC_HYBRID, [receipt], "valter", "needs ack")
    assert cs["status"] == "pending", cs["errors"]
    with pytest.raises(ac.Refused, match="outside the planner's yellow cells"):
        ac.apply_changes(cs["id"], "punyadeep")
    assert any(e.get("why") == "non-yellow cells not acknowledged" for e in audit.read(event="refuse"))
    done = ac.apply_changes(cs["id"], "punyadeep", acknowledged_non_yellow=True)
    assert done["status"] == "applied"
    ap = audit.read(event="apply")[0]
    assert ap["non_yellow_acknowledged"] == 1
    rec_row = ap["changes"][0]
    assert rec_row["key"] == {"Component": comp} and rec_row["reason"] and rec_row["yellow"] is False       # the log carries row key and reason, not just a cell address


def test_describe_flags_the_non_yellow_cells_for_the_approver(sandbox):
    from conftest import DEC_HYBRID
    from moz_planner.agent.session import Session
    comp, _, rec = _first_component(DEC_HYBRID)
    cs = ac.propose_changes(DEC_HYBRID, [change(key={"Component": comp}, column="Receipts_Jan", old=rec, new=1234, reason="supplier confirmed 1,234 for January")], "valter", "t")
    text = Session(user="punyadeep", current_input=str(DEC_HYBRID)).describe("apply_changes", {"change_set_id": cs["id"]})
    assert "OUTSIDE THE PLANNER'S YELLOW CELLS" in text and "NOT YELLOW" in text
