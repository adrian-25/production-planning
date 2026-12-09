"""validate_input: one small crafted workbook per check, so every ERROR / WARN / INFO rule is shown to fire (and a clean workbook to stay quiet).

The base workbook is a tiny but valid input (2 SKUs, 1 plant, 2 months); each test breaks exactly one thing in it."""
import datetime

import pytest

from cov_helpers import base, col, setv, write
from moz_planner import config
from moz_planner.tools.validate_input import validate_input

def check(tmp_path, mutate=None):
    S = base()
    if mutate:
        mutate(S)
    return validate_input(write(tmp_path, S))


def hits(res, id_, sev=None):
    return [f for f in res["findings"] if f["id"] == id_ and (sev is None or f["severity"] == sev)]


def test_a_clean_workbook_has_no_errors_or_warnings(tmp_path):
    res = check(tmp_path)
    assert res["ok"] is True and res["horizon"] == ["Dec", "Jan"]
    assert res["counts"] == {"ERROR": 0, "WARN": 0, "INFO": 0}, res["findings"]


# ---------- V01 / V02 horizon ----------
def test_v01_missing_sheets_stop_the_check(tmp_path):
    def m(S):
        del S["Overtime"]
        del S["BOM"]
    res = check(tmp_path, m)
    f = hits(res, "V01", "ERROR")[0]
    assert "Overtime" in f["message"] and "BOM" in f["message"] and res["ok"] is False and res["horizon"] == [] and len(res["findings"]) == 1


def test_v02_no_month_headers(tmp_path):
    res = check(tmp_path, lambda S: S["Demand_Forecast"].update(h=["SAP_Code", "Country", "Qty", "Qty2"]))
    assert hits(res, "V02", "ERROR")[0]["message"].startswith("No month headers") and res["ok"] is False


def test_v02_months_must_be_consecutive(tmp_path):
    res = check(tmp_path, lambda S: S["Demand_Forecast"].update(h=["SAP_Code", "Country", "Dec 2026", "Feb 2027"]))
    assert any("not consecutive" in f["message"] for f in hits(res, "V02", "ERROR"))


def test_v02_stray_header_after_the_months_is_warned_with_its_formula_count(tmp_path):
    def m(S):
        S["Demand_Forecast"]["h"].append("Total")
        S["Demand_Forecast"]["r"][0].append("=C4+D4")
        S["Demand_Forecast"]["r"][1].append("=C5+D5")
    f = hits(check(tmp_path, m), "V02", "WARN")[0]
    assert "'Total' in column E" in f["message"] and "(2 formula cells)" in f["message"] and f["where"] == ["E3"]


def test_v02_stray_header_without_formulas(tmp_path):
    res = check(tmp_path, lambda S: S["Demand_Forecast"]["h"].append("Notes"))
    f = hits(res, "V02", "WARN")[0]
    assert "formula cells" not in f["message"] and res["ok"] is True


# ---------- V03 / V16 month-specific columns ----------
def test_v03_missing_month_columns_are_errors(tmp_path):
    def m(S):
        for sheet, hdr in (("Material_Master", "Receipts_Jan"), ("Plant_PPP", "PPP_Jan"), ("MP_Capacity", "Working_Days_Jan")):
            i = col(S, sheet, hdr)
            S[sheet]["h"].pop(i)
            for row in S[sheet]["r"]:
                row.pop(i)
    res = check(tmp_path, m)
    assert sorted(f["sheet"] for f in hits(res, "V03", "ERROR")) == ["MP_Capacity", "Material_Master", "Plant_PPP"] and res["ok"] is False


def test_v03_missing_overtime_month_is_only_a_warning(tmp_path):
    def m(S):
        S["Overtime"]["h"].pop()
        S["Overtime"]["r"][0].pop()
    res = check(tmp_path, m)
    f = hits(res, "V03", "WARN")[0]
    assert f["sheet"] == "Overtime" and "OT_Max_Jan" in f["message"] and res["ok"] is True


def test_v03_no_opening_stock_column(tmp_path):
    def m(S):
        i = col(S, "Material_Master", "Opening_Stock_Dec")
        S["Material_Master"]["h"].pop(i)
        S["Material_Master"]["r"][0].pop(i)
    assert hits(check(tmp_path, m), "V03", "ERROR")[0]["message"] == "No 'Opening_Stock...' column."


