from pathlib import Path

import httpx
import pytest

from f1game.ingest.clean import Tables, clean_race
from f1game.ingest.client import OpenF1Client, RawStore
from f1game.ingest.config import load_config
from f1game.ingest.races import RawRace, get_race

FIXTURES = Path(__file__).parent / "fixtures" / "raw"
AUSTIN_2024 = 9617


def refuse(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"a test tried to use the network: {request.url}")


@pytest.fixture(scope="session")
def offline_client() -> OpenF1Client:
    return OpenF1Client(RawStore(FIXTURES), load_config()[0], httpx.MockTransport(refuse))


@pytest.fixture(scope="session")
def raw(offline_client: OpenF1Client) -> RawRace:
    return get_race(offline_client, 2024, AUSTIN_2024)


@pytest.fixture(scope="session")
def tables(raw: RawRace) -> Tables:
    return clean_race(raw, load_config()[1])
