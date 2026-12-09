"""propose_changes / apply_changes guards that the main tests do not reach, on tiny crafted workbooks (so the expected cell values are known)."""
import json

import openpyxl
import pytest

from cov_helpers import base, setv, write
from moz_planner import audit, config, xl
from moz_planner.tools import apply_changes as ac


def mm(**kw):
    c = {"sheet": "Material_Master", "key": {"Component": 7001}, "column": "Lead_Time_Days", "old": 30, "new": 45, "reason": "supplier says 45 days", "source": "user_stated"}
    c.update(kw)
    return c


def refusal(sandbox, path, ch):
    cs = ac.propose_changes(path, [ch], "valter", "t")
    assert cs["status"] == "rejected" and len(cs["errors"]) == 1
    return cs["errors"][0]["refused"]


@pytest.fixture()
def wb(tmp_path):
    return write(tmp_path, base())


def test_a_clean_proposal_on_a_crafted_workbook_is_pending_with_the_expected_diff(sandbox, wb):
    cs = ac.propose_changes(wb, [mm()], "valter", "lead time", ["only component 7001 lead time changes; nothing else moves"])
    d = cs["diff"][0]
    assert cs["status"] == "pending" and d["cell"] == "C4" and d["old"] == 30 and d["new"] == 45 and d["yellow"] is None and d["what_if"] == "material"
    assert cs["assumptions"] == ["only component 7001 lead time changes; nothing else moves"]
    saved = json.loads((config.CHANGESETS_DIR / f"{cs['id']}.json").read_text(encoding="utf-8"))
    assert saved["input_sha256"] == config.sha256_file(wb)


def test_a_change_missing_fields_is_refused_by_name(sandbox, wb):
    why = refusal(sandbox, wb, {"sheet": "Material_Master", "key": {"Component": 7001}})
    assert why.startswith("change is missing") and "'column'" in why and "'source'" in why


def test_the_key_must_be_exactly_the_rows_identifying_columns(sandbox, wb):
    assert "rows are identified by ['Component']" in refusal(sandbox, wb, mm(key={"Component": 7001, "Extra": 1}))
    assert "rows are identified by" in refusal(sandbox, wb, mm(key={}))


def test_policy_rows_outside_the_editable_list_are_refused(sandbox, wb):
    ch = {"sheet": "Material_Policy", "key": {"Parameter": "Something_Else"}, "column": "Value", "old": None, "new": 1, "reason": "t", "source": "psi"}
    assert "only these Material_Policy rows are editable" in refusal(sandbox, wb, ch)


def test_a_key_matching_two_rows_is_not_guessed(sandbox, tmp_path):
    S = base()
    S["Material_Master"]["r"].append([7001, 1, 99, 100, 0, 0, "OK"])
    why = refusal(sandbox, write(tmp_path, S), mm())
    assert "matches 2 rows in Material_Master; refusing to guess" in why


def test_key_matching_is_case_and_space_insensitive_for_text_keys(sandbox, wb):
    ch = {"sheet": "Plant_Manpower", "key": {"Plant": " bml "}, "column": "Total_Manpower", "old": 100, "new": 80, "reason": "BML loses 20 people", "source": "user_stated"}
    assert ac.propose_changes(wb, [ch], "valter", "t")["diff"][0]["cell"] == "B4"


def test_a_row_for_an_unknown_key_is_never_invented(sandbox, wb):
    assert "adding rows is not supported" in refusal(sandbox, wb, mm(key={"Component": 4242}))


def test_new_may_be_a_scale_or_an_add_computed_here_not_by_the_model(sandbox, wb):
    scaled = ac.propose_changes(wb, [mm(new={"scale": 1.5})], "valter", "t")
    assert scaled["diff"][0]["new"] == 45.0
    added = ac.propose_changes(wb, [mm(new={"add": 5})], "valter", "t")
    assert added["diff"][0]["new"] == 35


