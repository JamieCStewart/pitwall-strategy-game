"""SPEC 6.1 to 6.3: determinism, stable randomness, rules and pit stops."""

from dataclasses import fields, replace

import numpy as np
import pytest

from f1game.ai.simulate import pace_grid, run
from f1game.ai.strategies import choose_rivals
from f1game.engine import (
    Decisions,
    RaceState,
    advance,
    classify,
    next_stop_lap,
    positions,
    start_race,
    visible,
)
from f1game.engine.params import (
    CONSERVE,
    GREEN,
    HARD,
    MEDIUM,
    PUSH,
    SAFETY_CAR,
    VSC,
    CarParams,
    RaceParams,
    Table,
)
from f1game.engine.state import CANCEL, IN_BOX, ON_TRACK, TO_BOX, draw_race_wear
from f1game.engine.step import tyre_loss
from f1game.models.race_params import race_params

MONZA = race_params("Monza", 2024)
NEVER = np.full(2, 0.0)


def quiet(gaps_pct: list[float], teams: list[int] | None = None, laps: int = 10) -> RaceParams:
    """A race with no luck at all, for cars this far off the pace."""
    n = len(gaps_pct)
    still = Table(np.array([0.0, 1.0]), np.zeros(2))
    stop = Table(np.array([0.0, 1.0]), np.full(2, MONZA.pit.typical_stop_s))
    return replace(
        MONZA,
        laps=laps,
        cars=CarParams(
            name=tuple(f"C{i}" for i in range(n)),
            team=np.array(teams or list(range(n))),
            pace_pct=np.array(gaps_pct),
            spread_pct=np.zeros(n),
        ),
        pit=replace(MONZA.pit, slow_chance=0.0, stop_s=stop),
        cautions=replace(MONZA.cautions, lap_1_chance=NEVER, chance_per_lap=NEVER),
        variation=replace(MONZA.variation, race_day_sd_pct=0.0, slow_chance=0.0),
        tyres=replace(MONZA.tyres, race_spread=0.0),
        start=replace(MONZA.start, gained=(still,) * n),
        retire_lap_1=0.0,
        retire_per_lap=0.0,
    )


def begin(params: RaceParams, seed: int = 1) -> RaceState:
    n = len(params.cars.name)
    return start_race(np.array([seed]), np.arange(1, n + 1)[None], np.full((1, n), MEDIUM), params)


def idle(params: RaceParams) -> Decisions:
    return Decisions.none(1, len(params.cars.name))


def pit(params: RaceParams, car: int, compound: int = HARD) -> Decisions:
    decisions = idle(params)
    decisions.pit[0, car] = compound
    return decisions


def drive_to(state: RaceState, params: RaceParams, car: int, laps: float) -> RaceState:
    while state.progress[0, car] < laps:
        state = advance(state, idle(params), params)
    return state


def finish(state: RaceState, params: RaceParams) -> RaceState:
    while not state.over.all():
        state = advance(state, idle(params), params)
    return state


def with_status(state: RaceState, status: int) -> RaceState:
    return replace(state, status=np.array([status]), status_until=np.array([1e9]))


def same(a: RaceState, b: RaceState) -> bool:
    return all(
        np.array_equal(getattr(a, f.name), getattr(b, f.name), equal_nan=f.name != "step")
        for f in fields(a)
        if f.name != "step"
    )


# --- Determinism and randomness --------------------------------------------------------------


def test_same_seed_gives_the_same_race_and_other_seeds_do_not() -> None:
    seeds = np.arange(3)
    params = replace(MONZA, laps=12)
    first, second = (run(params, seeds, pace_grid(params, seeds)) for _ in range(2))
    assert same(first, second)
    assert len({tuple(t) for t in first.finished_at.tolist()}) == 3


def test_a_race_is_the_same_alone_or_in_a_batch() -> None:
    params = replace(MONZA, laps=12)
    seeds = np.arange(4)
    batch = run(params, seeds, pace_grid(params, seeds))
    alone = run(params, seeds[2:3], pace_grid(params, seeds[2:3]))
    assert np.array_equal(batch.finished_at[2], alone.finished_at[0])


def test_advance_changes_nothing_it_is_given() -> None:
    params = quiet([0, 0.5])
    state = drive_to(begin(params), params, 0, 2.0)
    copy = replace(
        state,
        **{
            f.name: getattr(state, f.name).copy()
            for f in fields(state)
            if isinstance(getattr(state, f.name), np.ndarray)
        },
    )
    advance(state, pit(params, 0), params)
    assert same(state, copy)


