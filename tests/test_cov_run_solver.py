"""run_solver: the full-run path, the preview path and every refusal, with a tiny stand-in solver (no real solver is run here).

The stand-in is a real script in a temp 'solver' folder with its own SHA256SUMS, so the hash check, the command line, the streaming of
stages, the workbook parsing and the cross-check of printed totals all run for real. It 'solves' by copying the reference workbooks."""
import hashlib
import json
import subprocess
import sys
import types

import pytest

from conftest import DEC_HYBRID, NOV_IN, REF_CO, REF_UN
from moz_planner import audit, config
from moz_planner.agent.session import registry
from moz_planner.tools import run_solver as rs

FAKE_SOLVER = """import os, shutil, sys
inp, base = sys.argv[1], sys.argv[2]
mode = [a for a in sys.argv[3:] if a.startswith('--mode=')][0].split('=', 1)[1]
if os.environ.get('FAKE_SOLVER_FAIL'):
    sys.stderr.write('Traceback: the LP is infeasible')
    sys.exit(3)
print('[ELIGIBILITY] source SKU_MASTER', flush=True)
stem = base[:-5]
if mode in ('both', 'unconstrained'):
    print('[UNCONSTRAINED] components 194 | x', flush=True)
    print('[UNCONSTRAINED] SKUs 404 | demand 1,000 | production 900 | shortfall 100 | fill 90.0%%', flush=True)
    shutil.copy(%r, stem + '_Unconstrained.xlsx')
if mode in ('both', 'constrained'):
    print('[CONSTRAINED] production dropped 12', flush=True)
    print('[CONSTRAINED] SKUs 404 | demand 1,000 | production 800 | shortfall 200 | fill 80.0%%', flush=True)
    shutil.copy(%r, stem + '_Constrained.xlsx')
"""


@pytest.fixture()
def solver(tmp_path, monkeypatch, sandbox):
    d = tmp_path / "solver"
    d.mkdir()
    f = d / "moz_rsa_solver_lines.py"
    f.write_text(FAKE_SOLVER % (str(REF_UN), str(REF_CO)), encoding="utf-8")
    (d / "SHA256SUMS").write_text(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  solver/moz_rsa_solver_lines.py\n", encoding="utf-8")
    monkeypatch.setattr(config, "SOLVER_DIR", d)
    monkeypatch.setattr(config, "SOLVER_FILE", f)
    return f


def refused(*a, **kw):
    with pytest.raises(rs.RunRefused) as e:
        rs.run_solver(*a, **kw)
    return str(e.value)


# ---------- full runs ----------
def test_full_run_reports_stages_parses_both_workbooks_and_crosschecks_printed_totals(solver):
    stages: list = []
    m = rs.run_solver(NOV_IN, "both", "full_both", "punyadeep", on_progress=stages.append)
    assert m["kind"] == "full" and m["mode"] == "both" and m["approved_by"] == "punyadeep" and m["input_sha256"] == config.sha256_file(NOV_IN)
    assert set(m["outputs"]) == {"unconstrained", "constrained"} and all(p.endswith(".xlsx") for p in m["outputs"].values())
    assert stages[0] == "Reading and checking the input" and stages[-1] == "Reading the finished workbooks to build the summary"
    assert "Input read and checked. Solving the Unconstrained plan" in stages
    assert "Constrained plan solved. Writing its workbook" in stages           # from the 'production dropped' line
    assert m["summaries"]["constrained"]["plan_mode"] == "CONSTRAINED" and abs(m["summaries"]["constrained"]["fill_pct"] - 95.9) < 0.05
    assert m["summaries"]["constrained"]["solver_printed"] == {"skus": 404, "demand": 1000, "production": 800, "shortfall": 200, "fill_pct": 80.0}
    assert m["summaries"]["unconstrained"]["solver_printed"]["fill_pct"] == 90.0
    assert "fill 80.0%" in m["stdout_tail"]
    run_dir = config.OUTPUTS_DIR / "full_both"
    assert json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))["name"] == "full_both"
    assert registry()["full_both"]["constrained"]["path"] == m["outputs"]["constrained"]           # the run is now findable by name/mode
    events = [e["event"] for e in audit.read()]
    assert events[-2:] == ["run_start", "run_done"] and audit.read(event="run_done")[-1]["fill"]["unconstrained"] is not None


