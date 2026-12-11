"""Chat models and the schema-validated call helper used by every LLM node.

Model ids look like "deepseek:deepseek-v4-pro" and are resolved by LangChain's
`init_chat_model`, so the code never imports a provider directly.
"""

from functools import lru_cache
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from pydantic import BaseModel

from scout.config import get_settings


@lru_cache(maxsize=2)
def chat_model(fast: bool = False) -> BaseChatModel:
    settings = get_settings()
    model = settings.llm_fast_model if fast else settings.llm_model
    return init_chat_model(model, temperature=0, timeout=90, max_retries=2)


def structured[T: BaseModel](schema: type[T], *, fast: bool = False) -> Runnable[Any, T]:
    """An LLM call whose output is parsed and validated as `schema`.

    Malformed output is retried once on the same model, then the other model
    (fast <-> strong) gets one attempt before the error reaches the caller.
    """
    primary = chat_model(fast).with_structured_output(schema).with_retry(stop_after_attempt=2)
    backup = chat_model(not fast).with_structured_output(schema)
    return primary.with_fallbacks([backup])