def test_a_stop_changes_neither_safety_cars_nor_the_luck_of_others() -> None:
    params = replace(
        MONZA,
        laps=20,
        cautions=replace(MONZA.cautions, chance_per_lap=np.array([0.5, 0.4])),
        retire_per_lap=0.02,
    )
    seen = []
    for stops in (False, True):
        state = begin(params, seed=5)
        began, luck = [], {}
        while not state.over.all():
            stopping = stops and state.lap[0, 3] in (4, 9) and state.order[0, 3] < 0
            after = advance(state, pit(params, 3) if stopping else idle(params), params)
            if (state.caution_at != after.caution_at).any():
                began.append((state.step, state.caution_at.tolist()))
            for car in np.flatnonzero(state.lap[0] != after.lap[0]):
                luck[int(car), int(after.lap[0, car])] = (
                    after.lap_noise_pct[0, car],
                    after.slow_roll[0, car],
                    after.retire_at[0, car],
                    after.pass_roll[0, car],
                )
            state = after
        seen.append((began, luck, state.stops[0, 3]))
    without, with_stops = seen
    assert with_stops[2] > without[2] == 0
    shorter = min(len(without[0]), len(with_stops[0]))
    assert shorter >= 10
    assert without[0][:shorter] == with_stops[0][:shorter]
    both = without[1].keys() & with_stops[1].keys()
    assert len(both) > 200
    assert all(without[1][k] == with_stops[1][k] for k in both)


def test_the_step_size_hardly_matters() -> None:
    params = quiet([0, 0.4, 0.8])
    coarse = finish(begin(params), params).finished_at
    fine_params = replace(params, step_s=0.125)
    fine = finish(begin(fine_params), fine_params).finished_at
    assert np.abs(coarse - fine).max() < 0.3


# --- Pit stops -------------------------------------------------------------------------------


@pytest.mark.parametrize("status", [GREEN, SAFETY_CAR, VSC])
def test_a_call_counts_this_lap_only_before_the_pit_entry(status: int) -> None:
    params = quiet([0, 0.5])
    entry = params.pit.entry_fraction
    for at, expected in ((3.5, 4), (3 + entry - 0.03, 4), (3 + entry + 0.005, 5)):
        state = with_status(drive_to(begin(params), params, 0, at), status)
        assert next_stop_lap(visible(state, params), params)[0, 0] == expected
        state = advance(state, pit(params, 0), params)
        while state.pit_phase[0, 0] == ON_TRACK:
            state = advance(state, idle(params), params)
        assert np.ceil(state.progress[0, 0] - 1e-9) == expected


def test_a_stop_costs_the_fitted_loss() -> None:
    params = quiet([0, 3.0], laps=8)
    # The same tyres wearing at nothing, so only the stop differs.
    flat = replace(params.tyres, wear_s_per_lap=np.zeros(3), offset_s=np.zeros(3))
    params = replace(params, tyres=flat)
    stayed = finish(begin(params), params).finished_at[0, 0]
    state = drive_to(begin(params), params, 0, 3.2)
    stopped = finish(advance(state, pit(params, 0), params), params)
    assert stopped.stops[0, 0] == 1
    assert stopped.finished_at[0, 0] - stayed == pytest.approx(params.pit.loss_s, abs=0.15)


def test_new_tyres_start_unworn_and_a_call_can_be_cancelled() -> None:
    params = quiet([0, 0.5])
    state = drive_to(begin(params), params, 0, 3.2)
    called = advance(state, pit(params, 0), params)
    cancelled = finish(advance(called, pit(params, 0, CANCEL), params), params)
    assert cancelled.stops[0, 0] == 0
    fitted = drive_to(called, params, 0, 4.5)
    assert fitted.compound[0, 0] == HARD
    assert 0.4 < fitted.tyre_age[0, 0] < 0.6
    assert fitted.used[0, 0] == (1 << MEDIUM) | (1 << HARD)


@pytest.mark.parametrize("same_team", [True, False])
def test_a_team_serves_one_car_at_a_time(same_team: bool) -> None:
    params = quiet([0, 0.1], teams=[0, 0] if same_team else [0, 1])
    state = drive_to(begin(params), params, 1, 3.2)
    both = idle(params)
    both.pit[0] = HARD
    state = advance(state, both, params)
    waited = together = 0
    while state.stops.min() == 0:
        state = advance(state, idle(params), params)
        in_box = state.pit_phase[0] == IN_BOX
        together += in_box.all()
        waited += in_box[0] and state.pit_phase[0, 1] == TO_BOX
    assert (together == 0) == same_team
    if same_team:
        assert waited > 0


# --- Rules -----------------------------------------------------------------------------------


def test_one_compound_means_disqualification() -> None:
    params = quiet([0, 0.5, 1.0])
    state = drive_to(begin(params), params, 1, 3.2)
    # One car changes compound, one stops for the same again, and one never stops.
    orders = pit(params, 1, HARD)
    orders.pit[0, 2] = MEDIUM
    result = classify(finish(advance(state, orders, params), params))
    assert result.disqualified[0].tolist() == [True, False, True]
    assert result.position[0, 1] == 1


