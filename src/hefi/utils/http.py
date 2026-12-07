"""HTTP client with retries, timeouts, rate limiting, and pagination hooks."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from hefi.utils.cache import FileCache
from hefi.utils.rate_limit import RateLimiter

logger = logging.getLogger(__name__)


class HttpError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class HttpClient:
    """Shared HTTP helper for collectors."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 60.0,
        max_retries: int = 5,
        backoff_base_seconds: float = 1.5,
        user_agent: str = "HEFI-collector/0.1",
        rate_limiter: RateLimiter | None = None,
        cache: FileCache | None = None,
        source_id: str = "default",
    ) -> None:
        self.timeout = timeout_seconds
        self.max_retries = max_retries
        self.backoff_base_seconds = backoff_base_seconds
        self.user_agent = user_agent
        self.rate_limiter = rate_limiter
        self.cache = cache
        self.source_id = source_id
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            headers={"User-Agent": user_agent, "Accept": "*/*"},
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
        cache_suffix: str = ".bin",
        use_cache: bool = True,
    ) -> httpx.Response:
        if use_cache and cache_key and self.cache:
            hit = self.cache.get(self.source_id, cache_key, suffix=cache_suffix)
            if hit:
                logger.info("cache hit %s %s", self.source_id, cache_key)
                content = hit.path.read_bytes()
                return httpx.Response(
                    200,
                    content=content,
                    request=httpx.Request(method, url),
                    headers={"X-HEFI-Cache": "HIT"},
                )

        response = self._request_with_retry(method, url, params=params, headers=headers)

        if use_cache and cache_key and self.cache and response.status_code == 200:
            self.cache.put_bytes(
                self.source_id,
                cache_key,
                response.content,
                suffix=cache_suffix,
                url=str(response.url),
                extra={"status_code": response.status_code},
            )
        return response

    def get_bytes(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
        cache_suffix: str = ".bin",
        use_cache: bool = True,
    ) -> bytes:
        response = self.request(
            "GET",
            url,
            params=params,
            headers=headers,
            cache_key=cache_key,
            cache_suffix=cache_suffix,
            use_cache=use_cache,
        )
        if response.status_code >= 400:
            raise HttpError(
                f"GET {url} failed: HTTP {response.status_code}",
                status_code=response.status_code,
            )
        return response.content

    def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
        cache_suffix: str = ".txt",
        use_cache: bool = True,
        encoding: str | None = None,
    ) -> str:
        content = self.get_bytes(
            url,
            params=params,
            headers=headers,
            cache_key=cache_key,
            cache_suffix=cache_suffix,
            use_cache=use_cache,
        )
        return content.decode(encoding or "utf-8")

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
        use_cache: bool = True,
    ) -> Any:
        text = self.get_text(
            url,
            params=params,
            headers=headers,
            cache_key=cache_key,
            cache_suffix=".json",
            use_cache=use_cache,
        )
        import json

        return json.loads(text)

    def paginate(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        page_param: str = "page",
        start_page: int = 1,
        extract_page: Callable[[Any, int], tuple[list[Any], int | None]],
        cache_key_prefix: str | None = None,
        max_pages: int | None = None,
    ) -> Iterator[Any]:
        """Generic pagination hook.

        ``extract_page(payload, page)`` must return ``(items, total_pages_or_None)``.
        """
        page = start_page
        total_pages: int | None = None
        while True:
            if max_pages is not None and page > max_pages:
                break
            if total_pages is not None and page > total_pages:
                break

            page_params = dict(params or {})
            page_params[page_param] = page
            cache_key = (
                f"{cache_key_prefix}:page={page}" if cache_key_prefix else None
            )
            payload = self.get_json(
                url,
                params=page_params,
                headers=headers,
                cache_key=cache_key,
            )
            items, total_pages = extract_page(payload, page)
            if not items:
                break
            yield from items
            page += 1
            if total_pages is None and len(items) == 0:
                break

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        attempts = max(1, self.max_retries)

        @retry(
            reraise=True,
            stop=stop_after_attempt(attempts),
            wait=wait_exponential(
                multiplier=self.backoff_base_seconds, min=1, max=60
            ),
            retry=retry_if_exception_type((httpx.TransportError, httpx.TimeoutException)),
        )
        def _do() -> httpx.Response:
            if self.rate_limiter:
                self.rate_limiter.wait()
            logger.debug("%s %s params=%s", method, url, params)
            response = self._client.request(
                method, url, params=params, headers=headers
            )
            # Retry transient server / rate-limit responses
            if response.status_code in {429, 500, 502, 503, 504}:
                raise httpx.TransportError(
                    f"transient HTTP {response.status_code} for {url}"
                )
            return response

        return _do()
