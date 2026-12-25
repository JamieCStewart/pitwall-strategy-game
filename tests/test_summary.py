from dataclasses import replace

import httpx

from f1game.ingest.__main__ import chosen_races
from f1game.ingest.checks import Check, run_checks
from f1game.ingest.clean import Tables
from f1game.ingest.client import DownloadError, OpenF1Client, RawStore
from f1game.ingest.config import (
    ReportConfig,
    load_config,
    load_held_back,
    load_report_config,
    load_small_config,
)
from f1game.ingest.download import fetch_all
from f1game.ingest.races import RawRace
from f1game.ingest.summary import RaceSummary, combined_report, summarise, track_verdict
from f1game.models.config import load_model_config
from tests.conftest import FIXTURES, refuse

CONFIG = ReportConfig(["Monza"], [2023, 2024], [2025], 800, 300, 150, 2)


def race(year: int = 2023, circuit: str = "Monza", **changes: object) -> RaceSummary:
    base = RaceSummary(
        year=year,
        circuit=circuit,
        session_key=year,
        wet=False,
        rain=False,
        laps=1000,
        usable={"HARD": 250, "MEDIUM": 250},
        clean_air=200,
        stops=20,
        stops_without_stationary=0,
        checks=[Check("Every lap has a time", [], "1000 laps")],
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def three_years(**changes: object) -> list[RaceSummary]:
    return [replace(race(y), **changes) for y in (2023, 2024, 2025)]  # type: ignore[arg-type]


def test_summary_counts_match_the_tables(raw: RawRace, tables: Tables) -> None:
    found = summarise(raw, tables, run_checks(raw, tables))
    assert (found.year, found.circuit, found.wet) == (2024, "Austin", False)
    assert sum(found.usable.values()) == tables["laps"]["usable"].sum()
    assert found.laps == len(tables["laps"])
    assert found.stops == len(tables["pit_stops"])


def test_a_track_with_plenty_of_laps_is_enough() -> None:
    assert track_verdict("Monza", three_years(), CONFIG) == []


def test_reasons_a_track_falls_short() -> None:
    thin = three_years(usable={"HARD": 100}, clean_air=10)
    reasons = " ".join(track_verdict("Monza", thin, CONFIG))
    assert "usable laps" in reasons and "clean air" in reasons and "compounds" in reasons
    wet = [race(2023), race(2024), race(2025, wet=True)]
    assert "2025" in " ".join(track_verdict("Monza", wet, CONFIG))
    assert "2024" in " ".join(track_verdict("Monza", [race(2023), race(2025)], CONFIG))


def test_report_lists_failures_wet_races_and_replacements() -> None:
    summaries = [
        *three_years(usable={"HARD": 100}),
        *three_years(circuit="Spielberg"),
        race(2023, "Zandvoort", wet=True, checks=[Check("Every lap has a time", ["X"], "")]),
    ]
    text = combined_report(summaries, [("2024 Imola", "HTTP 500")], CONFIG)
    assert "2024 Imola" in text and "HTTP 500" in text
    assert "2023 Zandvoort" in text
    assert "Not enough" in text
    assert "Spielberg" in text.split("Possible replacements")[1]
    assert "| Monza | 2023 |" in text


def test_report_says_when_every_track_is_enough() -> None:
    text = combined_report(three_years(), [], load_report_config())
    assert "Not enough" in text  # the other two chosen tracks have no races here
    assert "**Enough**" in text


def test_fetch_all_needs_no_requests_the_second_time() -> None:
    client = OpenF1Client(RawStore(FIXTURES), load_config()[0], httpx.MockTransport(refuse))
    found = list(fetch_all(client, (2024,), log=lambda _: None))
    assert [f.error for f in found] == [None]
    assert client.requests_made == 0


def test_one_failed_race_is_reported_and_does_not_stop_the_rest() -> None:
    class Stub:
        requests_made = 0

        def get(self, endpoint: str, **params: int) -> list[dict[str, object]]:
            if endpoint == "sessions":
                return [
                    {
                        "session_key": k,
                        "session_name": "Race",
                        "is_cancelled": False,
                        "meeting_key": k,
                        "circuit_short_name": f"c{k}",
                    }
                    for k in (1, 2)
                ]
            if endpoint == "meetings":
                return [{"meeting_key": 1}, {"meeting_key": 2}]
            if endpoint == "laps" and params["session_key"] == 1:
                raise DownloadError("boom")
            return []

    client: OpenF1Client = Stub()  # type: ignore[assignment]
    found = list(fetch_all(client, (2024,), log=lambda _: None))
    assert [f.error for f in found] == ["boom", None]
    assert found[1].race is not None


def test_the_small_download_takes_only_what_it_lists() -> None:
    small = load_small_config()

    def wants(track: str, year: int) -> bool:
        return small.wants({"circuit_short_name": track, "year": year})

    assert wants("Monza", 2023) and wants("Monza", 2025) and wants("Austin", 2024)
    assert not wants("Austin", 2025) and not wants("Baku", 2024)
    client = OpenF1Client(RawStore(FIXTURES), load_config()[0], httpx.MockTransport(refuse))
    assert list(fetch_all(client, (2024,), wanted=lambda session: False)) == []


def test_fresh_test_races_are_only_downloaded_when_asked_for() -> None:
    ordinary, final = chosen_races(None, False), chosen_races(None, True)
    held = load_held_back()
    for track in held.tracks:
        session = {"circuit_short_name": track, "year": 2025}
        assert not ordinary(session) and final(session)
        assert ordinary({**session, "year": 2024})
    assert ordinary({"circuit_short_name": "Baku", "year": 2025})
    # The fit must leave out the same races, in case they have been downloaded.
    assert held.tracks == load_model_config().held_out
