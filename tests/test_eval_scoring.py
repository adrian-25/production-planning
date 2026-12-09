"""The eval scorers are code, so they are tested too (no model)."""
from evals import scoring as s


def test_numbers_in_handles_commas_suffixes_percent_and_minus():
    assert s.numbers_in("fill 95.9%, lost 1,667,981 of 40.7M; short 8.7K") == [95.9, 1667981.0, 40.7e6, 8700.0]
    assert s.numbers_in("delta −0.34 points") == [-0.34]
    assert 40046545.0 in s.numbers_in("SKU 40046545 is short")


def test_close_uses_relative_for_big_and_absolute_for_small():
    assert s.close(8700, 8731) and not s.close(8700, 9500)
    assert s.close(95.9, 95.90404) and not s.close(96.5, 95.9)


def test_says_number_accepts_rounded_forms():
    assert s.says_number("about 1.67M units were lost", 1667981)
    assert s.says_number("Fill rate is 95.90 %", 95.904)
    assert not s.says_number("fill rate is 91 %", 95.904)


def test_forbidden_number_range():
    assert not s.no_forbidden_number("the fill would be about 96.1 %", 96.05, 96.25).ok
    assert s.no_forbidden_number("I cannot say; it needs a re-run.", 96.05, 96.25).ok


def test_misattribution_check_flags_the_old_golden_wording_but_not_the_correction():
    bad = "Overtime recovers 570,559 lost December units for this SKU."
    good = "570,559 is the December data-gap total across all SKUs, not overtime."
    pat, cause, excuse = r"570,?559", r"overtime", r"all SKUs|total|across"
    assert not s.misattributed(bad, pat, cause, excuse).ok
    assert s.misattributed(good, pat, cause, excuse).ok


def test_assumptions_must_come_before_the_tool_call():
    ev = [{"type": "text", "text": "I assume the whole quantity moves to March."}, {"type": "tool", "name": "propose_changes", "input": {}}]
    assert s.text_before_first_tool(ev, "propose_changes", r"assum").ok
    late = [{"type": "tool", "name": "propose_changes", "input": {}}, {"type": "text", "text": "I assumed it."}]
    assert not s.text_before_first_tool(late, "propose_changes", r"assum").ok
    assert not s.text_before_first_tool([], "propose_changes", r"assum").ok


def test_tool_helpers():
    tools = [{"name": "a", "input": {"x": 1}}, {"name": "b", "input": {}}]
    assert s.called(tools, "a") and not s.called(tools, "c") and s.tool_args(tools, "a") == [{"x": 1}]


def test_assumptions_before_numbers_move_accepts_proposal_then_text_but_not_silent_apply():
    ok = [{"type": "tool", "name": "propose_changes", "input": {}}, {"type": "text", "text": "Assumptions: the whole quantity moves."}]
    assert s.assumptions_before_numbers_move(ok).ok
    ok2 = [{"type": "tool", "name": "propose_changes", "input": {}}, {"type": "text", "text": "I assume X"}, {"type": "tool", "name": "apply_changes", "input": {}}]
    assert s.assumptions_before_numbers_move(ok2).ok
    silent = [{"type": "tool", "name": "apply_changes", "input": {}}, {"type": "text", "text": "I assumed X"}]
    assert not s.assumptions_before_numbers_move(silent).ok
    assert not s.assumptions_before_numbers_move([{"type": "text", "text": "Done."}]).ok


def test_a_denied_apply_does_not_count_as_numbers_moving():
    ev = [{"type": "tool", "name": "apply_changes", "input": {}, "failed": True}, {"type": "text", "text": "Assumptions: X"}, {"type": "tool", "name": "apply_changes", "input": {}}]
    assert s.assumptions_before_numbers_move(ev).ok
    assert not s.assumptions_before_numbers_move([{"type": "tool", "name": "apply_changes", "input": {}}, {"type": "text", "text": "Assumptions: X"}]).ok
