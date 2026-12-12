"""Settings from the environment, plus the agent's fixed limits.

`.env` is loaded into the process environment on import, so LangChain providers
find their own keys too (e.g. DEEPSEEK_API_KEY) and switching provider stays a
`.env` change. Limits are plain constants: they are part of the agent's design,
not deployment configuration.
"""

from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError
from pydantic_settings import BaseSettings

load_dotenv()

# Graph limits
MAX_CLARIFY_ROUNDS = 2  # ask at most twice, then proceed on stated assumptions
MAX_BROADENS = 2  # spec: broaden the search "at most twice"
MIN_RELEVANT_POSTINGS = 30  # fewer than this triggers a broadened search
MAX_FETCH_TURNS = 3  # model turns inside one fetch step
MAX_CALLS_PER_FETCH = 6  # Adzuna calls per fetch step; caps quota use per run
SCREEN_CHUNK = 150  # posting titles per relevance-screening call
ANALYSIS_BATCH = 40  # postings per parallel extraction call; keeps each prompt small


class Settings(BaseSettings):
    adzuna_app_id: str
    adzuna_app_key: str
    adzuna_cache_dir: Path | None = None  # local development only
    adzuna_offline: bool = False  # replay ADZUNA_CACHE_DIR only: demos and UI work, no quota
    llm_model: str = "deepseek:deepseek-v4-pro"  # intake, planning, broadening, brief
    llm_fast_model: str = "deepseek:deepseek-flash"  # tool calling, screening, extraction


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        missing = ", ".join(str(err["loc"][0]).upper() for err in exc.errors())
        raise RuntimeError(f"Missing settings: {missing}. Copy .env.example to .env.") from None
