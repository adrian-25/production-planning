import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from moz_planner import config  # noqa: E402

FIX = ROOT / "fixtures"
NOV_IN = FIX / "inputs" / "Nov26_input_reconstructed.xlsx"
DEC_SYN = FIX / "inputs" / "SYNTHETIC_Dec26_input.xlsx"
DEC_HYBRID = FIX / "inputs" / "Dec_hybrid_as_received.xlsx"
REF_UN = FIX / "reference" / "MOZ_RSA_WPP_Nov26_v22_OT_Unconstrained.xlsx"
REF_CO = FIX / "reference" / "MOZ_RSA_WPP_Nov26_v22_OT_Constrained.xlsx"


def pytest_addoption(parser):
    parser.addoption("--runslow", action="store_true", default=False, help="run full-solver tests (about 5 min)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--runslow"):
        return
    skip = pytest.mark.skip(reason="needs --runslow")
    for it in items:
        if "slow" in it.keywords:
            it.add_marker(skip)


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    """Redirect every write location (audit, change sets, versioned inputs, run outputs) to a temp folder."""
    runs = tmp_path / "runs"
    monkeypatch.setattr(config, "RUNS_DIR", runs)
    monkeypatch.setattr(config, "CHANGESETS_DIR", runs / "changesets")
    monkeypatch.setattr(config, "INPUTS_DIR", runs / "inputs")
    monkeypatch.setattr(config, "OUTPUTS_DIR", runs / "outputs")
    monkeypatch.setattr(config, "AUDIT_FILE", runs / "audit.jsonl")
    return runs
