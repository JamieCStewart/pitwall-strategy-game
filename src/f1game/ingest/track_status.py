"""Track status over time, worked out from race control messages.

OpenF1 has no track status per lap. Safety cars and VSCs run from "DEPLOYED" until the track is
declared clear, not until "IN THIS LAP" or "ENDING", because cars are still held up until then.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from f1game.ingest.client import Row

PENALTY = re.compile(r"(\d+) SECOND TIME PENALTY FOR CAR (\d+)")
SAFETY_CAR, VSC, RED, YELLOW = "safety_car", "vsc", "red_flag", "yellow"


@dataclass(frozen=True)
class StatusPeriod:
    status: str
    start: datetime
    end: datetime
    sector: int | None = None
    """Marshalling sector of a local yellow flag; None when it covers the whole track."""


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def session_time(messages: Iterable[Row], text: str) -> datetime | None:
    """Time of the first message with exactly this text, such as SESSION STARTED."""
    times = [parse_time(m["date"]) for m in messages if m["message"] == text]
    return min(times, default=None)


def status_periods(messages: Iterable[Row], session_end: datetime) -> list[StatusPeriod]:
    """All non-green periods, in order of starting. Periods never closed run to `session_end`."""
    open_since: dict[tuple[str, int | None], datetime] = {}
    periods: list[StatusPeriod] = []

    def close(at: datetime, *, status: str | None = None, sector: int | None = None) -> None:
        for key in list(open_since):
            if (status is None or key[0] == status) and (sector is None or key[1] == sector):
                periods.append(StatusPeriod(key[0], open_since.pop(key), at, key[1]))

    for m in sorted(messages, key=lambda m: m["date"]):
        at, text, flag = parse_time(m["date"]), m["message"], m["flag"]
        if m["category"] == "SafetyCar" and "DEPLOYED" in text:
            if "VIRTUAL" in text:
                open_since.setdefault((VSC, None), at)
            else:
                close(at, status=VSC)  # a VSC upgraded to a safety car
                open_since.setdefault((SAFETY_CAR, None), at)
        elif flag == "RED":
            close(at)
            open_since[(RED, None)] = at
        elif flag in ("YELLOW", "DOUBLE YELLOW"):
            open_since.setdefault((YELLOW, m["sector"]), at)
        elif flag == "CLEAR" and m["scope"] == "Sector":
            close(at, status=YELLOW, sector=m["sector"])
        elif flag in ("CLEAR", "GREEN") and m["scope"] == "Track":
            close(at)
    close(session_end)
    return sorted((p for p in periods if p.end > p.start), key=lambda p: (p.start, p.status))


def statuses_during(periods: Iterable[StatusPeriod], start: datetime, end: datetime) -> list[str]:
    """Distinct statuses that overlap a time window. Empty means green throughout."""
    return sorted({p.status for p in periods if p.start < end and p.end > start})


def time_penalties(messages: Iterable[Row]) -> list[tuple[datetime, int, int]]:
    """When each time penalty was given, the car, and its seconds. Skips "served" notices."""
    return [
        (parse_time(m["date"]), int(found[2]), int(found[1]))
        for m in messages
        if "SERVED" not in m["message"] and (found := PENALTY.search(m["message"]))
    ]