def test_v16_opening_columns_named_for_the_wrong_month(tmp_path):
    def m(S):
        S["Material_Master"]["h"][col(S, "Material_Master", "Opening_Stock_Dec")] = "Opening_Stock_Nov"
        S["Opening_Inventory_FG"]["h"][2] = "Opening_Qty_Jan"
    res = check(tmp_path, m)
    assert sorted(f["sheet"] for f in hits(res, "V16", "WARN")) == ["Material_Master", "Opening_Inventory_FG"]
    assert any("names Nov but the horizon starts in Dec" in f["message"] for f in hits(res, "V16"))


# ---------- V04 code types ----------
def test_v04_sku_codes_stored_as_text(tmp_path):
    res = check(tmp_path, lambda S: S["SKU_Master"]["r"][0].__setitem__(0, "1001"))
    f = hits(res, "V04", "ERROR")[0]
    assert f["sheet"] == "SKU_Master" and f["where"] == ["SKU_Master!A4"] and f["count"] == 1


def test_v04_bom_fg_material_stored_as_text_says_how_many_skus_would_match(tmp_path):
    res = check(tmp_path, lambda S: S["BOM"]["r"][0].__setitem__(0, "1001"))
    f = hits(res, "V04", "ERROR")[0]
    assert f["sheet"] == "BOM" and "FG_Material is stored as" in f["message"] and "only 1 of 2 SKU codes" in f["message"] and f["count"] == 2


def test_v04_bom_component_stored_as_text(tmp_path):
    res = check(tmp_path, lambda S: S["BOM"]["r"][0].__setitem__(2, "7001"))
    assert any(f["sheet"] == "BOM" and f["message"].startswith("Component is stored as") for f in hits(res, "V04", "ERROR"))


def test_v04_skus_without_bom_lines_are_disclosed_as_info(tmp_path):
    res = check(tmp_path, lambda S: S["BOM"]["r"].pop())
    f = hits(res, "V04", "INFO")[0]
    assert f["sheet"] == "BOM" and "1 of 2 SKU codes have no BOM lines" in f["message"] and res["ok"] is True


def test_v04_no_bom_component_matches_the_material_master(tmp_path):
    res = check(tmp_path, lambda S: S["Material_Master"]["r"][0].__setitem__(0, 9999))
    assert any("No BOM component code matches" in f["message"] for f in hits(res, "V04", "ERROR"))
    assert hits(res, "V04", "WARN")[0]["where"] == ["7001"]          # and the BOM component has no master row


def test_v04_some_bom_components_have_no_master_row(tmp_path):
    res = check(tmp_path, lambda S: S["BOM"]["r"].append([1002, "b", 7002, 1]))
    f = hits(res, "V04", "WARN")[0]
    assert f["where"] == ["7002"] and "1 BOM component(s) have no Material_Master row" in f["message"] and res["ok"] is True


@pytest.mark.parametrize("sheet", ["Demand_Forecast", "Opening_Inventory_FG"])
def test_v04_number_stored_as_text_versus_foreign_item_codes(tmp_path, sheet):
    def m(S):
        S[sheet]["r"][0][0] = "1001"                  # a SAP code typed as text: the bug
        S[sheet]["r"][1][0] = "FMCG-77"                # a genuine non-SKU code: harmless
    res = check(tmp_path, m)
    err, info = hits(res, "V04", "ERROR"), hits(res, "V04", "INFO")
    assert any(f["sheet"] == sheet and f["where"] == [f"{sheet}!A4"] for f in err)
    assert any(f["sheet"] == sheet and f["where"] == [f"{sheet}!A5='FMCG-77'"] and "Non-numeric item codes" in f["message"] for f in info)


# ---------- V05 / V10 numbers ----------
def test_v05_text_in_numeric_columns_is_an_error_naming_the_cells(tmp_path):
    def m(S):
        setv(S, "Demand_Forecast", "Jan 2027", "n/a", 1)
        setv(S, "Material_Master", "Receipts_Dec", "soon")
        setv(S, "Plant_Manpower", "Total_Manpower", "many")
    res = check(tmp_path, m)
    by = {f["sheet"]: f for f in hits(res, "V05", "ERROR")}
    assert set(by) == {"Demand_Forecast", "Material_Master", "Plant_Manpower"}
    assert by["Demand_Forecast"]["where"] == ["Demand_Forecast!D5='n/a'"] and by["Material_Master"]["count"] == 1


