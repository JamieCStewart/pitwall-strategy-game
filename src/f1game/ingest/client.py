"""OpenF1 downloads: every response is saved untouched, and never requested twice."""

import hashlib
import json
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from f1game.ingest.config import DownloadConfig

Row = dict[str, Any]
NO_RESULTS = "No results found."
RETRY_STATUSES = {429, 500, 502, 503, 504}


class DownloadError(RuntimeError):
    """A request failed in a way that retrying did not fix."""


class RawStore:
    """Raw responses on disk. The `.meta.json` file is written last and marks a complete save."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _paths(self, endpoint: str, params: dict[str, int]) -> tuple[Path, Path]:
        key = "_".join(f"{k}={v}" for k, v in sorted(params.items()))
        folder = self.root / endpoint
        return folder / f"{key}.json", folder / f"{key}.meta.json"

    def has(self, endpoint: str, params: dict[str, int]) -> bool:
        body, meta = self._paths(endpoint, params)
        return body.exists() and meta.exists()

    def save(
        self, endpoint: str, params: dict[str, int], url: str, status: int, body: bytes
    ) -> None:
        body_path, meta_path = self._paths(endpoint, params)
        body_path.parent.mkdir(parents=True, exist_ok=True)
        meta = {
            "url": url,
            "status": status,
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
        }
        _write_atomic(body_path, body)
        _write_atomic(meta_path, json.dumps(meta, indent=2).encode())

    def load(self, endpoint: str, params: dict[str, int]) -> list[Row]:
        """Rows of a saved response. A saved "no results" answer gives an empty list."""
        body_path, meta_path = self._paths(endpoint, params)
        if not self.has(endpoint, params):
            raise FileNotFoundError(f"{endpoint} {params} has not been downloaded")
        if json.loads(meta_path.read_text())["status"] == 404:
            return []
        rows: list[Row] = json.loads(body_path.read_bytes())
        return rows


def _write_atomic(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".part")
    temporary.write_bytes(data)
    os.replace(temporary, path)


class OpenF1Client:
    def __init__(
        self,
        store: RawStore,
        config: DownloadConfig,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.config = config
        self.requests_made = 0
        self._http = httpx.Client(
            base_url=config.base_url, timeout=config.timeout_seconds, transport=transport
        )
        self._sleep = sleep
        self._clock = clock
        # Even spacing keeps to the limit across an interrupted and restarted run too.
        self._spacing = 60 / config.requests_per_minute
        self._next_at = clock()

    def get(self, endpoint: str, **params: int) -> list[Row]:
        """Rows for a query, from disk if it was ever downloaded before."""
        if not self.store.has(endpoint, params):
            self._download(endpoint, params)
        return self.store.load(endpoint, params)

    def _download(self, endpoint: str, params: dict[str, int]) -> None:
        problem = ""
        wait = 0.0
        for attempt in range(self.config.max_attempts):
            if attempt:
                self._sleep(wait)
            self._wait_for_turn()
            wait = 2.0 ** (attempt + 1)
            try:
                response = self._http.get(endpoint, params=params)
            except httpx.TransportError as error:
                problem = repr(error)
                continue
            if response.status_code in RETRY_STATUSES:
                problem = f"HTTP {response.status_code}"
                wait = _retry_after(response) or wait
                continue
            if response.status_code == 200:
                if not isinstance(response.json(), list):
                    raise DownloadError(f"{response.url}: expected a list of rows")
            elif not _is_no_results(response):
                raise DownloadError(
                    f"{response.url}: HTTP {response.status_code} {response.text[:200]}"
                )
            self.store.save(
                endpoint, params, str(response.url), response.status_code, response.content
            )
            return
        raise DownloadError(
            f"{endpoint} {params}: gave up after {self.config.max_attempts} attempts ({problem})"
        )

    def _wait_for_turn(self) -> None:
        delay = self._next_at - self._clock()
        if delay > 0:
            self._sleep(delay)
        self._next_at = max(self._next_at, self._clock()) + self._spacing
        self.requests_made += 1


def _is_no_results(response: httpx.Response) -> bool:
    if response.status_code != 404:
        return False
    try:
        return bool(response.json().get("detail") == NO_RESULTS)
    except (ValueError, AttributeError):
        return False


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds to wait from a Retry-After header, which holds a number or a date."""
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError):
        return None