@pytest.mark.parametrize("bad", [{"mult": 2}, {"scale": "x"}, {"scale": 1, "add": 1}, {}])
def test_a_malformed_arithmetic_request_is_refused(sandbox, wb, bad):
    assert "new must be a value, {'scale': number} or {'add': number}" in refusal(sandbox, wb, mm(new=bad))


def test_arithmetic_on_a_blank_cell_is_refused(sandbox, tmp_path):
    S = base()
    setv(S, "Material_Master", "Receipts_Dec", None)
    why = refusal(sandbox, write(tmp_path, S), mm(column="Receipts_Dec", old=None, new={"add": 10}))
    assert "cannot add a blank or non-numeric cell" in why


def test_a_blank_cell_may_be_set_to_an_explicit_value_and_blank_old_matches_blank(sandbox, tmp_path):
    S = base()
    setv(S, "Material_Master", "Receipts_Dec", None)
    cs = ac.propose_changes(write(tmp_path, S), [mm(column="Receipts_Dec", old="", new=250)], "valter", "t")
    assert cs["status"] == "pending" and cs["diff"][0]["old"] is None and cs["diff"][0]["new"] == 250


def test_old_matches_a_float_within_rounding(sandbox, wb):
    assert ac.propose_changes(wb, [mm(old=30.0000000001)], "valter", "t")["status"] == "pending"


def test_text_columns_with_a_fixed_vocabulary_refuse_other_values(sandbox, wb):
    ch = {"sheet": "SKU_Master", "key": {"SAP_Code": 1001, "Country": "MOZ"}, "column": "BML", "old": "YES", "new": "MAYBE", "reason": "t", "source": "user_stated"}
    assert "accepts ['YES', 'NO'], got 'MAYBE'" in refusal(sandbox, wb, ch)
    assert ac.propose_changes(wb, [dict(ch, new="no")], "valter", "t")["status"] == "pending"


def test_a_numeric_cell_may_be_cleared_to_blank(sandbox, wb):
    cs = ac.propose_changes(wb, [mm(new=None)], "valter", "t")
    assert cs["status"] == "pending" and cs["diff"][0]["new"] is None


def test_cover_band_blank_is_allowed_and_bad_band_types_are_refused(sandbox, wb):
    ch = {"sheet": "Plan_Policy", "key": {"Parameter": "Cover_Band_1_Days"}, "column": "Value", "old": 2, "new": None, "reason": "drop the band", "source": "planner_decision"}
    assert ac.propose_changes(wb, [ch], "valter", "t")["status"] == "pending"
    assert "must be > 0 and < Safety_Stock_Days (30)" in refusal(sandbox, wb, dict(ch, new="soon"))


def test_formula_in_the_target_cell_is_refused_before_it_can_lose_its_cached_value(tmp_path):
    p = tmp_path / "f.xlsx"
    S = base()
    wbk = openpyxl.load_workbook(write(tmp_path, S))
    wbk["Material_Master"]["C4"] = "=15*2"
    wbk.save(p)
    with pytest.raises(ac.Refused, match="holds a formula"):
        ac._check_change(xl.load(p, True), xl.load(p, False), mm(old=None))


def test_formulas_only_in_ignored_stray_columns_or_outside_input_sheets_do_not_block(sandbox, tmp_path):
    S = base()
    S["Demand_Forecast"]["h"].append("Total")                        # a stray column after the last month: the solver ignores it
    for i, r in enumerate(S["Demand_Forecast"]["r"], 4):
        r.append(f"=C{i}+D{i}")
    wbk = openpyxl.load_workbook(write(tmp_path, S))
    wbk.create_sheet("Scratch")["A4"] = "=1+1"                        # not an input sheet
    p = tmp_path / "stray.xlsx"
    wbk.save(p)
    assert ac.propose_changes(p, [mm()], "valter", "t")["status"] == "pending"


