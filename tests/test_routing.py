from scout.config import MAX_BROADENS, MAX_CLARIFY_ROUNDS, MIN_RELEVANT_POSTINGS
from scout.graph import route_after_intake, route_after_plan, route_after_screen
from scout.schemas import ClarifyingQuestion

QUESTION = ClarifyingQuestion(question="Which kind of engineer?")


def test_clear_request_skips_the_pause():
    assert route_after_intake({"open_questions": []}) == "plan_search"


def test_open_questions_pause_until_round_cap():
    assert route_after_intake({"open_questions": [QUESTION], "clarify_rounds": 0}) == "clarify"
    capped = {"open_questions": [QUESTION], "clarify_rounds": MAX_CLARIFY_ROUNDS}
    assert route_after_intake(capped) == "plan_search"


def test_plan_review_is_optional():
    assert route_after_plan({"review_plan": True}) == "review_plan"
    assert route_after_plan({}) == "fetch"


def test_enough_postings_goes_to_analysis():
    state = {"relevant_ids": ["x"] * MIN_RELEVANT_POSTINGS, "broadens": 0}
    assert route_after_screen(state) == "analyse"


def test_too_few_postings_broadens_at_most_twice():
    few = ["x"] * (MIN_RELEVANT_POSTINGS - 1)
    assert route_after_screen({"relevant_ids": few, "broadens": 0}) == "broaden"
    assert route_after_screen({"relevant_ids": few, "broadens": MAX_BROADENS - 1}) == "broaden"
    assert route_after_screen({"relevant_ids": few, "broadens": MAX_BROADENS}) == "analyse"