def test_lapped_cars_finish_on_the_lap_the_winner_does() -> None:
    params = quiet([0, 15.0], laps=20)
    end = finish(begin(params), params)
    result = classify(end)
    # 15% slower: 17.4 laps done when the winner finishes, so it completes its 18th and stops.
    assert result.laps[0].tolist() == [20, 18]
    assert end.finished_at[0, 1] >= end.finished_at[0, 0]
    assert end.finished_at[0, 1] - end.finished_at[0, 0] < params.base_lap_s * 1.2


def test_a_safety_car_bunches_the_field_and_nobody_passes() -> None:
    params = quiet([0, 0.6, 1.2, 1.8], laps=30)
    state = drive_to(begin(params), params, 0, 12.0)
    before, spread = positions(state), np.ptp(state.progress)
    for _ in range(700):
        state = advance(with_status(state, SAFETY_CAR), idle(params), params)
        assert (positions(state) == before).all()
    assert np.ptp(state.progress) < 0.25 * spread


def test_a_vsc_holds_the_gaps() -> None:
    params = quiet([0, 0.6, 1.2], laps=30)
    state = drive_to(begin(params), params, 0, 12.0)
    before = state.progress - state.progress.max()
    for _ in range(200):
        state = advance(with_status(state, VSC), idle(params), params)
    assert np.allclose(state.progress - state.progress.max(), before, atol=1e-3)


def test_pace_modes_trade_time_for_wear() -> None:
    params = quiet([0, 20.0])
    state = drive_to(begin(params), params, 0, 2.0)
    laps, wear = {}, {}
    for mode in (PUSH, 1, CONSERVE):
        orders = idle(params)
        orders.mode[0, 0] = mode
        later = drive_to(advance(state, orders, params), params, 0, 3.01)
        laps[mode] = later.last_lap_s[0, 0]
        wear[mode] = later.tyre_wear[0, 0] - state.tyre_wear[0, 0]
    for mode in (PUSH, CONSERVE):
        # Over the lap itself, the change in wear counts for half a lap on average.
        extra_wear = (params.modes.tyre_wear[mode] - 1) / 2 * params.tyres.wear_s_per_lap[MEDIUM]
        expected = params.modes.lap_time_s[mode] + extra_wear
        assert laps[mode] - laps[1] == pytest.approx(expected, abs=0.02)
    assert wear[PUSH] / wear[1] == pytest.approx(params.modes.tyre_wear[PUSH], abs=0.02)
    assert wear[CONSERVE] / wear[1] == pytest.approx(params.modes.tyre_wear[CONSERVE], abs=0.02)


def test_wear_differs_between_races_but_not_between_cars() -> None:
    params = replace(MONZA, tyres=replace(MONZA.tyres, race_spread=0.3))
    seeds = np.arange(4000)
    factor = draw_race_wear(seeds, params)
    assert factor.min() > 0
    assert factor.mean() == pytest.approx(1, abs=0.02)
    assert factor.std() == pytest.approx(0.3, abs=0.02)
    assert np.array_equal(factor[7:8], draw_race_wear(seeds[7:8], params))

    # Worn tyres lose time in proportion; new ones, and the assumed cliff, are left alone.
    age, tyre = np.array([[0.5, 20.5], [0.5, 20.5]]), np.full((2, 2), HARD)
    loss = tyre_loss(tyre, age, np.array([1.0, 1.5]), params)
    assert loss[0, 0] == loss[1, 0]
    worn = loss[:, 1] - loss[:, 0]
    assert worn[1] == pytest.approx(1.5 * worn[0])


def test_a_much_quicker_car_gets_past() -> None:
    params = quiet([2.5, 0], laps=15)
    assert (positions(finish(begin(params), params)) == [[2, 1]]).all()


# --- Whole races -----------------------------------------------------------------------------


def test_full_races_keep_the_rules() -> None:
    params = replace(MONZA, laps=30)
    seeds = np.arange(12)
    team = params.cars.team

    def watch(before: RaceState, after: RaceState) -> None:
        assert (after.progress >= before.progress - 1e-12).all()
        for mates in (np.flatnonzero(team == t) for t in np.unique(team)):
            boxed = (after.pit_phase[:, mates] == IN_BOX) & after.running[:, mates]
            assert (boxed.sum(axis=1) <= 1).all()

    end = run(params, seeds, pace_grid(params, seeds), choose_rivals(seeds, params), watch)
    result = classify(end)
    assert not result.disqualified.any()
    assert (np.sort(result.position, axis=1) == np.arange(1, 21)).all()
    assert (result.laps[result.classified] <= params.laps).all()
