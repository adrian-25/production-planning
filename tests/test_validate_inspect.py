from conftest import DEC_HYBRID, DEC_SYN, NOV_IN
from moz_planner.tools.inspect_input import inspect_input
from moz_planner.tools.validate_input import validate_input


def ids(r, sev):
    return {f["id"] for f in r["findings"] if f["severity"] == sev}


def test_nov_input_is_clean():
    r = validate_input(NOV_IN)
    assert r["ok"] and r["counts"]["ERROR"] == 0 and r["counts"]["WARN"] == 0
    assert r["horizon"] == ["Nov", "Dec", "Jan", "Feb", "Mar"]


def test_hybrid_dec_input_fails_on_text_bom_and_stray_character():
    r = validate_input(DEC_HYBRID)
    assert not r["ok"]
    assert ids(r, "ERROR") == {"V04", "V05"}
    bom = next(f for f in r["findings"] if f["id"] == "V04" and f["severity"] == "ERROR")
    assert "only 0 of" in bom["message"] and bom["count"] == 5768
    stray = next(f for f in r["findings"] if f["id"] == "V05")
    assert stray["where"] == ["SKU_Master!F4='" + chr(96) + "'"]
    assert {"V02", "V16", "V06"} <= ids(r, "WARN")        # stale labels and the stray column are warnings


def test_synthetic_dec_is_valid_but_flagged_synthetic():
    r = validate_input(DEC_SYN)
    assert r["ok"] and r["horizon"] == ["Dec", "Jan", "Feb", "Mar"]
    assert ids(r, "WARN") == {"V14"}


def test_inspect_nov():
    r = inspect_input(NOV_IN)
    assert r["horizon"] == ["Nov 2026", "Dec 2026", "Jan 2027", "Feb 2027", "Mar 2027"]
    assert r["skus"]["total"] == 404
    assert round(r["demand"]["total_horizon_matched"]) == 40722648
    assert r["synthetic"] is False
    assert r["input_checks"]["total"] == 490


def test_inspect_synthetic_flags_origin_and_unconfirmed():
    r = inspect_input(DEC_SYN)
    assert r["synthetic"] is True
    assert "Input_Origin" in [x["parameter"] for x in r["run_control"]["unconfirmed"]]
