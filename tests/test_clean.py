from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import pytest

from f1game.ingest.checks import run_checks
from f1game.ingest.clean import Tables, clean_race, write_tables
from f1game.ingest.client import OpenF1Client
from f1game.ingest.config import CleanConfig, load_config
from f1game.ingest.races import RawRace, list_races
from f1game.ingest.report import race_report
from f1game.ingest.schema import TABLES, build

LEC, VER, NOR, RUS, HAM = 16, 1, 4, 63, 44


def lap(tables: Tables, driver: int, number: int) -> dict[str, Any]:
    rows = tables["laps"].filter(driver_number=driver, lap=number)
    return rows.row(0, named=True)


def test_sprints_and_cancelled_races_are_left_out(tmp_path: Path) -> None:
    class Stub:
        def get(self, endpoint: str, **params: int) -> list[dict[str, Any]]:
            return [
                {"session_key": 1, "session_name": "Race", "is_cancelled": False},
                {"session_key": 2, "session_name": "Race", "is_cancelled": True},
                {"session_key": 3, "session_name": "Sprint", "is_cancelled": False},
            ]

    client: Any = Stub()
    assert [r["session_key"] for r in list_races(client, 2024)] == [1]


def test_sprint_weekend_uses_the_main_qualifying_grid(raw: RawRace, tables: Tables) -> None:
    assert len(raw.data["starting_grid"]) == 5
    grid = dict(tables["results"].select("driver_number", "grid").iter_rows())
    assert grid == {NOR: 1, VER: 2, LEC: 4, HAM: 17, RUS: 20}


def test_tables_have_exactly_the_documented_columns(tables: Tables) -> None:
    assert tables.keys() == TABLES.keys()
    for name, (_, columns) in TABLES.items():
        assert tables[name].schema == {c.name: c.dtype for c in columns}
        assert all(c.description for c in columns)
    with pytest.raises(ValueError, match="surprise"):
        build("stints", [{"surprise": 1}])


def test_excluded_laps_are_kept_with_reasons(raw: RawRace, tables: Tables) -> None:
    assert len(tables["laps"]) == len(raw.data["laps"])
    assert lap(tables, LEC, 1)["exclusions"] == ["lap_1", "yellow"]
    assert "safety_car" in lap(tables, LEC, 4)["exclusions"]
    assert lap(tables, LEC, 26)["exclusions"] == ["in_lap"]
    assert lap(tables, LEC, 27)["exclusions"] == ["out_lap"]
    assert lap(tables, LEC, 6)["usable"]
    laps = tables["laps"]
    assert laps["usable"].to_list() == [e == [] for e in laps["exclusions"].to_list()]


def test_missing_values_stay_missing(tables: Tables) -> None:
    first = lap(tables, RUS, 1)
    assert first["lap_time_s"] is None
    assert "no_lap_time" in first["exclusions"]
    crash = lap(tables, HAM, 2)
    assert crash["compound"] is None
    assert {"unknown_tyre", "no_lap_time"} <= set(crash["exclusions"])


def test_tyre_age_counts_laps_already_done(tables: Tables) -> None:
    assert lap(tables, LEC, 1)["tyre_age"] == 0
    assert lap(tables, LEC, 26)["tyre_age"] == 25
    assert lap(tables, LEC, 27)["tyre_age"] == 0


def test_clean_air_needs_both_gaps(tables: Tables) -> None:
    laps = tables["laps"].filter(pl.col("clean_air"))
    assert len(laps) > 0
    assert laps["line_gap_s"].min() > 2  # type: ignore[operator]
    assert laps["gap_ahead_s"].drop_nulls().min() > 2  # type: ignore[operator]
    close = tables["laps"].filter(pl.col("gap_ahead_s") <= 2)
    assert len(close) > 0
    assert not close["clean_air"].any()


def edited(raw: RawRace, endpoint: str, rows: list[dict[str, Any]]) -> RawRace:
    return RawRace(raw.session, raw.meeting, {**raw.data, endpoint: rows})


def cleaned(raw: RawRace) -> Tables:
    return clean_race(raw, load_config()[1])


def test_one_wet_stint_makes_every_lap_unusable(raw: RawRace) -> None:
    stints = [dict(s) for s in raw.data["stints"]]
    stints[-1]["compound"] = "INTERMEDIATE"
    tables = cleaned(edited(raw, "stints", stints))
    assert tables["races"]["wet_race"].item()
    assert not tables["laps"]["usable"].any()


def test_text_and_null_intervals_are_not_gaps(raw: RawRace) -> None:
    rows = [
        {**r, "interval": "+1 LAP" if i % 2 else None} for i, r in enumerate(raw.data["intervals"])
    ]
    laps = cleaned(edited(raw, "intervals", rows))["laps"]
    assert laps["gap_ahead_s"].null_count() == len(laps)


@pytest.mark.parametrize(("seconds", "flagged"), [(8.0, True), (1.0, False)])
def test_only_extreme_laps_are_outliers(raw: RawRace, seconds: float, flagged: bool) -> None:
    laps = [dict(r) for r in raw.data["laps"]]
    target = next(r for r in laps if r["driver_number"] == LEC and r["lap_number"] == 35)
    target["lap_duration"] += seconds
    result = lap(cleaned(edited(raw, "laps", laps)), LEC, 35)
    assert ("outlier" in result["exclusions"]) == flagged