def test_v10_negative_demand_or_opening_quantities(tmp_path):
    def m(S):
        setv(S, "Demand_Forecast", "Dec 2026", -5)
        setv(S, "Opening_Inventory_FG", "Opening_Qty_Dec", -1, 1)
    f = hits(check(tmp_path, m), "V10", "ERROR")[0]
    assert f["count"] == 2 and "Demand_Forecast!C4=-5" in f["where"] and "Opening_Inventory_FG!C5=-1" in f["where"]


# ---------- V06 formulas ----------
def test_v06_formula_cells_in_input_sheets_are_warned_per_sheet(tmp_path):
    def m(S):
        setv(S, "Plan_Policy", "Value", "=30+0")
        S["Plan_Policy"]["r"][1][1] = "=15*2"
    res = check(tmp_path, m)
    f = hits(res, "V06", "WARN")[0]
    assert f["sheet"] == "Plan_Policy" and f["count"] == 2 and "cached values" in f["message"]
    assert any(x["id"] == "V07" for x in res["findings"])          # no cached value means Safety_Stock_Days reads as missing too


# ---------- V07 policy ----------
def test_v07_safety_stock_must_be_a_positive_number(tmp_path):
    for bad in ("thirty", 0, -3):
        res = check(tmp_path, lambda S, bad=bad: setv(S, "Plan_Policy", "Value", bad))
        f = hits(res, "V07", "ERROR")
        assert f and "must be a positive number" in f[0]["message"] and res["ok"] is False


def test_v07_without_cover_bands_it_warns_about_v16_behaviour(tmp_path):
    res = check(tmp_path, lambda S: S["Plan_Policy"].update(r=[["Safety_Stock_Days", 30]]))
    assert "No Cover_Band_<n>_Days rows" in hits(res, "V07", "WARN")[0]["message"] and res["ok"] is True


def test_v07_cover_band_values_are_checked_against_safety_stock(tmp_path):
    def m(S):
        S["Plan_Policy"]["r"] = [["Safety_Stock_Days", 30], ["Cover_Band_1_Days", "two"], ["Cover_Band_2_Days", 45], ["Cover_Band_3_Days", 0], ["Cover_Band_4_Days", ""]]
    msgs = [f["message"] for f in hits(check(tmp_path, m), "V07", "ERROR")]
    assert any("Cover_Band_1_Days = 'two' is not a number" in x for x in msgs)
    assert any("Cover_Band_2_Days = 45 must be > 0 and < Safety_Stock_Days (30)" in x for x in msgs)
    assert any("Cover_Band_3_Days = 0 must be > 0" in x for x in msgs)
    assert len(msgs) == 3                                            # the blank band is simply unused


def test_v07_band_above_an_invalid_safety_stock_is_only_checked_for_being_positive(tmp_path):
    def m(S):
        S["Plan_Policy"]["r"] = [["Safety_Stock_Days", "x"], ["Cover_Band_1_Days", 500]]
    res = check(tmp_path, m)
    assert len(hits(res, "V07", "ERROR")) == 1                       # only the safety-stock error; 500 cannot be compared with nothing


def test_v07_duplicate_cover_bands_are_merged_with_a_warning(tmp_path):
    res = check(tmp_path, lambda S: S["Plan_Policy"]["r"].append(["Cover_Band_3_Days", 4]))
    assert hits(res, "V07", "WARN")[0]["message"] == "Two cover bands have the same value; duplicates are merged."


# ---------- V08 plan start ----------
def test_v08_plan_start_outside_the_first_month(tmp_path):
    res = check(tmp_path, lambda S: setv(S, "Material_Policy", "Value", datetime.datetime(2027, 1, 5)))
    f = hits(res, "V08", "WARN")[0]
    assert "2027-01-05" in f["message"] and "first horizon month (Dec 2026)" in f["message"]


