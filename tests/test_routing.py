from scout.config import ANALYSIS_BATCH, MAX_BROADENS, MAX_CLARIFY_ROUNDS, MIN_RELEVANT_POSTINGS
from scout.graph import route_after_intake, route_after_plan, route_after_screen
from scout.schemas import ClarifyingQuestion, HiringRequest, Posting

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


def screened(count: int, broadens: int = 0) -> dict:
    postings = {str(i): Posting(id=str(i), title="Data Analyst") for i in range(count)}
    return {
        "request": HiringRequest(role="Data Analyst", location="Bangalore"),
        "postings": postings,
        "relevant_ids": list(postings),
        "broadens": broadens,
    }


def test_enough_postings_fans_out_one_batch_per_chunk():
    sends = route_after_screen(screened(ANALYSIS_BATCH * 5 + 1))  # e.g. 201 postings
    assert [s.node for s in sends] == ["analyse_batch"] * 6
    assert [len(s.arg["batch"]) for s in sends] == [ANALYSIS_BATCH] * 5 + [1]


def test_too_few_postings_broadens_at_most_twice():
    few = MIN_RELEVANT_POSTINGS - 1
    assert route_after_screen(screened(few, broadens=0)) == "broaden"
    assert route_after_screen(screened(few, broadens=MAX_BROADENS - 1)) == "broaden"
    sends = route_after_screen(screened(few, broadens=MAX_BROADENS))
    assert sum(len(s.arg["batch"]) for s in sends) == few  # continues with what it has


def test_nothing_relevant_skips_analysis():
    assert route_after_screen(screened(0, broadens=MAX_BROADENS)) == "compute_stats"
