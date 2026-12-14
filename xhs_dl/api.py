"""Minimal EveryInfra API client (standard library only)."""
from __future__ import annotations

import http.client
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid

from . import __version__

API_URL = "https://api.everyinfra.com/api/v1/social"
KEY_URL = ("https://everyinfra.com/app?utm_source=github&utm_medium=tool_repo"
           "&utm_campaign=xiaohongshu-downloader&utm_content=cli_missing_key#keys")
# Problems with the key or balance: every later call would fail the same way, so the whole run stops.
FATAL_STATUS = {401, 402, 403}


class ApiError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status

    @property
    def fatal(self) -> bool:
        return self.status in FATAL_STATUS


class Client:
    """One call() is one POST. Thread-safe; keeps a running total of calls and charges."""

    def __init__(self, key: str | None = None, url: str = API_URL, retries: int = 4, timeout: int = 120, sleep=time.sleep):
        self.key = key or os.environ.get("EVERYINFRA_API_KEY", "").strip()
        if not self.key:
            raise ApiError(f"EVERYINFRA_API_KEY is not set. Get a key: {KEY_URL}", 401)
        self.url, self.retries, self.timeout, self.sleep = url, retries, timeout, sleep
        self.calls, self.charged = 0, 0.0
        self.incomplete = False  # set when a later page failed and only part of the rows was kept
        self._lock = threading.Lock()

    def call(self, action: str, params: dict) -> dict:
        body = json.dumps({"platform": "xiaohongshu", "action": action, "params": params}).encode()
        headers = {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
            "User-Agent": f"xiaohongshu-downloader/{__version__}",
            # The same key is sent on every retry, so a request whose answer was lost is never charged twice.
            "Idempotency-Key": f"xhs-dl-{uuid.uuid4()}",
        }
        for attempt in range(self.retries + 1):
            wait = min(2 ** attempt, 30)
            try:
                req = urllib.request.Request(self.url, data=body, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read())
                with self._lock:
                    self.calls += 1
                    self.charged += (data.get("billing") or {}).get("charged_usd") or 0
                return data
            except urllib.error.HTTPError as exc:
                err = _error(exc)
                if (exc.code != 429 and exc.code < 500) or attempt == self.retries:
                    raise err from None
                retry_after = exc.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    wait = min(int(retry_after), 60)
            except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
                if attempt == self.retries:
                    raise ApiError(f"network error: {exc}") from None
            self.sleep(wait)
        raise AssertionError("unreachable")

    def pages(self, action: str, params: dict, max_pages: int):
        """Yield rows page by page. Each page is one call."""
        token = None
        for _ in range(max_pages):
            data = self.call(action, {**params, "page_token": token} if token else params)
            yield rows_of(data)
            token = data.get("next_page_token")
            if not token:
                return


def rows_of(data: dict) -> list[dict]:
    res = data.get("results")
    if isinstance(res, dict):
        return [res] if res else []
    return res or []


def _error(exc: urllib.error.HTTPError) -> ApiError:
    try:
        err = json.loads(exc.read()).get("error") or {}
    except (OSError, ValueError, AttributeError):
        err = {}
    steps = " ".join(err.get("next_steps") or [])
    text = f"HTTP {exc.code} {err.get('code', '')}: {err.get('message', exc.reason)} {steps}"
    return ApiError(" ".join(text.split()), exc.code)
