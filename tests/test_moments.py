"""Key moments, from races made up lap by lap so that the right answer is known."""

from dataclasses import replace

import numpy as np

from f1game.api.moments import Caution, Stop, Story, key_moments

LAPS = 30


def story(paces: list[list[float]], **changes: object) -> Story:
    """A race from each car's lap times. The player has car 0."""
    n = len(paces)
    crossed = [np.cumsum(p).tolist() for p in paces]
    made = Story(
        names=tuple("ABCD"[:n]),
        mine=[0],
        grid=list(range(1, n + 1)),
        crossed=crossed,
        stops=[],
        cautions=[],
        retired=[],
        disqualified=[],
        winner=int(np.argmin([c[-1] for c in crossed])),
    )
    return replace(made, **changes)  # type: ignore[arg-type]


def pace(offset: float, slow: dict[int, float] | None = None) -> list[float]:
    """90 s laps, starting `offset` behind, with extra time on some laps."""
    laps = [90.0] * LAPS
    laps[0] += offset
    for lap, extra in (slow or {}).items():
        laps[lap - 1] += extra
    return laps


def texts(s: Story) -> list[str]:
    return [m.text for m in key_moments(s)]


def test_leading_every_lap() -> None:
    assert texts(story([pace(0), pace(5)])) == ["A leads every lap"]


def test_an_undercut_is_told_from_both_sides() -> None:
    behind = pace(1, {10: 20, 11: -2})
    ahead = pace(0, {12: 20})
    stops = [Stop(0, 10, 2, None), Stop(1, 12, 2, None)]
    assert "A stops for hards and undercuts B" in texts(story([behind, ahead], stops=stops))
    stops = [Stop(1, 10, 2, None), Stop(0, 12, 2, None)]
    assert "A stops for hards and is undercut by B" in texts(story([ahead, behind], stops=stops))


def test_stops_that_change_nothing_are_not_moments() -> None:
    cars = [pace(0, {10: 20}), pace(3, {14: 20})]
    stops = [Stop(0, 10, 2, None), Stop(1, 14, 2, None)]
    assert all("undercut" not in t and "passes" not in t for t in texts(story(cars, stops=stops)))


def test_places_lost_on_track_are_gathered() -> None:
    cars = [pace(0, {25: 1.5, 27: 1.5}), pace(1), pace(2)]
    assert "A is passed by B and C by lap 27, on tyres 27 laps old" in texts(story(cars))


def test_the_lead_changing_hands_at_a_stop() -> None:
    cars = [pace(2, {10: 20}), pace(0, {20: 25})]
    stops = [Stop(0, 10, 2, None), Stop(1, 20, 2, None)]
    assert "A takes the lead for good, as B stops" in texts(story(cars, stops=stops))


def test_a_safety_car_says_who_stopped() -> None:
    cars = [pace(0), pace(2, {15: 10}), pace(4, {15: 10})]
    s = story(
        cars,
        stops=[Stop(1, 15, 2, 0), Stop(2, 15, 2, 0)],
        cautions=[Caution("safety_car", 14, 17), Caution("vsc", 25, 26)],
    )
    assert "Safety car: 2 cars stopped cheaply. A stayed out: still P1." in texts(s)
    assert not any("Virtual" in t for t in texts(s))  # nobody used it


def test_a_retirement_and_a_disqualification_always_show() -> None:
    cars = [pace(0)[:12], pace(1), pace(2)]
    assert "A retires" in texts(story(cars, retired=[0], winner=1))
    cars = [pace(0), pace(1)]
    told = texts(story(cars, disqualified=[0], winner=1))
    assert "A is disqualified for using only one compound" in told
    assert "B inherits the win from A" in told


def test_the_winning_pass_is_told_once() -> None:
    told = texts(story([pace(1), pace(0, {20: 3})]))
    assert told == ["A takes the lead for good, getting past B on track"]
