"""SPEC 5.3: pace modes are a minor decision, and pushing is for a few critical laps."""

from dataclasses import replace

import numpy as np
import pytest

from f1game.ai.simulate import pace_grid, run
from f1game.balance import (
    CAR,
    MIXED,
    OWN,
    OneTested,
    Outcome,
    Strategy,
    best_modes,
    compare,
    equal_cars,
    mode_costs,
    random_plan,
)
from f1game.engine.params import CONSERVE, HARD, MEDIUM, NORMAL, PUSH
from f1game.models.config import load_model_config
from f1game.models.race_params import race_params

TRACKS = load_model_config().tracks


@pytest.mark.parametrize("track", TRACKS)
def test_no_mode_is_best_all_race_and_the_best_mix_is_a_small_gain(track: str) -> None:
    params = race_params(track, 2025)
    costs = mode_costs(params)
    assert costs["push"] > 10 and costs["conserve"] > 10
    # Worth having, but far less than a stop or a well-timed safety car.
    assert -5 < costs["mixed"] < 0


@pytest.mark.parametrize("track", TRACKS)
def test_pushing_pays_for_a_few_laps_before_a_stop(track: str) -> None:
    # On hards, since close to the cliff even a short push costs more than it gains.
    chosen = best_modes(race_params(track, 2025), HARD, 20)[1]
    pushed = chosen.count(PUSH)
    assert 2 <= pushed <= 6
    assert chosen[-pushed:] == [PUSH] * pushed


def test_best_modes_beat_every_simple_schedule() -> None:
    """Checked against trying every way of splitting a stint into conserve, normal and push."""
    params = race_params("Monza", 2025)
    laps, tyres, modes = 20, params.tyres, params.modes

    def cost(schedule: list[int]) -> float:
        wear, total = 0.0, 0.0
        for m in schedule:
            total += modes.lap_time_s[m] + tyres.wear_s_per_lap[MEDIUM] * wear
            total += tyres.cliff_s_per_lap[MEDIUM] * max(0.0, wear - tyres.cliff_age[MEDIUM])
            wear += modes.tyre_wear[m]
        return float(total)

    gain, chosen = best_modes(params, MEDIUM, laps)
    normal = cost([NORMAL] * laps)
    assert normal - cost(chosen) == pytest.approx(gain)
    for a in range(laps + 1):
        for b in range(laps + 1 - a):
            split = [CONSERVE] * a + [NORMAL] * b + [PUSH] * (laps - a - b)
            assert cost(split) >= cost(chosen) - 1e-9


def test_random_plans_are_legal() -> None:
    for seed in range(300):
        compounds, laps = random_plan(seed, 53)
        n = int((laps < 100).sum())
        assert 1 <= n <= 3 and len(set(compounds[: n + 1].tolist())) >= 2
        assert laps[0] >= 5 and laps[n - 1] <= 48


def test_only_the_tested_car_changes() -> None:
    params, seeds = replace(equal_cars(race_params("Monza", 2025)), laps=12), np.arange(3)
    own = OneTested(OWN, seeds, params)
    pushed = OneTested(Strategy("push", "own", PUSH), seeds, params)
    assert np.array_equal(own.rivals.compounds, pushed.rivals.compounds)
    end = run(params, seeds, pace_grid(params, seeds), pushed)
    assert (end.mode[:, CAR] == PUSH).all()
    assert (np.delete(end.mode, CAR, axis=1) == NORMAL).all()
    mixed = run(params, seeds, pace_grid(params, seeds), OneTested(MIXED, seeds, params))
    assert np.isfinite(mixed.finished_at[~mixed.retired]).all()


def test_a_strategy_loses_only_when_clear_of_the_noise() -> None:
    luck = np.random.default_rng(0).normal(0, 3, 400)
    base = Outcome(np.zeros(400), np.zeros(400))
    assert not compare(Outcome(luck - luck.mean(), luck), base).loses
    assert compare(Outcome(luck + 1, luck), base).loses
