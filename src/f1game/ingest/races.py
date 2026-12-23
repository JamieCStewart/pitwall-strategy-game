"""Finding races and collecting everything OpenF1 holds about one."""

from dataclasses import dataclass

from f1game.ingest.client import OpenF1Client, Row

SEASONS = (2023, 2024, 2025)
RACE_ENDPOINTS = (
    "drivers",
    "laps",
    "stints",
    "pit",
    "position",
    "intervals",
    "race_control",
    "weather",
    "session_result",
)


@dataclass(frozen=True)
class RawRace:
    session: Row
    meeting: Row
    data: dict[str, list[Row]]
    """Rows by endpoint name, including `starting_grid`."""


def list_races(client: OpenF1Client, year: int) -> list[Row]:
    """Grand Prix race sessions, without sprints or cancelled races."""
    return [
        s
        for s in client.get("sessions", year=year)
        if s["session_name"] == "Race" and not s["is_cancelled"]
    ]


def get_race(client: OpenF1Client, year: int, session_key: int) -> RawRace:
    session = next((s for s in list_races(client, year) if s["session_key"] == session_key), None)
    if session is None:
        raise ValueError(f"{session_key} is not a completed race session in {year}")
    meeting_key = session["meeting_key"]
    meeting = next(m for m in client.get("meetings", year=year) if m["meeting_key"] == meeting_key)
    data = {e: client.get(e, session_key=session_key) for e in RACE_ENDPOINTS}
    # The grid is stored under the qualifying session. Asking by meeting would also return the
    # sprint grid on sprint weekends.
    qualifying = [
        s
        for s in client.get("sessions", year=year)
        if s["meeting_key"] == meeting_key and s["session_name"] == "Qualifying"
    ]
    data["starting_grid"] = (
        client.get("starting_grid", session_key=qualifying[0]["session_key"]) if qualifying else []
    )
    return RawRace(session, meeting, data)
