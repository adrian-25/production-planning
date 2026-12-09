import json

from conftest import DEC_HYBRID, NOV_IN
from moz_planner import cli


def run(capsys, *argv):
    code = cli.main(list(map(str, argv)))
    return code, json.loads(capsys.readouterr().out)


def test_cli_validate_and_inspect(capsys):
    code, out = run(capsys, "validate", DEC_HYBRID)
    assert code == 0 and out["ok"] is False
    code, out = run(capsys, "inspect", NOV_IN)
    assert out["skus"]["total"] == 404


def test_cli_run_needs_an_approver(capsys, sandbox):
    code, out = run(capsys, "run", NOV_IN, "--name", "x", "--preview", "--user", "valter")
    assert code == 2 and "may not approve" in out["refused"]


def test_cli_propose_refusal_prints_reason(capsys, sandbox, tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps([{"sheet": "BOM", "key": {"FG_Material": 1, "Component": 2}, "column": "Qty_Per_FG_Unit", "old": 1, "new": 2,
                              "reason": "x", "source": "user_stated"}]), encoding="utf-8")
    code, out = run(capsys, "propose", NOV_IN, p, "--user", "valter", "--reason", "t")
    assert out["status"] == "rejected" and "not an editable input" in out["errors"][0]["refused"]
