"""A shared HTTP client with retries and backoff for the free public APIs we use."""

from __future__ import annotations

import logging

import httpx
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from krishicast import __version__
from krishicast.config import get_settings

log = logging.getLogger(__name__)

USER_AGENT = f"krishicast/{__version__} (crop yield research project)"


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.TransportError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (429, 500, 502, 503, 504)
    return False


def make_client() -> httpx.Client:
    return httpx.Client(
        timeout=get_settings().http_timeout_s,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )


_backoff = wait_exponential(multiplier=2, min=2, max=120)


def _wait(retry_state) -> float:
    """Exponential backoff, but at least a minute after a 429.

    Free APIs (Open-Meteo, NASA POWER) count requests per minute; retrying a
    429 after 2-4 seconds only adds more requests to the same minute.
    """
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
        retry_after = exc.response.headers.get("Retry-After", "")
        return float(retry_after) if retry_after.isdigit() else 65.0
    return _backoff(retry_state)


@retry(
    retry=retry_if_exception(_is_retryable),
    wait=_wait,
    stop=stop_after_attempt(6),
    before_sleep=before_sleep_log(log, logging.WARNING),
    reraise=True,
)
def get(client: httpx.Client, url: str, params: dict | None = None) -> httpx.Response:
    """GET with retries on network errors, rate limits (429) and server errors."""
    response = client.get(url, params=params)
    response.raise_for_status()
    return response
