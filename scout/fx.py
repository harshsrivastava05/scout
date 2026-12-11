"""Currency conversion with daily ECB reference rates from the Frankfurter API (no key)."""

from functools import lru_cache
from typing import NamedTuple

import httpx

FX_URL = "https://api.frankfurter.dev/v1/latest"


class FxRate(NamedTuple):
    rate: float  # 1 unit of the base currency in the target currency
    date: str  # date the reference rate was published


@lru_cache(maxsize=64)  # ponytail: cached per process; rates change daily, so restart daily
def get_rate(base: str, target: str) -> FxRate:
    """Raises httpx.HTTPError or KeyError when the rate is unavailable."""
    response = httpx.get(FX_URL, params={"base": base, "symbols": target}, timeout=10)
    response.raise_for_status()
    body = response.json()
    return FxRate(float(body["rates"][target]), str(body["date"]))
