"""Chat models and the schema-validated call helper used by every LLM node.

Model ids look like "deepseek:deepseek-v4-pro" and are resolved by LangChain's
`init_chat_model`, so the code never imports a provider directly.
"""

from functools import lru_cache
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from scout.config import get_settings


@lru_cache(maxsize=2)
def chat_model(fast: bool = False) -> BaseChatModel:
    settings = get_settings()
    model = settings.llm_fast_model if fast else settings.llm_model
    return init_chat_model(model, temperature=0, timeout=90, max_retries=2)


def _require(result: Any) -> Any:
    # with_structured_output returns None (no error) when the model answers in plain text
    # instead of calling the schema tool; make that an error so it is retried like bad JSON.
    if result is None:
        raise ValueError("the model answered without the requested structured output")
    return result


def structured[T: BaseModel](schema: type[T], *, fast: bool = False) -> Runnable[Any, T]:
    """An LLM call whose output is parsed and validated as `schema`.

    Malformed or missing output is retried once on the same model, then the other
    model (fast <-> strong) gets one attempt before the error reaches the caller.
    """

    def parsed(fast: bool) -> Runnable[Any, T]:
        return chat_model(fast).with_structured_output(schema) | RunnableLambda(_require)

    return parsed(fast).with_retry(stop_after_attempt=2).with_fallbacks([parsed(not fast)])
