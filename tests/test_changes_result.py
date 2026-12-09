"""The what-if result view: a change set joined to the runs made on its original input and on its new version."""
import copy
import json

import pytest

from conftest_api import H, api, login  # noqa: F401

NOV_REF = "fixtures/reference/MOZ_RSA_WPP_Nov26_v22_OT_Constrained.xlsx"


@pytest.fixture(scope="module")
def ref_summary():
    from moz_planner import config, summary
    return summary.summarize_output(config.ROOT / NOV_REF)


def write_change(cid="20261204-000000-abc123", status="applied", input_path="base.xlsx", output_path="base_v2.xlsx"):
    from moz_planner import config
    config.CHANGESETS_DIR.mkdir(parents=True, exist_ok=True)
    cs = {"id": cid, "status": status, "requested_by": "valter", "approved_by": "punyadeep", "reason": "BML loses 100 people", "input_path": input_path,
          "output_path": output_path if status == "applied" else None, "created": "2026-12-04T00:00:00", "applied": "2026-12-04T00:05:00",
          "assumptions": ["Loss is permanent for the whole horizon."], "non_yellow": 0, "errors": [],
          "diff": [{"sheet": "Plant_Manpower", "cell": "D5", "column": "Additional_MP_At_Start", "key": {"Plant": "BML"}, "old": 100, "new": 0, "reason": "test", "source": "planner", "yellow": True}]}
    (config.CHANGESETS_DIR / f"{cid}.json").write_text(json.dumps(cs), encoding="utf-8")
    return cid


def write_preview(name, input_path, summary, mode="constrained", shortfall_shift=0.0):
    from moz_planner import config
    s = copy.deepcopy(summary)
    s["source"], s["lost_by_cause"] = "preview", None
    s["shortfall_total"] += shortfall_shift
    d = config.OUTPUTS_DIR / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest_preview.json").write_text(json.dumps({"name": name, "input": input_path, "seconds": 15.0, "outputs": {}, "summaries": {mode: s}}), encoding="utf-8")


def test_unknown_change_is_404(api):
    login(api, "valter")
    assert api.get("/changes/nope/result").status_code == 404


def test_a_change_that_is_not_applied_has_no_result_yet(api):
    cid = write_change(status="pending")
    login(api, "guest")
    body = api.get(f"/changes/{cid}/result").json()
    assert body["state"] == "not_applied" and body["pairs"] == []
    assert body["change"]["assumptions"] == ["Loss is permanent for the whole horizon."]
    assert body["change"]["diff"][0]["column"] == "Additional_MP_At_Start"


def test_applied_change_with_no_runs(api):
    cid = write_change()
    login(api, "guest")
    body = api.get(f"/changes/{cid}/result").json()
    assert body["state"] == "no_runs" and body["pairs"] == [] and body["missing"] == []


def test_run_on_only_one_side_says_what_is_missing(api, ref_summary):
    cid = write_change()
    write_preview("only_before", "base.xlsx", ref_summary)
    login(api, "guest")
    body = api.get(f"/changes/{cid}/result").json()
    assert body["state"] == "one_side"
    assert body["missing"] == [{"mode": "constrained", "needs": "new version"}]


def test_runs_on_both_inputs_are_compared_before_and_after(api, ref_summary):
    cid = write_change()
    write_preview("base_run", "base.xlsx", ref_summary)
    write_preview("changed_run", "base_v2.xlsx", ref_summary, shortfall_shift=1000.0)
    login(api, "guest")
    body = api.get(f"/changes/{cid}/result").json()
    assert body["state"] == "ready" and len(body["pairs"]) == 1
    pair = body["pairs"][0]
    assert pair["mode"] == "constrained"
    assert pair["before_run"] == "base_run[preview]/constrained" and pair["after_run"] == "changed_run[preview]/constrained"
    assert pair["compare"]["shortfall_total"]["delta"] == 1000.0
    assert "preview" in pair["compare"]["note"]
    assert "after_bottlenecks" not in pair          # a preview carries no Material_Bottlenecks sheet
    assert pair["before_kind"] == "preview" and pair["after_kind"] == "preview"


def test_a_full_run_is_preferred_and_names_its_bottlenecks(api):
    """The reference workbook counts as a full run on its own input, so use it as the 'after' side to read the real bottleneck sheet."""
    from moz_planner import config
    from app.services import changes

    cid = write_change(input_path="base.xlsx", output_path="after.xlsx")
    d = config.OUTPUTS_DIR / "full_after"
    d.mkdir(parents=True, exist_ok=True)
    ref = str(config.ROOT / NOV_REF)
    (d / "manifest.json").write_text(json.dumps({"name": "full_after", "input": "after.xlsx", "seconds": 400.0, "outputs": {"constrained": ref}, "summaries": {"constrained": {}}}), encoding="utf-8")
    d2 = config.OUTPUTS_DIR / "full_before"
    d2.mkdir(parents=True, exist_ok=True)
    (d2 / "manifest.json").write_text(json.dumps({"name": "full_before", "input": "base.xlsx", "seconds": 400.0, "outputs": {"constrained": ref}, "summaries": {"constrained": {}}}), encoding="utf-8")
    res = changes.result(cid)
    assert res is not None and res["state"] == "ready"
    pair = res["pairs"][0]
    assert pair["before_kind"] == "full" and pair["after_kind"] == "full"
    bn = pair["after_bottlenecks"]
    assert bn, "the Nov reference has material bottlenecks"
    released = [b["released_if_fixed_alone"] for b in bn]
    assert released == sorted(released, reverse=True) and all({"code", "description"} <= set(b) for b in bn)


def test_top_bottlenecks_of_a_workbook_without_the_sheet_is_empty(tmp_path):
    import openpyxl

    from moz_planner.tools import compare_runs as cr
    wb = openpyxl.Workbook()
    wb.save(tmp_path / "x.xlsx")
    assert cr.top_bottlenecks(tmp_path / "x.xlsx") == []


# ---------- numbers shown must add up the way the sheet shows them ----------
def test_change_between_displayed_values_matches_the_displayed_change(ref_summary):
    from moz_planner.tools import compare_runs as cr
    a, b = copy.deepcopy(ref_summary), copy.deepcopy(ref_summary)
    a["fill_pct"], b["fill_pct"] = 95.896, 95.564        # shown as 95.90 and 95.56: a planner subtracting them gets -0.34
    c = cr.compare_runs(a, b)
    assert c["fill_pct"]["delta_points"] == -0.34
    assert "(-0.34 points)" in c["headline"]


def test_month_lost_is_the_sum_of_the_causes_as_the_dashboard_shows_them(ref_summary):
    for month, v in ref_summary["by_month"].items():
        shown = [round(v[k] or 0.0) for k in ("lost_rm_pm", "lost_capacity", "lost_data_other")]
        assert v["lost"] == sum(shown), month