def test_formulas_in_solver_read_columns_block_the_proposal(sandbox, tmp_path):
    wbk = openpyxl.load_workbook(write(tmp_path, base()))
    wbk["Plant_PPP"]["D4"] = "=2+3"
    p = tmp_path / "bad.xlsx"
    wbk.save(p)
    with pytest.raises(ac.Refused, match=r"1 formula cell\(s\) in solver-read columns"):
        ac.propose_changes(p, [mm()], "valter", "t")


def test_a_solver_output_is_not_an_input_workbook(sandbox):
    from conftest import REF_CO
    with pytest.raises(ac.Refused, match="not an input workbook"):
        ac.propose_changes(REF_CO, [mm()], "valter", "t")
    assert audit.read(event="refuse")[-1]["why"] == "not an input workbook"


def test_apply_of_an_unknown_change_set_is_refused(sandbox):
    with pytest.raises(ac.Refused, match="unknown change set"):
        ac.apply_changes("nope", "punyadeep")


def test_a_change_that_would_break_validation_is_rolled_back(sandbox, wb):
    ch = {"sheet": "Plant_Manpower", "key": {"Plant": "BML"}, "column": "Total_Manpower", "old": 100, "new": None, "reason": "no figure yet", "source": "planner_decision"}
    cs = ac.propose_changes(wb, [ch], "valter", "t")
    assert cs["status"] == "pending"
    with pytest.raises(ac.Refused, match="would fail validation: Total_Manpower missing for BML"):
        ac.apply_changes(cs["id"], "punyadeep")
    assert not list(config.INPUTS_DIR.glob("*.xlsx"))                   # the half-made copy was removed
    assert json.loads((config.CHANGESETS_DIR / f"{cs['id']}.json").read_text(encoding="utf-8"))["status"] == "pending"
    assert audit.read(event="refuse")[-1]["why"] == "validation errors introduced"


def test_self_approval_is_refused_unless_policy_allows_it(sandbox, wb, monkeypatch):
    monkeypatch.delenv("MOZ_ALLOW_SELF_APPROVAL", raising=False)
    cs = ac.propose_changes(wb, [mm()], "punyadeep", "t")
    with pytest.raises(ac.Refused, match="cannot be approved by the person who requested it"):
        ac.apply_changes(cs["id"], "Punyadeep ")
    monkeypatch.setenv("MOZ_ALLOW_SELF_APPROVAL", "1")
    assert ac.apply_changes(cs["id"], "punyadeep")["status"] == "applied"


def test_the_applied_copy_carries_the_value_and_a_whatif_row_with_the_assumptions(sandbox, wb):
    cs = ac.propose_changes(wb, [mm(), mm(column="Receipts_Jan", old=0, new=99, reason="receipt confirmed")], "valter", "lead time and receipt", ["receipts move in full", "nothing else moves"])
    done = ac.apply_changes(cs["id"], "punyadeep")
    out = openpyxl.load_workbook(done["output_path"], data_only=True)
    assert out["Material_Master"]["C4"].value == 45 and out["Material_Master"]["F4"].value == 99
    rc = out["Run_Control"]
    last = [rc.cell(rc.max_row, c).value for c in range(1, 6)]
    assert last[0] == f"WHATIF_{cs['id']}" and last[1] == "2 change(s)" and last[3] == "N"
    assert "Assumptions: receipts move in full | nothing else moves." in last[4] and "approved by punyadeep" in last[4]
    assert openpyxl.load_workbook(wb, data_only=True)["Material_Master"]["C4"].value == 30     # original untouched


def test_reject_changes_marks_the_set_and_logs_who_and_why(sandbox, wb):
    cs = ac.propose_changes(wb, [mm()], "valter", "t")
    out = ac.reject_changes(cs["id"], "punyadeep", "not this month")
    assert out["status"] == "rejected_by_human" and out["rejected_by"] == "punyadeep"
    assert audit.read(event="reject")[-1]["why"] == "not this month"
    with pytest.raises(ac.Refused, match="not pending"):
        ac.apply_changes(cs["id"], "punyadeep")
