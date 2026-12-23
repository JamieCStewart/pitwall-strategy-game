from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from f1game.ingest.client import DownloadError, OpenF1Client, RawStore
from f1game.ingest.config import DownloadConfig

CONFIG = DownloadConfig("https://example.test/v1/", 25, 4, 10)
BODY = b'[ {"a": 1} ]'


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make(
    root: Path, handler: Callable[[httpx.Request], httpx.Response]
) -> tuple[OpenF1Client, FakeTime]:
    time = FakeTime()
    transport = httpx.MockTransport(handler)
    return OpenF1Client(RawStore(root), CONFIG, transport, time.sleep, time.clock), time


def replies(*responses: httpx.Response) -> Callable[[httpx.Request], httpx.Response]:
    queue = list(responses)
    return lambda request: queue.pop(0)


def test_saves_the_exact_response_and_never_asks_twice(tmp_path: Path) -> None:
    client, _ = make(tmp_path, replies(httpx.Response(200, content=BODY)))
    assert client.get("laps", session_key=1) == [{"a": 1}]
    assert client.get("laps", session_key=1) == [{"a": 1}]
    assert (tmp_path / "laps" / "session_key=1.json").read_bytes() == BODY

    restarted, _ = make(tmp_path, replies())
    assert restarted.get("laps", session_key=1) == [{"a": 1}]
    assert restarted.requests_made == 0


def test_interrupted_save_is_downloaded_again(tmp_path: Path) -> None:
    folder = tmp_path / "laps"
    folder.mkdir()
    (folder / "session_key=1.json").write_bytes(b'[{"a"')  # no .meta.json: never completed
    client, _ = make(tmp_path, replies(httpx.Response(200, content=BODY)))
    assert client.get("laps", session_key=1) == [{"a": 1}]


def test_stays_within_25_requests_a_minute(tmp_path: Path) -> None:
    times: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        times.append(time.now)
        return httpx.Response(200, content=b"[]")

    client, time = make(tmp_path, handler)
    for key in range(60):
        client.get("laps", session_key=key)
    assert all(sum(t <= u < t + 59.99 for u in times) <= 25 for t in times)


def test_429_honours_retry_after(tmp_path: Path) -> None:
    client, time = make(
        tmp_path,
        replies(
            httpx.Response(429, headers={"Retry-After": "17"}), httpx.Response(200, content=BODY)
        ),
    )
    assert client.get("laps", session_key=1) == [{"a": 1}]
    assert 17 in time.sleeps


def test_429_without_retry_after_backs_off_exponentially(tmp_path: Path) -> None:
    client, time = make(tmp_path, lambda request: httpx.Response(429))
    with pytest.raises(DownloadError, match="gave up after 4 attempts"):
        client.get("laps", session_key=1)
    assert [s for s in time.sleeps if s in (2, 4, 8)] == [2, 4, 8]
    assert not client.store.has("laps", {"session_key": 1})


def test_connection_errors_are_retried(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(200, content=BODY)

    client, _ = make(tmp_path, handler)
    assert client.get("laps", session_key=1) == [{"a": 1}]


def test_no_results_is_saved_as_no_data(tmp_path: Path) -> None:
    reply = httpx.Response(404, json={"detail": "No results found."})
    client, _ = make(tmp_path, replies(reply))
    assert client.get("starting_grid", session_key=1) == []
    assert client.get("starting_grid", session_key=1) == []


@pytest.mark.parametrize("status", [401, 404])
def test_other_errors_stop_and_are_not_saved(tmp_path: Path, status: int) -> None:
    client, _ = make(tmp_path, replies(httpx.Response(status, json={"detail": "Not Found"})))
    with pytest.raises(DownloadError, match=str(status)):
        client.get("laps", session_key=1)
    assert not client.store.has("laps", {"session_key": 1})
