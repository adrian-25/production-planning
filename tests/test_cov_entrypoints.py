"""Entry points (python -m ..., worker/main.py, the preview subprocess runner) and the preview summary, driven in-process with small stand-ins.
No solver is run: the preview runner gets a fake solver module whose numbers are known, so the summary arithmetic can be asserted exactly."""
import json
import pathlib
import runpy
import sys
import types

import pytest

from conftest import ROOT
from moz_planner.summary import summarize_objects

HM = [(2026, 12), (2027, 1), (2027, 2)]
LABELS = ["Dec", "Jan", "Feb"]


def make_world(ot_on=True):
    """Two SKUs, one plant, three months; every figure is chosen so the expected summary can be computed by hand."""
    D = {"solved_skus": ["A", "B"],
         "demand": {"A": [100.0, 100.0, 100.0], "B": [50.0, 0.0, 50.0]},
         "working_days": {m: 20 for m in HM}}
    res = {"x": {("A", "P1", HM[0]): 90.0, ("B", "P1", HM[0]): 50.0, ("A", "P1", HM[1]): 100.0, ("A", "P1", HM[2]): 100.0},
           "short": {("A", HM[0]): 10.0, ("B", HM[2]): 50.0},
           "inv": {("A", HM[0]): 0.0, ("A", HM[1]): 100.0, ("A", HM[2]): 100.0, ("B", HM[0]): 50.0, ("B", HM[1]): 50.0, ("B", HM[2]): 0.0},
           "add": {("P1", m): v for m, v in zip(HM, (0.0, 4.0, 2.0), strict=True)},
           "plants": ["P1"], "constrained": True, "enforced": {"c1": 1, "c2": 2}}
    if ot_on:
        res.update(ot_on=True, ot_cfg={"P1": {"hn": 2.0}}, ot_e={("P1", "c1", HM[0]): 1.5, ("P1", "c1", HM[1]): 0.5, ("OTHER", "c1", HM[1]): 9.0})
    mat = [{"frozen_n": 1, "monthly": [{"balance": -5.0}, {"balance": 1.0}]},        # negative inside the lead time
           {"frozen_n": 0, "monthly": [{"balance": 3.0}, {"balance": -5.0}]},        # negative later only
           {"frozen_n": 2, "monthly": [{"balance": 3.0}, {"balance": 4.0}]}]         # fine
    return D, res, mat


def fake_solver(D, res, mat):
    S = types.ModuleType("moz_rsa_solver_lines")
    S.HORIZON_MONTHS, S.MONTH_LABELS = HM, LABELS
    S.neg_tol = lambda r: 0.5
    S.calls = []
    S.read_input = lambda path: (S.calls.append(("read", path)) or D)
    S.run_mode = lambda D_, inp, out, constrained: (S.calls.append(("run", constrained)) or (dict(res, constrained=constrained), mat))
    return S


def test_summarize_objects_matches_the_hand_computed_figures():
    D, res, mat = make_world()
    s = summarize_objects(fake_solver(D, res, mat), D, res, mat)
    assert s["source"] == "preview" and s["plan_mode"] == "CONSTRAINED" and s["horizon"] == LABELS
    assert s["demand_total"] == 400.0 and s["production_total"] == 340.0 and s["shortfall_total"] == 60.0
    assert s["fill_pct"] == pytest.approx(100.0 * (1 - 60 / 400))
    assert s["by_month"]["Dec"] == {"demand": 150.0, "production": 140.0, "lost": 10.0, "lost_rm_pm": None, "lost_capacity": None, "lost_data_other": None, "fill_pct": 93.3}
    assert s["overtime_person_hours"] == pytest.approx((1.5 * 20 * 2.0) + (0.5 * 20 * 2.0))       # the unknown plant is skipped
    assert s["additional_mp_peak"] == {"P1": 4.0}
    assert s["skus_at_zero_days"] == {"Dec": 1, "Jan": 0, "Feb": 1}       # A ends Dec at 0 with demand coming; B ends Feb at 0 against the horizon-average demand
    assert s["material"] == {"components": 3, "negative_anywhere": 2, "negative_inside_lead_time": 1, "enforced_components": 2}
    assert s["lost_by_cause"] is None and s["checks"] is None


