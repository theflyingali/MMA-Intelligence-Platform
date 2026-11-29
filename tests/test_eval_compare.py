"""Value-based comparison for the Text2SQL eval harness."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from evals.text2sql.compare import row_contains, score, values_match


@pytest.mark.parametrize("ref,cand,ok", [
    (2457, 2457.0, True), (8.9, 8.92, True), (8.9, 9.1, False), (0.73, 73, True), (0.73, "73%", True),
    ("José Aldo", "jose  aldo", True), ("Islam Makhachev", "Makhachev", False),
    (date(2024, 9, 14), pd.Timestamp("2024-09-14 23:30", tz="UTC"), True), (None, None, True), (None, 0, False),
    (float("nan"), None, True), (True, 1, False),
])
def test_values_match(ref, cand, ok):
    assert values_match(ref, cand) is ok


def test_row_contains_uses_each_cell_once():
    assert row_contains(["Holloway", "Kattar", 581], ["Kattar", "Holloway"])
    assert not row_contains(["Holloway", 581], ["Holloway", "Holloway"])


REF = pd.DataFrame({"name": ["Anderson Silva", "Demetrious Johnson", "Georges St-Pierre"], "days": [2457, 2142, 2064]})


def test_ordered_list_scores_the_top_answer_whatever_the_columns():
    cand = pd.DataFrame({"fighter": ["anderson silva", "Georges St-Pierre"], "reign_days": [2457, 2064], "x": [1, 2]})
    s = score("ordered_list", REF, cand, ["name", "days"])
    assert s.correct and s.top3_in_order is False


def test_ordered_list_wrong_top_answer():
    cand = pd.DataFrame({"n": ["Demetrious Johnson"], "d": [2142]})
    assert score("ordered_list", REF, cand).correct is False


def test_number_and_row():
    assert score("number", pd.DataFrame({"n": [742]}), pd.DataFrame({"count": [742]})).correct
    assert not score("number", pd.DataFrame({"n": [742]}), pd.DataFrame({"count": [754]})).correct
    ref = pd.DataFrame({"winner": ["Alex Pereira"], "method": ["KO/TKO"], "end_round": [1]})
    assert score("row", ref, pd.DataFrame({"a": ["KO/TKO"], "b": ["Alex Pereira"]}), ["winner", "method"]).correct


def test_list_needs_the_same_set():
    ref = pd.DataFrame({"name": ["A", "B"]})
    assert score("list", ref, pd.DataFrame({"x": ["b", "a"]})).correct
    assert not score("list", ref, pd.DataFrame({"x": ["a"]})).correct
    assert not score("list", ref, pd.DataFrame({"x": ["a", "b", "c"]})).correct


def test_empty_reference_list_means_no_rows():
    empty = pd.DataFrame({"name": []})
    assert score("list", empty, pd.DataFrame({"name": []})).correct
    assert not score("list", empty, pd.DataFrame({"name": ["Someone"]})).correct


def test_failed_candidate_and_rubric_items():
    assert score("number", pd.DataFrame({"n": [1]}), None).correct is False
    s = score("refusal", pd.DataFrame(), None)
    assert not s.scored and s.correct is None


def test_unknown_answer_column_is_an_error():
    with pytest.raises(ValueError, match="answer_columns"):
        score("row", REF, REF, ["nope"])


def test_alternative_answer_columns():
    ref = pd.DataFrame({"height_cm": [193.0], "height_in": [76.0]})
    assert score("row", ref, pd.DataFrame({"inches": [76]}), [["height_cm"], ["height_in"]]).correct
    assert not score("row", ref, pd.DataFrame({"inches": [75]}), [["height_cm"], ["height_in"]]).correct
