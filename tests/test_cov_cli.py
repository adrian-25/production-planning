"""The command line: propose / apply / reject / query / compare / audit / run, with every refusal printed as JSON and exit code 2."""
import json

import pytest

from conftest import REF_CO
from cov_helpers import base, write
from moz_planner import cli


def run(capsys, *argv):
    code = cli.main([str(a) for a in argv])
    return code, json.loads(capsys.readouterr().out)


@pytest.fixture()
def wb(tmp_path):
    return write(tmp_path, base())


def changes_file(tmp_path, new=45):
    p = tmp_path / "c.json"
    p.write_text(json.dumps([{"sheet": "Material_Master", "key": {"Component": 7001}, "column": "Lead_Time_Days", "old": 30, "new": new, "reason": "supplier says so", "source": "user_stated"}]), encoding="utf-8")
    return p


def test_propose_apply_and_audit_round_trip(capsys, sandbox, wb, tmp_path):
    code, cs = run(capsys, "propose", wb, changes_file(tmp_path), "--user", "valter", "--reason", "lead time")
    assert code == 0 and cs["status"] == "pending"
    code, out = run(capsys, "apply", cs["id"], "--user", "punyadeep")
    assert code == 0 and out["status"] == "applied" and out["output_path"].endswith("_v1.xlsx")
    code, aud = run(capsys, "audit", "--last", "5")
    assert aud["chain"] == [True, "ok"] and [e["event"] for e in aud["events"]] == ["propose", "apply"]


def test_apply_by_a_planner_and_reject_are_reported(capsys, sandbox, wb, tmp_path):
    _, cs = run(capsys, "propose", wb, changes_file(tmp_path), "--user", "valter", "--reason", "lead time")
    code, out = run(capsys, "apply", cs["id"], "--user", "valter")
    assert code == 2 and "may not approve changes" in out["refused"]
    code, out = run(capsys, "reject", cs["id"], "--user", "punyadeep", "--why", "not now")
    assert code == 0 and out["status"] == "rejected_by_human"
    code, out = run(capsys, "apply", cs["id"], "--user", "punyadeep")
    assert code == 2 and "not pending" in out["refused"]


def test_query_with_filters_columns_and_row_ranges(capsys):
    code, out = run(capsys, "query", REF_CO, "Material_Bottlenecks", "--filter", "RM/PM Code:eq:10010670", "--columns", "RM/PM Code,Description", "--limit", "5")
    assert code == 0 and out["matched"] == 1 and out["rows"][0]["Description"] == "PP BOBBIN T-TYPE #39"
    code, out = run(capsys, "query", REF_CO, "Dashboard", "--rows", "7-9")
    assert code == 0 and out["kind"] == "raw" and out["row_range"] == [7, 9]
    code, out = run(capsys, "query", REF_CO, "Nope")
    assert code == 2 and "no sheet" in out["refused"]


def test_compare_prints_the_comparison(capsys):
    code, out = run(capsys, "compare", REF_CO, REF_CO)
    assert code == 0 and out["fill_pct"]["delta_points"] == 0 and out["headline"].startswith("Fill ")