def test_summarize_objects_zero_cover_count_and_unconstrained_without_overtime():
    D, res, mat = make_world(ot_on=False)
    res["constrained"] = False
    res["inv"][("A", HM[0])] = 0.0           # A at 0 days at the end of Dec (next month demand is 100)
    res["inv"][("B", HM[1])] = 0.0           # B's next-month (Feb) demand is 50 -> 0 days too; B in Jan has demand 0 next? uses Feb = 50
    s = summarize_objects(fake_solver(D, res, mat), D, res, mat)
    assert s["plan_mode"] == "UNCONSTRAINED" and s["overtime_person_hours"] is None
    assert s["skus_at_zero_days"]["Dec"] == 1 and s["skus_at_zero_days"]["Jan"] == 1
    # last month: next demand is the horizon average; B ends at 0 (average 33.3 > 0.5) and A holds 100
    assert s["skus_at_zero_days"]["Feb"] == 1


def test_summarize_objects_with_no_demand_has_no_fill_rate():
    D, res, mat = make_world()
    D["demand"] = {"A": [0.0, 0.0, 0.0], "B": [0.0, 0.0, 0.0]}
    res["short"] = {}
    s = summarize_objects(fake_solver(D, res, mat), D, res, mat)
    assert s["fill_pct"] is None and s["demand_total"] == 0.0


# ---------- the preview subprocess runner ----------
RUNNER = ROOT / "moz_planner" / "solver_runner.py"


@pytest.mark.parametrize("mode,expected_runs", [("both", [False, True]), ("unconstrained", [False]), ("constrained", [True])])
def test_preview_runner_writes_one_summary_per_requested_mode(tmp_path, monkeypatch, mode, expected_runs):
    D, res, mat = make_world()
    S = fake_solver(D, res, mat)
    monkeypatch.setitem(sys.modules, "moz_rsa_solver_lines", S)
    out = tmp_path / "preview_summary.json"
    monkeypatch.setattr(sys, "argv", [str(RUNNER), "input.xlsx", mode, str(out)])
    runpy.run_path(str(RUNNER), run_name="__main__")
    assert S.calls[0] == ("read", "input.xlsx") and [c[1] for c in S.calls[1:]] == expected_runs
    written = json.loads(out.read_text(encoding="utf-8"))
    assert set(written) == {"unconstrained" if not c else "constrained" for c in expected_runs}
    for m, s in written.items():
        assert s["source"] == "preview" and s["plan_mode"] == m.upper() and s["shortfall_total"] == 60.0


# ---------- python -m moz_planner / python -m moz_planner.agent / worker/main.py ----------
def test_python_dash_m_moz_planner_runs_the_cli(monkeypatch, capsys, sandbox):
    monkeypatch.setattr(sys, "argv", ["moz_planner", "audit", "--last", "3"])
    with pytest.raises(SystemExit) as e:
        runpy.run_module("moz_planner", run_name="__main__")
    assert e.value.code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["events"] == [] and out["chain"] == [True, "ok"]


def test_python_dash_m_moz_planner_agent_dispatches_to_chat_main(monkeypatch):
    from moz_planner.agent import chat
    seen = {}

    async def fake_chat(user, current_input, model, user_settings=False, env=None):
        seen.update(user=user, model=model, user_settings=user_settings, env=env)
    monkeypatch.setattr(chat, "chat", fake_chat)
    monkeypatch.setattr(sys, "argv", ["moz_planner.agent", "chat", "--user", "valter", "--model", "haiku", "--user-settings", "--login"])
    runpy.run_module("moz_planner.agent", run_name="__main__")
    assert seen["user"] == "valter" and seen["model"] == "haiku" and seen["user_settings"] is True
    assert seen["env"] == chat.SUBSCRIPTION_ENV


def test_worker_main_migrates_then_polls_for_jobs(monkeypatch, capsys):
    sys.path.insert(0, str(ROOT / "api"))
    from app import main as app_main
    from app import worker_loop
    calls = []
    monkeypatch.setattr(app_main, "migrate", lambda: calls.append("migrate"))
    monkeypatch.setattr(worker_loop, "run_forever", lambda *a, **k: calls.append("loop"))
    runpy.run_path(str(pathlib.Path(ROOT / "worker" / "main.py")), run_name="__main__")
    assert calls == ["migrate", "loop"] and "waiting for jobs" in capsys.readouterr().out


def test_worker_main_import_does_not_start_anything(monkeypatch):
    sys.path.insert(0, str(ROOT / "api"))
    from app import worker_loop
    monkeypatch.setattr(worker_loop, "run_forever", lambda *a, **k: pytest.fail("must not run on import"))
    ns = runpy.run_path(str(ROOT / "worker" / "main.py"), run_name="worker_main_import")
    assert callable(ns["migrate"])
