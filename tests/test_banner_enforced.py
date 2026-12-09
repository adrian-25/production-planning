"""The mandatory material banner is enforced by code: if a turn used material data and the model did not write the full banner, the app returns it."""
from moz_planner import config
from moz_planner.agent.session import Session


def make():
    return Session(user="guest", current_input="x.xlsx")


def test_no_material_no_banner():
    s = make()
    s.note_text("Fill rate is 95.9 %.")
    assert s.finish_turn() is None


def test_material_used_and_model_dropped_it():
    s = make()
    s.note_material()
    s.note_text("Material Feasibility: CHECKED AGAINST EXISTING STOCK")      # cut short by the model: does not count
    assert s.finish_turn() == config.MATERIAL_BANNER


def test_material_used_and_model_wrote_it_in_full():
    s = make()
    s.note_material()
    s.note_text("Answer.\n" + config.MATERIAL_BANNER)
    assert s.finish_turn() is None


def test_flags_reset_between_turns():
    s = make()
    s.note_material()
    assert s.finish_turn() == config.MATERIAL_BANNER
    assert s.finish_turn() is None
