"""structured(): malformed or missing output is retried once, then the other model answers."""

from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, ValidationError

from scout import llm


class Answer(BaseModel):
    value: int


class FakeModel:
    def __init__(self, name: str, calls: list[str], *, broken: bool, silent: bool = False):
        self.name, self.calls, self.broken, self.silent = name, calls, broken, silent

    def with_structured_output(self, schema):
        def respond(messages):
            self.calls.append(self.name)
            if self.silent:  # a plain-text answer: LangChain's parser returns None
                return None
            if self.broken:  # what a parser raises on malformed model output
                return schema.model_validate({"value": "not a number"})
            return schema(value=42)

        return RunnableLambda(respond)


def test_malformed_output_is_retried_then_the_backup_model_answers(monkeypatch):
    calls: list[str] = []
    models = {
        False: FakeModel("strong", calls, broken=True),
        True: FakeModel("fast", calls, broken=False),
    }
    monkeypatch.setattr(llm, "chat_model", lambda fast=False: models[fast])

    result = llm.structured(Answer).invoke("question")

    assert result == Answer(value=42)
    assert calls == ["strong", "strong", "fast"]


def test_a_missing_structured_answer_is_retried_like_a_malformed_one(monkeypatch):
    calls: list[str] = []
    models = {
        False: FakeModel("strong", calls, broken=False, silent=True),
        True: FakeModel("fast", calls, broken=False),
    }
    monkeypatch.setattr(llm, "chat_model", lambda fast=False: models[fast])

    assert llm.structured(Answer).invoke("question") == Answer(value=42)
    assert calls == ["strong", "strong", "fast"]


def test_error_reaches_the_caller_when_both_models_fail(monkeypatch):
    calls: list[str] = []
    broken = {fast: FakeModel(str(fast), calls, broken=True) for fast in (False, True)}
    monkeypatch.setattr(llm, "chat_model", lambda fast=False: broken[fast])

    try:
        llm.structured(Answer, fast=True).invoke("question")
    except ValidationError:
        pass
    else:
        raise AssertionError("expected the validation error to surface")
    assert len(calls) == 3  # two tries on the fast model, one on the strong one
