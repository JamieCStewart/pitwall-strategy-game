"""SPEC 6.4: varied rivals that see only what a player could, and the command-line race."""

from dataclasses import fields

import numpy as np
import pytest

from f1game.ai.simulate import History, pace_grid, run
from f1game.ai.strategies import NEVER, candidate_plans, choose_rivals
from f1game.engine import start_race, visible
from f1game.engine.params import SAFETY_CAR
from f1game.engine.state import RaceState, Visible
from f1game.models.config import load_model_config
from f1game.models.race_params import race_params
from f1game.race import Order, race
from f1game.strategy_checks import simulated_data

TRACKS = load_model_config().tracks
HIDDEN = {
    "caution_at",
    "race_wear",
    "race_day_pct",
    "lap_1_s",
    "lap_noise_pct",
    "slow_roll",
    "slow_pct",
    "retire_at",
    "pass_at",
    "pass_roll",
    "settle_s",
    "seed",
    "status_until",
    "pit_wait",
}


def test_rivals_are_shown_nothing_hidden() -> None:
    shown = {f.name for f in fields(Visible)}
    assert {f.name for f in fields(RaceState)} >= HIDDEN
    assert not shown & HIDDEN


@pytest.mark.parametrize("track", TRACKS)
def test_rivals_do_not_all_do_the_same_thing(track: str) -> None:
    params = race_params(track, 2025)
    plans = candidate_plans(params)
    assert len(plans) >= 4
    assert all(len(set(p.compounds)) >= 2 for p in plans)
    assert max(p.cost_s for p in plans) <= plans[0].cost_s + 15
    rivals = choose_rivals(np.arange(50), params)
    for tyres, stops in zip(rivals.compounds, rivals.stop_laps, strict=True):
        kinds = [
            (tuple(c[: 1 + (s < NEVER).sum()].tolist()), int((s < NEVER).sum()))
            for c, s in zip(tyres, stops, strict=True)
        ]
        assert len(set(kinds)) >= 3
        for team in np.unique(params.cars.team):
            a, b = np.flatnonzero(params.cars.team == team)
            assert kinds[a] != kinds[b]


@pytest.mark.parametrize("track", TRACKS)
def test_rivals_do_not_all_finish_on_the_same_tyre(track: str) -> None:
    rivals = choose_rivals(np.arange(500), race_params(track, 2025))
    last = (rivals.stop_laps < NEVER).sum(axis=2)
    finished_on = np.take_along_axis(rivals.compounds, last[:, :, None], axis=2)[:, :, 0]
    share = np.bincount(finished_on.ravel(), minlength=3) / finished_on.size
    assert share.max() < 0.85
    assert np.mean([len(set(race)) > 1 for race in finished_on.tolist()]) > 0.95


@pytest.mark.parametrize("track", TRACKS)
def test_every_close_number_of_stops_is_tried(track: str) -> None:
    """SPEC 6.4: six similar plans must not crowd out a different number of stops."""
    params = race_params(track, 2025)
    every = candidate_plans(params, most=1000)
    close = {len(p.stop_laps) for p in every}
    assert {len(p.stop_laps) for p in candidate_plans(params)} == close
    rivals = choose_rivals(np.arange(1000), params)
    used = set(np.unique((rivals.stop_laps < NEVER).sum(axis=2)).tolist())
    assert used == close


def test_rivals_bring_stops_forward_under_a_safety_car() -> None:
    params, seeds = race_params("Monza", 2025), np.arange(20)
    rivals = choose_rivals(seeds, params)
    state = start_race(seeds, pace_grid(params, seeds), rivals.starting, params)
    lap = rivals.stop_laps[:, :, 0] - 4
    view = visible(state, params)
    ready = {"lap": lap, "tyre_age": lap.astype(float)}
    normal = Visible(**{**vars(view), **ready})
    caution = Visible(**{**vars(normal), "status": np.full(20, SAFETY_CAR)})
    assert (rivals.decide(normal).pit < 0).all()
    assert (rivals.decide(caution).pit >= 0).mean() > 0.5


def test_simulated_races_become_clean_tables() -> None:
    params, seeds = race_params("Monza", 2025), np.arange(2)
    history = History.empty(2, params)
    end = run(params, seeds, pace_grid(params, seeds), watch=history)
    laps = simulated_data([("Monza", params, history)], 2025, 2).laps
    assert laps.height == np.isfinite(history.line_at).sum()
    after_stop = laps.filter(laps["exclusions"].list.contains("out_lap"))
    assert set(after_stop["tyre_age"]) == {0}
    finished = np.isfinite(end.finished_at)
    assert (history.pitted.sum(axis=2)[finished] == end.stops[finished]).all()


def test_the_command_line_race_follows_a_players_orders() -> None:
    params = race_params("Monza", 2025)
    car = params.cars.name.index("NOR")
    order = Order.parse("20.5:HARD")
    lines = race(params, 4, car, [order])  # a race that NOR finishes
    assert len([line for line in lines if line[:3].strip().isdigit() and "NOR P" in line]) == 53
    assert any("NOR called in at 20.5" in line and "end of lap 21" in line for line in lines)
    assert any(line.startswith(" 1  ") for line in lines[lines.index("Result") :])