def test_full_run_of_one_mode_only_reads_that_workbook(solver):
    m = rs.run_solver(NOV_IN, "constrained", "full_con", "punyadeep")           # no progress callback is fine too
    assert set(m["outputs"]) == {"constrained"} and set(m["summaries"]) == {"constrained"}
    assert not (config.OUTPUTS_DIR / "full_con" / "full_con_Unconstrained.xlsx").exists()


def test_full_run_without_printed_totals_has_no_crosscheck(solver, monkeypatch):
    real = rs._run_streaming

    def quiet(cmd, cwd, timeout_s, mode, on_progress):
        cp = real(cmd, cwd, timeout_s, mode, on_progress)
        return subprocess.CompletedProcess(cp.args, cp.returncode, "", cp.stderr)
    monkeypatch.setattr(rs, "_run_streaming", quiet)
    m = rs.run_solver(NOV_IN, "unconstrained", "full_quiet", "punyadeep")
    assert "solver_printed" not in m["summaries"]["unconstrained"]


def test_a_crashing_solver_is_reported_with_its_error_and_logged(solver, monkeypatch):
    monkeypatch.setenv("FAKE_SOLVER_FAIL", "1")
    why = refused(NOV_IN, "both", "full_fail", "punyadeep")
    assert why.startswith("solver failed:") and "the LP is infeasible" in why
    assert "the LP is infeasible" in audit.read(event="run_failed")[-1]["stderr"]
    assert not (config.OUTPUTS_DIR / "full_fail" / "manifest.json").exists()


# ---------- refusals, in order ----------
def test_bad_mode_and_bad_name_are_refused_before_anything_is_touched(solver):
    assert "mode must be" in refused(NOV_IN, "fastest", "ok_name", "punyadeep")
    for bad in ("has space", "semi;colon", "../up", ""):
        assert "name must start with a letter or digit" in refused(NOV_IN, "both", bad, "punyadeep")
    assert not config.OUTPUTS_DIR.exists() or not list(config.OUTPUTS_DIR.iterdir())


def test_only_an_approver_may_start_a_run(solver):
    for user in ("valter", "guest", "nobody"):
        assert "may not approve a solver run" in refused(NOV_IN, "both", "who", user)
    last = audit.read(event="refuse")[-1]
    assert last["why"] == "role" and last["tool"] == "run_solver"


