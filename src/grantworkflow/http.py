"""The one route to outside services: polite, cached, and private by default."""

import hashlib
import json
import logging
import math
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

CLIENT_NAME = "research-client"
MIN_INTERVAL = 1.0  # seconds between requests to one host
RETRY_DELAYS = (1.0, 2.0, 4.0)
MAX_RETRY_AFTER = 120.0  # a longer requested wait is reported as a failure
TIMEOUT = 30.0
CACHE_MAX_AGE = timedelta(days=7)

# httpx logs full addresses, which can include the user's NCBI key.
logging.getLogger("httpx").setLevel(logging.WARNING)


class FetchFailed(Exception):
    """No usable answer. `status` is None when the server never replied."""

    def __init__(self, reason: str, status: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class Response:
    url: str  # without the user's contact address or key
    content: bytes
    retrieved_at: datetime
    from_cache: bool = False

    def json(self):
        return json.loads(self.content)


class HttpClient:
    def __init__(
        self,
        cache_dir: Path,
        *,
        contact: str | None = None,
        ncbi_api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._cache_dir = Path(cache_dir)
        self._ncbi_params = {}
        if contact:
            self._ncbi_params |= {"tool": CLIENT_NAME, "email": contact}
        if ncbi_api_key:
            self._ncbi_params["api_key"] = ncbi_api_key
        # Redirects are not followed: they could bypass the per-host rate limit.
        self._client = httpx.Client(
            transport=transport, timeout=TIMEOUT, headers={"User-Agent": CLIENT_NAME}
        )
        self._monotonic = monotonic
        self._sleep = sleep
        self._now = now
        self._next_allowed: dict[str, float] = {}

    def get(
        self,
        url: str,
        params: dict | None = None,
        *,
        expect_json: bool = False,
        usable: Callable[[object], bool] | None = None,
    ) -> Response:
        """Fetch an address. With `expect_json`, an answer that is not JSON is a failure.

        `usable` judges the parsed JSON. It catches services that report errors with status 200,
        so that those answers are not cached.
        """
        request = self._client.build_request("GET", url, params=params)
        return self._fetch(request, expect_json or usable is not None, usable)

    def post_json(self, url: str, body: dict, *, expect_json: bool = False) -> Response:
        return self._fetch(self._client.build_request("POST", url, json=body), expect_json)

    def close(self) -> None:
        self._client.close()

    # --- Fetching ---

    def _fetch(
        self,
        request: httpx.Request,
        expect_json: bool,
        usable: Callable[[object], bool] | None = None,
    ) -> Response:
        # The cache entry and the recorded address are made before private details are added.
        entry = self._cache_path(request)
        cached = self._read_cache(entry)
        if cached:
            return cached

        host = request.url.host
        content = self._send_with_retries(self._add_ncbi_details(request))
        if expect_json:
            try:
                answer = json.loads(content)
            except ValueError:
                raise FetchFailed(f"{host} sent an unreadable answer", 200) from None
            if usable and not usable(answer):
                raise FetchFailed(f"{host} sent an answer in an unexpected form", 200)

        response = Response(str(request.url), content, self._now())
        self._write_cache(entry, response)
        return response

    def _send_with_retries(self, request: httpx.Request) -> bytes:
        host = request.url.host
        for delay in (*RETRY_DELAYS, None):
            self._wait_for_turn(host)
            status = None
            try:
                reply = self._client.send(request)
            except httpx.TimeoutException:
                problem = f"{host} did not answer in time"
            except httpx.RequestError as error:
                problem = f"{host} could not be reached ({type(error).__name__})"
            else:
                status = reply.status_code
                if status == 200:
                    return reply.content
                problem = f"{host} answered with HTTP status {status}"
                if status != 429 and status < 500:
                    raise FetchFailed(problem, status)
                requested = self._retry_after(reply)
                if requested is not None:
                    if requested > MAX_RETRY_AFTER:
                        raise FetchFailed(
                            f"{problem} and asked for a wait of {requested:.0f} seconds", status
                        )
                    if delay is not None:
                        delay = max(delay, requested)
            if delay is None:
                raise FetchFailed(f"{problem} after {len(RETRY_DELAYS)} retries", status)
            self._sleep(delay)
        raise AssertionError("unreachable")

    def _wait_for_turn(self, host: str) -> None:
        wait = self._next_allowed.get(host, 0.0) - self._monotonic()
        if wait > 0:
            self._sleep(wait)
        self._next_allowed[host] = self._monotonic() + MIN_INTERVAL

    def _retry_after(self, reply: httpx.Response) -> float | None:
        value = reply.headers.get("Retry-After", "")
        try:
            seconds = float(value)
        except ValueError:
            try:
                when = parsedate_to_datetime(value)
                seconds = (when - self._now()).total_seconds()
            except (TypeError, ValueError):
                return None
        return seconds if math.isfinite(seconds) and seconds >= 0 else None

    def _add_ncbi_details(self, request: httpx.Request) -> httpx.Request:
        url = request.url
        is_ncbi = url.scheme == "https" and url.host.endswith(".ncbi.nlm.nih.gov")
        if not (self._ncbi_params and is_ncbi and request.method == "GET"):
            return request
        return self._client.build_request("GET", url.copy_merge_params(self._ncbi_params))

    # --- Cache: one file per request, a JSON header line and then the body ---

    def _cache_path(self, request: httpx.Request) -> Path:
        key = b"\n".join([request.method.encode(), str(request.url).encode(), request.content])
        return self._cache_dir / f"{hashlib.sha256(key).hexdigest()}.response"

    def _read_cache(self, entry: Path) -> Response | None:
        try:
            header, content = entry.read_bytes().split(b"\n", 1)
            details = json.loads(header)
            response = Response(
                details["url"], content, datetime.fromisoformat(details["retrieved_at"]), True
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return response if self._now() - response.retrieved_at < CACHE_MAX_AGE else None

    def _write_cache(self, entry: Path, response: Response) -> None:
        header = {"url": response.url, "retrieved_at": response.retrieved_at.isoformat()}
        entry.parent.mkdir(parents=True, exist_ok=True)
        # Written aside and moved, so an interruption cannot leave half an answer.
        temporary = entry.with_suffix(".partial")
        temporary.write_bytes(json.dumps(header).encode() + b"\n" + response.content)
        os.replace(temporary, entry)