def test_short_stints_are_not_checked_for_outliers(raw: RawRace) -> None:
    strict = CleanConfig(2.0, 0.0, 0.0001, 1000, 1.2)
    assert not clean_race(raw, strict)["laps"]["exclusions"].explode().eq("outlier").any()


def test_checks_find_the_known_problems_and_no_others(raw: RawRace, tables: Tables) -> None:
    failed = {c.name: sorted(c.problems) for c in run_checks(raw, tables) if not c.ok}
    assert failed == {
        "Every lap has a time": ["HAM: no lap time for lap 2", "RUS: no lap time for lap 1"],
        "Every lap belongs to a stint": ["HAM: lap 2 has no stint, so no known tyre"],
        # Norris had a 5 second penalty, so Verstappen was classified ahead.
        "Positions on the road match the classification": [
            "NOR: P3 at the end of the last lap, classified P4",
            "VER: P4 at the end of the last lap, classified P3",
        ],
    }


@pytest.mark.parametrize(
    ("endpoint", "check"),
    [
        ("laps", "Lap rows match the official lap count"),
        ("pit", "Tyre changes match pit stops"),
        ("starting_grid", "Every endpoint returned data"),
    ],
)
def test_checks_notice_damaged_data(raw: RawRace, endpoint: str, check: str) -> None:
    rows = [] if endpoint == "starting_grid" else raw.data[endpoint][:-1]
    broken = edited(raw, endpoint, rows)
    failed = {c.name for c in run_checks(broken, cleaned(broken)) if not c.ok}
    assert check in failed


def test_unexplained_time_difference_is_reported(raw: RawRace) -> None:
    results = [dict(r) for r in raw.data["session_result"]]
    next(r for r in results if r["driver_number"] == LEC)["duration"] += 20
    broken = edited(raw, "session_result", results)
    check = next(c for c in run_checks(broken, cleaned(broken)) if c.name.startswith("Summed"))
    assert any("LEC" in p for p in check.problems)


def test_report_and_parquet_round_trip(raw: RawRace, tables: Tables, tmp_path: Path) -> None:
    assert "10 of 13" in race_report(tables, run_checks(raw, tables))
    write_tables(tables, 9617, tmp_path)
    query = f"select count(*) from '{tmp_path}/laps/*.parquet' where usable"
    assert duckdb.connect().execute(query).fetchall() == [(tables["laps"]["usable"].sum(),)]


def test_fixtures_are_enough_to_run_without_the_network(offline_client: OpenF1Client) -> None:
    assert offline_client.requests_made == 0


def test_session_finished_stands_in_for_a_missing_chequered_flag(raw: RawRace) -> None:
    messages = [m for m in raw.data["race_control"] if m["message"] != "CHEQUERED FLAG"]
    tables = cleaned(edited(raw, "race_control", messages))
    assert tables["races"]["finished_at"].item() is not None
    assert lap(tables, LEC, 6)["usable"]


def test_in_laps_are_found_from_out_laps_when_there_is_no_pit_data(raw: RawRace) -> None:
    tables = cleaned(edited(raw, "pit", []))
    assert lap(tables, LEC, 26)["exclusions"] == ["in_lap"]
    assert lap(tables, LEC, 27)["exclusions"] == ["out_lap"]
    assert len(tables["pit_stops"]) == 0


def test_very_slow_laps_are_outliers_even_in_short_stints(raw: RawRace) -> None:
    laps = [dict(r) for r in raw.data["laps"]]
    target = next(r for r in laps if r["driver_number"] == LEC and r["lap_number"] == 35)
    target["lap_duration"] *= 1.3
    strict = CleanConfig(2.0, 5.0, 0.4, 1000, 1.2)  # no stint is long enough for the trend test
    result = lap(clean_race(edited(raw, "laps", laps), strict), LEC, 35)
    assert result["exclusions"] == ["outlier"]


def test_pending_time_penalty_is_attached_to_the_next_stop_only(raw: RawRace) -> None:
    stop = next(p for p in raw.data["pit"] if p["driver_number"] == LEC)
    later = {**stop, "lap_number": 40, "date": "2024-10-20T20:12:00+00:00"}
    message = {
        **raw.data["race_control"][-1],
        "date": "2024-10-20T19:40:00+00:00",
        "message": "FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 16 (LEC) - SPEEDING",
    }
    served = {
        **message,
        "date": "2024-10-20T20:11:00+00:00",
        "message": "FIA STEWARDS: PENALTY SERVED - 5 SECOND TIME PENALTY FOR CAR 16 (LEC)",
    }
    changed = edited(raw, "race_control", [*raw.data["race_control"], message, served])
    tables = cleaned(edited(changed, "pit", [*raw.data["pit"], later]))
    stops = tables["pit_stops"].filter(driver_number=LEC).sort("lap")
    assert stops["pending_penalty_s"].to_list() == [5.0, 0.0]
