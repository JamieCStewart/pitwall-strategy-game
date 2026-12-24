"""Download every race in scope. Safe to restart: saved responses are not requested again."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from f1game.ingest.client import DownloadError, OpenF1Client, Row
from f1game.ingest.races import SEASONS, RawRace, get_race, list_races


@dataclass(frozen=True)
class Fetched:
    session: Row
    race: RawRace | None
    error: str | None


def fetch_all(
    client: OpenF1Client,
    seasons: tuple[int, ...] = SEASONS,
    log: Callable[[str], None] = print,
    wanted: Callable[[Row], bool] = lambda session: True,
) -> Iterator[Fetched]:
    """Each race in turn. A race that fails is reported and the rest carry on."""
    sessions = [(year, s) for year in seasons for s in list_races(client, year) if wanted(s)]
    for number, (year, session) in enumerate(sessions, start=1):
        label = f"{number}/{len(sessions)} {year} {session['circuit_short_name']}"
        try:
            race = get_race(client, year, session["session_key"])
        except DownloadError as error:
            log(f"{label}: FAILED {error}")
            yield Fetched(session, None, str(error))
        else:
            log(f"{label}: ok ({client.requests_made} requests so far)")
            yield Fetched(session, race, None)
