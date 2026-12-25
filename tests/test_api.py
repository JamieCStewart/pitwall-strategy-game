"""SPEC 8.3: the server decides everything, no request counts twice, and races can be resumed."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from httpx import Response

from f1game.api import pitwall
from f1game.api.app import create_app
from f1game.api.game import Game, Setup
from f1game.api.track_map import build_map, load_map
from f1game.engine import visible
from f1game.engine.params import HARD, MEDIUM, SAFETY_CAR, Floats
from f1game.engine.state import NO_CHANGE
from f1game.models.config import load_model_config
from f1game.models.race_params import race_params

NEW = {"track": "Catalunya", "team": "McLaren", "tyres": [1, 2], "seed": 5}
PARAMS = race_params("Catalunya", 2025)
HIDDEN = ("seed", "race_wear", "race_day", "caution_at", "retire_at", "status_until", "noise")


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(tmp_path / "races.sqlite"))


def start(client: TestClient, **changes: object) -> dict[str, Any]:
    answer = client.post("/api/races", json={**NEW, **changes})
    assert answer.status_code == 201, answer.text
    return dict(answer.json())


def advance(client: TestClient, race: str, step: int, steps: int = 40, **more: object) -> Response:
    body: dict[str, object] = {"expected_step": step, "steps": steps, **more}
    answer: Response = client.post(f"/api/races/{race}/advance", json=body)
    return answer


def game(laps: int = 66, tyres: tuple[int, int] = (MEDIUM, HARD), safety_car: float = 0.0) -> Game:
    params = replace(PARAMS, laps=laps, retire_lap_1=0.0, retire_per_lap=0.0)
    odds = replace(
        params.cautions, lap_1_chance=np.zeros(2), chance_per_lap=np.array([safety_car, 0.0])
    )
    params = replace(params, cautions=odds)
    return Game(Setup("Catalunya", "McLaren", tyres, 5), params)


# --- Requests --------------------------------------------------------------------------------


def test_setup_lists_what_the_first_screen_needs(client: TestClient) -> None:
    info = client.get("/api/setup").json()
    assert [t["name"] for t in info["tracks"]] == [
        "Barcelona",
        "Hungaroring",
        "Monza",
        "Spielberg",
        "Singapore",
        "Suzuka",
        "Austin",
    ]
    assert len(info["teams"]) == 10 and len(info["cars"]) == 20
    assert all(len(t["drivers"]) == 2 for t in info["teams"])


def test_a_repeated_request_does_not_run_twice(client: TestClient) -> None:
    race = start(client)["id"]
    first = advance(client, race, 0, 8, orders=[{"car": 0, "pit": 2}]).json()
    again = advance(client, race, 0, 8, orders=[{"car": 0, "pit": 2}]).json()
    assert len(first["frames"]) == 8 and first["frames"] == again["frames"]
    assert client.get(f"/api/races/{race}").json()["view"]["step"] == 8
    assert advance(client, race, 3).status_code == 409


def test_bad_requests_are_refused(client: TestClient) -> None:
    for change in ({"track": "Monaco"}, {"team": "Nobody"}, {"tyres": [1, 7]}, {"tyres": [1]}):
        assert client.post("/api/races", json={**NEW, **change}).status_code == 422
    race = start(client)
    mine = {c["car"] for c in race["view"]["mine"]}
    rival = next(c for c in range(20) if c not in mine)
    refused = advance(client, race["id"], 0, orders=[{"car": rival, "pit": 1}])
    assert refused.status_code == 422
    assert client.get(f"/api/races/{race['id']}").json()["view"]["step"] == 0
    assert client.get("/api/races/none").status_code == 404
    assert client.get(f"/api/races/{race['id']}/results").status_code == 409


def test_nothing_hidden_is_sent(client: TestClient) -> None:
    race = start(client)
    text = str(race) + advance(client, race["id"], 0).text + client.get("/api/setup").text
    assert not [word for word in HIDDEN if word in text]


def test_a_restarted_server_carries_on_with_the_same_race(tmp_path: Path) -> None:
    database = tmp_path / "races.sqlite"
    one = TestClient(create_app(database))
    race, step = start(one)["id"], 0
    for i in range(30):
        orders = [{"car": 0, "pit": 2, "mode": 0}] if i == 12 else []
        done = advance(one, race, step, orders=orders, pause_on_caution=False).json()
        step = done["view"]["step"]
    saved = TestClient(create_app(database)).get(f"/api/races/{race}").json()
    # At most the last few steps, saved in batches, have to be run again.
    assert step - 50 < saved["view"]["step"] <= step
    if saved["view"]["step"] == step:
        assert saved["view"] == done["view"]
    assert saved["view"]["mine"][0]["mode"] == 0


# --- Cautions and pit calls ------------------------------------------------------------------


def test_the_race_stops_on_the_step_a_safety_car_appears() -> None:
    live, blind = game(safety_car=1.0), game(safety_car=1.0)
    while (done := live.advance(7, [], True)).stopped is None:
        assert live.state.status[0] == 0
    assert done.stopped == "safety_car" and live.state.status[0] == SAFETY_CAR
    assert live.view()["status"] == "safety_car"
    assert live.events[-1].kind == "safety_car" and live.events[-1].step == live.state.step
    blind.advance(live.state.step - 1, [], False)
    assert blind.state.status[0] == 0


def test_the_pit_call_shown_is_what_happens() -> None:
    live = game()
    car, entry = live.mine[0], PARAMS.pit.entry_fraction
    for before_entry in (True, False):
        while not 0.4 < live.state.progress[0, car] % 1 < 0.6:
            live.advance(1, [], True)
        while not (live.state.progress[0, car] % 1 > entry - 0.03):
            live.advance(1, [], True)
        while not before_entry and live.state.progress[0, car] % 1 < entry:
            live.advance(1, [], True)
        call = pitwall.pit_call(visible(live.state, live.params), car, live.params)
        lap, stops = int(live.state.lap[0, car]), int(live.state.stops[0, car])
        assert (call.state, call.lap) == (("open", lap) if before_entry else ("missed", lap + 1))
        live.advance(1, [(car, HARD, NO_CHANGE)], True)
        while live.state.stops[0, car] == stops:
            live.advance(1, [], True)
        assert live.stints[car][-1].from_lap == call.lap + 1


def test_rejoin_is_close_to_what_happens() -> None:
    """With no luck to speak of, the prediction should be within a place or two."""
    off = []
    for lap in (10, 25, 40):
        live = game()
        car = live.mine[0]
        while live.state.progress[0, car] < lap + 0.9:
            live.advance(1, [], True)
        view = visible(live.state, live.params)
        expected = pitwall.rejoin(view, car, live.params).position
        live.advance(1, [(car, HARD, NO_CHANGE)], True)
        while live.state.stops[0, car] == 0 or live.state.pit_phase[0, car]:
            live.advance(1, [], True)
        got = next(c for c in live.view()["cars"] if c["car"] == car)["position"]
        off.append(abs(got - expected))
    assert np.mean(off) <= 2


def test_the_rejoin_says_how_far_back_and_whether_it_is_in_traffic() -> None:
    live = game()
    while live.state.progress[0].max() < 12:
        live.advance(1, [], False)
    view = live.view()
    for mine in view["mine"]:
        back = mine["rejoin"]
        assert back["loss_laps"] * view["lap_s"] == pytest.approx(back["loss_s"])
        assert back["traffic"] == (back["ahead"] is not None and back["gap_ahead_s"] < 2)


# --- Pace ------------------------------------------------------------------------------------


def test_pace_is_measured_against_the_middle_of_the_field_on_the_same_laps() -> None:
    # Every lap is slower than the one before, for everyone, which must not show as anyone's pace.
    times = [[80.0 + lap + 0.1 * c for lap in range(6)] for c in range(5)]
    normal = [[True] * 6 for _ in range(5)]
    assert pitwall.recent_pace(times, normal) == pytest.approx([-0.2, -0.1, 0, 0.1, 0.2])


def test_pace_waits_for_half_the_field_and_for_two_laps_on_new_tyres() -> None:
    times = [[80.0 + 0.1 * c] * 6 for c in range(10)]
    normal = [[True] * 6 for _ in range(10)]
    times[0].append(70.0)  # only the leader has finished this lap
    normal[0].append(True)
    normal[9] = [False] * 5 + [True]
    pace = pitwall.recent_pace(times, normal)
    assert pace[0] is not None and pace[0] > -1
    assert pace[9] is None
    assert pitwall.recent_pace([[], []], [[], []]) == [None, None]


def test_laps_with_a_stop_or_a_caution_do_not_count_as_pace() -> None:
    live = game()
    car = live.mine[0]
    while live.state.progress[0, car] < 8.5:
        live.advance(1, [], False)
    assert next(c for c in live.view()["cars"] if c["car"] == car)["pace_s"] is not None
    live.advance(1, [(car, HARD, NO_CHANGE)], False)
    while live.state.progress[0, car] < 10.5:
        live.advance(1, [], False)
    assert next(c for c in live.view()["cars"] if c["car"] == car)["pace_s"] is None
    while live.state.progress[0, car] < 13:
        live.advance(1, [], False)
    pace = next(c for c in live.view()["cars"] if c["car"] == car)["pace_s"]
    assert pace is not None and abs(pace) < 5

    slow = game(safety_car=1.0)
    while slow.state.progress[0].max() < 6:
        slow.advance(1, [], False)
    assert len(slow.caution_times) == len(slow.cautions) > 0
    assert all(a < b for a, b in slow.caution_times)
    slow.caution_times = [[0.0, np.inf]]
    assert all(c["pace_s"] is None for c in slow.view()["cars"])


# --- The two-compound rule -------------------------------------------------------------------


def test_the_player_is_warned_in_time_and_only_once_each() -> None:
    live = game(laps=20, tyres=(HARD, HARD))
    stops = []
    while not live.over:
        if live.advance(10, [], True).stopped == "compound":
            stops.append(live.events[-1])
    assert len(stops) == 4  # each car, with a few laps left and at the last chance
    for car in live.mine:
        early, last = (e for e in stops if e.car == car)
        assert "chances left" in early.text and "last chance" in last.text
    assert sum(r["disqualified"] for r in live.results()["rows"]) == 2


@pytest.mark.parametrize("lapped", [False, True])
def test_the_last_chance_really_is_the_last(lapped: bool) -> None:
    """Stopping when told it is the last chance saves the car, even one a lap down."""
    params = game(laps=14).params
    if lapped:
        slow = params.cars.pace_pct.copy()
        slow[params.cars.team == 0] = 12.0
        params = replace(params, cars=replace(params.cars, pace_pct=slow))
    live = Game(Setup("Catalunya", "McLaren", (HARD, HARD), 5), params)
    car, told = live.mine[0], False
    orders: list[tuple[int, int, int]] = []
    while not live.over:
        done = live.advance(5, orders, True)
        orders = []
        event = live.events[-1] if done.stopped == "compound" else None
        if event and event.car == car and "last chance" in event.text:
            orders, told = [(car, MEDIUM, NO_CHANGE)], True
    rows = {r["car"]: r for r in live.results()["rows"]}
    assert told and not rows[car]["disqualified"]
    assert rows[live.mine[1]]["disqualified"]
    assert (rows[car]["laps"] < 14) == lapped


def test_a_planned_stop_for_another_tyre_ends_the_warning() -> None:
    live = game(tyres=(HARD, HARD))
    car = live.mine[0]
    rule = []
    for tyre in (HARD, MEDIUM):
        live.advance(1, [(car, tyre, NO_CHANGE)], True)
        rule.append(live.view()["mine"][0]["compound_rule"])
    assert rule == ["note", "planned"]


# --- Track map -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("track", "length_m"),
    [
        ("Catalunya", 4657),
        ("Hungaroring", 4381),
        ("Monza", 5793),
        ("Spielberg", 4318),
        ("Singapore", 4940),
        ("Suzuka", 5807),
        ("Austin", 5513),
    ],
)
def test_cars_on_the_map_slow_for_corners(track: str, length_m: float) -> None:
    drawn = load_map(track)
    moved = np.hypot(*(np.roll(drawn.points, -1, axis=0) - drawn.points).T)
    assert moved.max() > 3 * moved.min()
    assert moved.max() < 40  # no jump anywhere, the finish line included
    assert np.corrcoef(moved, drawn.speed)[0, 1] > 0.98
    assert drawn.length_m == pytest.approx(length_m, rel=0.05)
    assert drawn.lap_s == pytest.approx(race_params(track, 2025).base_lap_s, rel=0.12)


@pytest.mark.parametrize("track", load_model_config().tracks)
def test_only_suzuka_crosses_over_itself(track: str) -> None:
    a = load_map(track).points[::3]
    b = np.roll(a, -1, axis=0)

    def side(p: Floats, q: Floats, r: Floats) -> Floats:
        return np.sign(
            (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1])
            - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
        )

    p, q, r, s = a[:, None], b[:, None], a[None], b[None]
    crossing = (side(p, q, r) * side(p, q, s) < 0) & (side(r, s, p) * side(r, s, q) < 0)
    assert np.triu(crossing).sum() == (track == "Suzuka")


def test_an_outline_that_does_not_turn_full_circle_is_refused() -> None:
    with pytest.raises(ValueError, match="full circle"):
        build_map([[500], [50, 180]], 0)


# --- Gap chart -------------------------------------------------------------------------------


def test_gaps_arrive_lap_by_lap_and_match_the_result() -> None:
    live = game(laps=8)
    seen: list[list[float]] = [[] for _ in range(20)]
    while not live.over:
        for car, lap, gap in live.advance(40, [], False).gaps:
            seen[car].append(gap)
            assert len(seen[car]) == lap
    assert seen == live.gaps()
    results = live.results()
    # Not always the first car home, which may be disqualified for using one compound.
    winner = results["gaps"][results["rows"][0]["car"]][-1]
    for row in results["rows"]:
        places = results["places"][row["car"]]
        assert places[0] == row["grid"] and len(places) == row["laps"] + 1
        assert row["best_lap_s"] == pytest.approx(min(live.lap_times[row["car"]]), abs=0.001)
    for lap in range(1, 9):
        here = [p[lap] for p in results["places"] if len(p) > lap]
        assert sorted(here) == list(range(1, len(here) + 1))
    for row in results["rows"]:
        gaps = results["gaps"][row["car"]]
        assert len(gaps) == row["laps"] and min(gaps) >= 0
        if row["laps"] == 8 and row["position"]:
            assert gaps[-1] - winner == pytest.approx(row["gap_s"], abs=0.02)


def test_a_race_can_be_played_and_explained_at_every_track(client: TestClient) -> None:
    for track in load_model_config().tracks:
        race = start(client, track=track)
        step, over = 0, False
        while not over:
            body = advance(client, race["id"], step, pause_on_caution=False).json()
            step, over = body["view"]["step"], body["view"]["over"]
        results = client.get(f"/api/races/{race['id']}/results").json()
        laps = [m["lap"] for m in results["moments"]]
        assert 1 <= len(laps) <= 8 and laps == sorted(laps)
        assert any(m["kind"] == "lead" for m in results["moments"])