def test_a_modified_solver_is_never_run(solver):
    solver.write_text(solver.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
    assert "does not match solver/SHA256SUMS" in refused(NOV_IN, "both", "tamper", "punyadeep")
    assert audit.read(event="refuse")[-1]["why"] == "solver hash mismatch"


def test_an_input_with_validation_errors_is_refused_with_the_error_texts(solver):
    why = refused(DEC_HYBRID, "both", "bad_input", "punyadeep")
    assert why.startswith("input has validation errors; fix them first: ") and len(why) > 60
    ev = audit.read(event="refuse")[-1]
    assert ev["why"] == "validation errors" and ev["errors"] and all(isinstance(x, str) for x in ev["errors"])
    assert not (config.OUTPUTS_DIR / "bad_input").exists()


# ---------- preview ----------
def fake_preview_run(returncode=0, stderr="", payload=None):
    seen: dict = {}

    def run(cmd, **kw):
        seen.update(cmd=cmd, kw=kw)
        if returncode == 0:
            pathlib_out = cmd[-1]
            with open(pathlib_out, "w", encoding="utf-8") as f:
                json.dump(payload or {}, f)
        return subprocess.CompletedProcess(cmd, returncode, "preview stdout", stderr)
    return run, seen


def test_preview_run_calls_the_preview_runner_and_stores_its_summary(solver, monkeypatch):
    payload = {"constrained": {"source": "preview", "plan_mode": "CONSTRAINED", "fill_pct": 91.5}}
    run, seen = fake_preview_run(payload=payload)
    monkeypatch.setattr(rs, "subprocess", types.SimpleNamespace(run=run, CompletedProcess=subprocess.CompletedProcess))
    stages: list = []
    m = rs.run_solver(NOV_IN, "constrained", "prev1", "punyadeep", preview=True, on_progress=stages.append)
    assert m["kind"] == "preview" and m["outputs"] == {} and m["summaries"] == payload and m["stdout_tail"] == "preview stdout"
    assert seen["cmd"][1:4] == ["-I", "-X", "utf8"] and seen["cmd"][4].endswith("solver_runner.py") and seen["cmd"][6] == "constrained"
    assert seen["kw"]["cwd"] == str(config.OUTPUTS_DIR / "prev1") and seen["kw"]["timeout"] == 1800
    assert stages == ["Reading and checking the input", "Preview: solving (about 15 seconds, no workbook)"]
    assert (config.OUTPUTS_DIR / "prev1" / "manifest_preview.json").exists() and not (config.OUTPUTS_DIR / "prev1" / "manifest.json").exists()
    assert registry()["prev1[preview]"]["constrained"]["summary"]["fill_pct"] == 91.5          # previews register under name[preview]


def test_preview_run_without_a_progress_callback(solver, monkeypatch):
    run, _ = fake_preview_run(payload={})
    monkeypatch.setattr(rs, "subprocess", types.SimpleNamespace(run=run))
    assert rs.run_solver(NOV_IN, "both", "prev2", "punyadeep", preview=True)["summaries"] == {}


def test_a_failing_preview_is_refused_with_the_tail_of_stderr(solver, monkeypatch):
    run, _ = fake_preview_run(returncode=1, stderr="x" * 3000 + "KeyError: 'Plan_Policy'")
    monkeypatch.setattr(rs, "subprocess", types.SimpleNamespace(run=run))
    why = refused(NOV_IN, "both", "prev3", "punyadeep", preview=True)
    assert why.startswith("preview run failed:") and why.endswith("KeyError: 'Plan_Policy'") and len(why) < 1600
    assert audit.read(event="run_failed")[-1]["name"] == "prev3"


# ---------- the streaming runner ----------
def test_streaming_runner_kills_the_solver_when_the_progress_callback_raises(tmp_path):
    script = tmp_path / "chatty.py"
    script.write_text("import time\nprint('[ELIGIBILITY] x', flush=True)\ntime.sleep(60)\n", encoding="utf-8")

    def boom(stage):
        raise RuntimeError("callback failed")
    with pytest.raises(RuntimeError, match="callback failed"):
        rs._run_streaming([sys.executable, str(script)], str(tmp_path), 60, "both", boom)        # returns at once: the child is killed, not waited for


def test_streaming_runner_returns_a_failing_exit_code_and_stderr(tmp_path):
    script = tmp_path / "bad.py"
    script.write_text("import sys\nsys.stderr.write('boom')\nsys.exit(7)\n", encoding="utf-8")
    cp = rs._run_streaming([sys.executable, str(script)], str(tmp_path), 30, "constrained", None)
    assert cp.returncode == 7 and cp.stderr == "boom" and cp.stdout == "" and "time limit" not in cp.stderr


@pytest.mark.parametrize("line,mode,expect", [
    ("[ELIGIBILITY] x", "unconstrained", "Solving the Unconstrained plan"),
    ("[ELIGIBILITY] x", "both", "Solving the Unconstrained plan"),
    ("[ELIGIBILITY] x", "constrained", "Solving the Constrained plan"),
    ("[CONSTRAINED] production dropped 3", "constrained", "Constrained plan solved. Writing its workbook"),
    ("[CONSTRAINED] SKUs 404", "constrained", None),
    ("anything else", "both", None),
])
def test_stage_for_each_marker(line, mode, expect):
    got = rs.stage_for(line, mode)
    assert got is None if expect is None else got.endswith(expect)
