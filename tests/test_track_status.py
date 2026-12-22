from datetime import UTC, datetime, timedelta
from typing import Any

from f1game.ingest.track_status import StatusPeriod, status_periods, statuses_during

START = datetime(2024, 1, 1, 14, tzinfo=UTC)


def at(minute: float) -> datetime:
    return START + timedelta(minutes=minute)


def message(minute: float, text: str, **fields: str | int) -> dict[str, Any]:
    base = {"category": "Flag", "flag": None, "scope": None, "sector": None}
    return {**base, "date": at(minute).isoformat(), "message": text, **fields}


def car(minute: float, text: str) -> dict[str, Any]:
    return message(minute, text, category="SafetyCar")


def clear(minute: float) -> dict[str, Any]:
    return message(minute, "TRACK CLEAR", flag="CLEAR", scope="Track")


def sector(minute: float, flag: str, number: int) -> dict[str, Any]:
    return message(minute, "", flag=flag, scope="Sector", sector=number)


def periods(*messages: dict[str, Any]) -> list[tuple[str, datetime, datetime]]:
    return [(p.status, p.start, p.end) for p in status_periods(messages, at(90))]


def test_safety_car_lasts_until_the_track_is_clear() -> None:
    found = periods(car(1, "SAFETY CAR DEPLOYED"), car(5, "SAFETY CAR IN THIS LAP"), clear(6))
    assert found == [("safety_car", at(1), at(6))]


def test_vsc_lasts_until_the_track_is_clear() -> None:
    found = periods(
        car(1, "VIRTUAL SAFETY CAR DEPLOYED"), car(2, "VIRTUAL SAFETY CAR ENDING"), clear(2.2)
    )
    assert found == [("vsc", at(1), at(2.2))]


def test_vsc_upgraded_to_safety_car() -> None:
    found = periods(car(1, "VIRTUAL SAFETY CAR DEPLOYED"), car(2, "SAFETY CAR DEPLOYED"), clear(6))
    assert found == [("vsc", at(1), at(2)), ("safety_car", at(2), at(6))]


def test_red_flag_ends_when_the_track_goes_green() -> None:
    found = periods(
        car(1, "SAFETY CAR DEPLOYED"),
        message(2, "RED FLAG", flag="RED", scope="Track"),
        message(30, "GREEN LIGHT - PIT EXIT OPEN", flag="GREEN", scope="Track"),
    )
    assert found == [("safety_car", at(1), at(2)), ("red_flag", at(2), at(30))]


def test_yellows_are_tracked_by_sector() -> None:
    found = periods(
        sector(1, "YELLOW", 3),
        sector(2, "DOUBLE YELLOW", 7),
        sector(3, "CLEAR", 3),
        sector(4, "CLEAR", 7),
    )
    assert found == [("yellow", at(1), at(3)), ("yellow", at(2), at(4))]


def test_unclosed_period_runs_to_the_end() -> None:
    assert periods(car(80, "SAFETY CAR DEPLOYED")) == [("safety_car", at(80), at(90))]


def test_overlap_with_a_lap() -> None:
    period = [StatusPeriod("vsc", at(2), at(4))]
    assert statuses_during(period, at(3), at(5)) == ["vsc"]
    assert statuses_during(period, at(4), at(5)) == []