def test_v08_plan_start_that_is_not_a_date(tmp_path):
    res = check(tmp_path, lambda S: setv(S, "Material_Policy", "Value", "1 Dec"))
    assert "is not a date" in hits(res, "V08", "WARN")[0]["message"]


def test_v08_missing_plan_start_is_not_flagged(tmp_path):
    res = check(tmp_path, lambda S: S["Material_Policy"].update(r=[]))
    assert not hits(res, "V08")


# ---------- V09 / V11 plants ----------
def test_v09_failed_components_are_disclosed_and_missing_manpower_is_an_error(tmp_path):
    def m(S):
        setv(S, "Material_Master", "Source_Data_Flag", "FAIL")
        setv(S, "Plant_Manpower", "Total_Manpower", None)
    res = check(tmp_path, m)
    assert hits(res, "V09", "INFO")[0]["where"] == ["7001"]
    assert "Total_Manpower missing for BML" in hits(res, "V09", "ERROR")[0]["message"]


def test_v11_plant_flag_columns_must_exist_for_every_plant(tmp_path):
    def m(S):
        S["Plant_Manpower"]["r"].append(["BEIRA", 50])
    f = hits(check(tmp_path, m), "V11", "ERROR")[0]
    assert "['BML']" in f["message"] and "['BEIRA']" in f["message"]


def test_v11_no_plant_flag_columns_at_all(tmp_path):
    def m(S):
        S["SKU_Master"]["h"].pop()
        for r in S["SKU_Master"]["r"]:
            r.pop()
    res = check(tmp_path, m)
    assert "No plant flag columns" in hits(res, "V11", "WARN")[0]["message"] and res["ok"] is True


def test_v11_flags_other_than_yes_no_blank_are_listed(tmp_path):
    def m(S):
        setv(S, "SKU_Master", "BML", "Maybe")
        setv(S, "SKU_Master", "BML", " yes ", 1)      # upper-cased and stripped: fine
    f = hits(check(tmp_path, m), "V11", "WARN")[0]
    assert f["where"] == ["SKU_Master 1001/BML='Maybe'"]


# ---------- V13 / V14 / V15 ----------
def test_v13_duplicate_keys_are_found_case_insensitively(tmp_path):
    def m(S):
        S["Material_Master"]["r"].append([7001, 1, 30, 100, 0, 0, "OK"])
        S["Plant_PPP"]["r"].append(["bml", "CAT", "Prod", 5, 5])
        S["SKU_Master"]["r"].append([1001, "moz", None, "YES"])
    res = check(tmp_path, m)
    assert {f["sheet"] for f in hits(res, "V13", "WARN")} == {"Material_Master", "Plant_PPP", "SKU_Master"}
    assert all("the solver keeps the last row" in f["message"] for f in hits(res, "V13"))


def test_v14_synthetic_input_is_labelled(tmp_path):
    res = check(tmp_path, lambda S: setv(S, "Run_Control", "Value", "synthetic test data"))
    f = hits(res, "V14", "WARN")[0]
    assert "synthetic data, not a PSI build" in f["message"] and res["ok"] is True


def test_v15_ppp_rows_with_a_blank_or_non_positive_month(tmp_path):
    def m(S):
        S["Plant_PPP"]["r"] = [["BML", "cat", "a", 5, 0], ["BML", "cat", "b", 5, None], ["BML", "cat", "c", 5, 5]]
    f = hits(check(tmp_path, m), "V15", "WARN")[0]
    assert f["where"] == ["BML/cat/a", "BML/cat/b"] and f["count"] == 2


# ---------- the result envelope ----------
def test_result_counts_findings_by_severity_and_ok_only_without_errors(tmp_path):
    def m(S):
        setv(S, "Demand_Forecast", "Dec 2026", -1)               # ERROR
        setv(S, "Run_Control", "Value", "SYNTHETIC")             # WARN
        S["BOM"]["r"].pop()                                      # INFO
    res = check(tmp_path, m)
    assert res["counts"] == {"ERROR": 1, "WARN": 1, "INFO": 1} and res["ok"] is False and res["path"].endswith(".xlsx")


def test_the_real_input_sheet_list_is_what_this_workbook_provides():
    assert set(base()) == set(config.INPUT_SHEETS)
