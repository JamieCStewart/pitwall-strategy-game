"""The state of one or many races, and what a player may see of it.

Arrays are indexed [race, car], or [race] for the track. A live game is simply a batch of one.
"""

from dataclasses import dataclass, fields, replace

import numpy as np

from f1game.engine import rng
from f1game.engine.params import GREEN, NORMAL, Bools, Floats, Ints, RaceParams

NO_CHANGE, CANCEL = -1, -2
ON_TRACK, TO_BOX, IN_BOX, TO_EXIT = 0, 1, 2, 3


@dataclass(frozen=True)
class Decisions:
    """Orders for this step, indexed [race, car]. Orders stand until carried out or changed."""

    pit: Ints
    """Compound to fit at the next chance, or NO_CHANGE, or CANCEL."""
    mode: Ints
    """Pace mode, or NO_CHANGE."""

    @staticmethod
    def none(races: int, cars: int) -> "Decisions":
        blank = np.full((races, cars), NO_CHANGE)
        return Decisions(blank, blank.copy())


@dataclass(frozen=True)
class RaceState:
    # Track
    seed: Ints
    step: int
    status: Ints
    status_until: Floats
    """When the current caution is due to end, by the race clock."""
    chequered_at: Floats
    """When the winner finished; infinite until then."""
    # Cars
    progress: Floats
    """Laps covered, counting part laps. Slightly below zero on the grid."""
    lap: Ints
    """The lap a car is on, from 1."""
    lap_started: Floats
    last_lap_s: Floats
    line_gap_s: Floats
    """Gap to the car ahead when this lap began."""
    compound: Ints
    used: Ints
    """Compounds used so far, one bit each."""
    tyre_age: Floats
    """Laps on this set."""
    tyre_wear: Floats
    """Laps of wear on this set, counting pace modes."""
    stops: Ints
    mode: Ints
    order: Ints
    """Compound to fit at the next stop, or NO_CHANGE."""
    pit_phase: Ints
    pit_speed: Floats
    pit_wait: Floats
    pass_left_s: Floats
    pass_rate: Floats
    retired: Bools
    finished_at: Floats
    # Hidden: the future or the car's true pace. Never shown to players or AI.
    caution_at: Floats
    """When each kind of caution begins in the current nominal lap, indexed [race, kind]."""
    race_wear: Floats
    """Today's tyre wear as a multiple of the usual, the same for every car. Indexed [race]."""
    race_day_pct: Floats
    lap_1_s: Floats
    lap_noise_pct: Floats
    slow_roll: Floats
    slow_pct: Floats
    retire_at: Floats
    pass_at: Floats
    pass_roll: Floats
    settle_s: Floats

    @property
    def running(self) -> Bools:
        return ~self.retired & np.isinf(self.finished_at)

    @property
    def over(self) -> Bools:
        """Races with no car still running."""
        return np.asarray(~self.running.any(axis=1))


@dataclass(frozen=True)
class Visible:
    """What a pit wall can see. AI gets this and nothing else."""

    clock_s: float
    laps: int
    status: Ints
    progress: Floats
    lap: Ints
    position: Ints
    compound: Ints
    tyre_age: Floats
    stops: Ints
    used: Ints
    mode: Ints
    order: Ints
    in_pit: Bools
    running: Bools
    last_lap_s: Floats


def visible(state: RaceState, params: RaceParams) -> Visible:
    return Visible(
        clock_s=state.step * params.step_s,
        laps=params.laps,
        status=state.status,
        progress=state.progress,
        lap=state.lap,
        position=positions(state),
        compound=state.compound,
        tyre_age=state.tyre_age,
        stops=state.stops,
        used=state.used,
        mode=state.mode,
        order=state.order,
        in_pit=state.pit_phase != ON_TRACK,
        running=state.running,
        last_lap_s=state.last_lap_s,
    )


def next_stop_lap(view: Visible, params: RaceParams) -> Ints:
    """The lap at whose end a car would pit if ordered in now: this one, unless it has passed the
    pit entry."""
    missed = view.progress >= view.lap - 1 + params.pit.entry_fraction
    return np.asarray(view.lap + missed)


def positions(state: RaceState) -> Ints:
    """Running order from 1. Finishers rank by laps then time; retired cars come last."""
    laps = np.where(state.retired, state.progress - 1e6, state.progress)
    time = np.where(np.isinf(state.finished_at), 0.0, state.finished_at)
    order = np.lexsort((time, -laps), axis=1)
    ranks = np.empty_like(order)
    np.put_along_axis(ranks, order, np.arange(1, order.shape[1] + 1)[None, :], axis=1)
    return ranks


def select(state: RaceState, races: Bools) -> RaceState:
    """The chosen races alone."""
    return replace(
        state,
        **{
            f.name: getattr(state, f.name)[races]
            for f in fields(state)
            if isinstance(getattr(state, f.name), np.ndarray)
        },
    )


def draw_lap(seed: Ints, lap: Ints, car: Ints, params: RaceParams) -> tuple[Floats, ...]:
    """A car's luck for one lap: noise, slow-lap roll and size, retirement, passing, following."""
    nearest, furthest = params.following.settle_gap_s
    variation = params.variation
    noise = variation.shape.draw(rng.uniform(seed, rng.LAP_SHAPE, lap, car))
    noise = noise * params.cars.spread_pct[car]
    extra = variation.slow_mean_pct - variation.slow_least_pct
    size = variation.slow_least_pct - extra * np.log1p(-rng.uniform(seed, rng.SLOW_SIZE, lap, car))
    chance = np.where(lap == 1, params.retire_lap_1, params.retire_per_lap)
    retires = rng.uniform(seed, rng.RETIRE, lap, car) < chance
    where = lap - 1 + rng.uniform(seed, rng.RETIRE_AT, lap, car)
    return (
        noise,
        rng.uniform(seed, rng.SLOW_LAP, lap, car),
        size,
        np.where(retires, where, np.inf),
        lap - 1 + 0.98 * rng.uniform(seed, rng.PASS_AT, lap, car),
        rng.uniform(seed, rng.PASS, lap, car),
        nearest
        + (furthest - nearest)
        * rng.uniform(seed, rng.SETTLE, lap // params.following.settle_laps, car),
    )


def draw_race_wear(seeds: Ints, params: RaceParams) -> Floats:
    """Never negative, and 1 on average, so that fitted wear still holds over many races."""
    sd = np.sqrt(np.log1p(params.tyres.race_spread**2))
    luck = rng.normal(seeds, (rng.RACE_WEAR_A, rng.RACE_WEAR_B), 0, 0)
    return np.asarray(np.exp(sd * luck - sd**2 / 2))


def start_race(seeds: Ints, grid: Ints, compounds: Ints, params: RaceParams) -> RaceState:
    """Cars on the grid. `grid` (from 1) and `compounds` are indexed [race, car]."""
    races, cars = grid.shape
    if not (np.sort(grid, axis=1) == np.arange(1, cars + 1)).all():
        raise ValueError("every grid must hold each position once")
    seed, car = np.asarray(seeds)[:, None], np.arange(cars)[None, :]
    start = params.start
    progress = -(grid - 1) * start.grid_gap_s / params.base_lap_s

    # Everyone's lap 1 is timed so that they finish it in a drawn order, evenly spaced.
    roll = rng.uniform(seed, rng.LAP_1_GAIN, 1, car)
    gained = np.zeros((races, cars))
    for slot in range(1, cars + 1):
        here = grid == slot
        gained[here] = start.gained[min(slot, len(start.gained)) - 1].draw(roll[here])
    score = grid - gained + 0.5 * rng.uniform(seed, rng.LAP_1_TIE, 1, car)
    rank = score.argsort(axis=1).argsort(axis=1)
    race_day = params.variation.race_day_sd_pct * rng.normal(
        seed, (rng.RACE_DAY_A, rng.RACE_DAY_B), 0, car
    )
    level = params.base_lap_s * (1 + (params.cars.pace_pct + race_day) / 100)
    own = level + params.tyres.offset_s[compounds] + params.fuel_s
    leader = np.take_along_axis(own, rank.argmin(axis=1)[:, None], axis=1)
    ends = leader + start.extra_s + rank * start.spacing_s

    lap = np.ones((races, cars), dtype=np.int64)
    noise, slow_roll, slow_pct, retire_at, pass_at, pass_roll, settle = draw_lap(
        np.broadcast_to(seed, lap.shape), lap, np.broadcast_to(car, lap.shape), params
    )

    def zeros() -> Floats:
        return np.zeros((races, cars))

    def blank(value: int = 0) -> Ints:
        return np.full((races, cars), value, dtype=np.int64)

    return RaceState(
        seed=np.asarray(seeds, dtype=np.int64),
        step=0,
        status=np.full(races, GREEN, dtype=np.int64),
        status_until=np.zeros(races),
        chequered_at=np.full(races, np.inf),
        progress=progress,
        lap=lap,
        lap_started=zeros(),
        last_lap_s=np.full((races, cars), np.nan),
        line_gap_s=np.full((races, cars), np.inf),
        compound=compounds.astype(np.int64),
        used=(1 << compounds).astype(np.int64),
        tyre_age=zeros(),
        tyre_wear=zeros(),
        stops=blank(),
        mode=blank(NORMAL),
        order=blank(NO_CHANGE),
        pit_phase=blank(ON_TRACK),
        pit_speed=zeros(),
        pit_wait=zeros(),
        pass_left_s=zeros(),
        pass_rate=zeros(),
        retired=np.zeros((races, cars), dtype=bool),
        finished_at=np.full((races, cars), np.inf),
        caution_at=np.full((races, 2), np.inf),
        race_wear=draw_race_wear(np.asarray(seeds), params),
        race_day_pct=race_day,
        lap_1_s=ends / (1 - progress),
        lap_noise_pct=noise,
        slow_roll=slow_roll,
        slow_pct=slow_pct,
        retire_at=retire_at,
        pass_at=pass_at,
        pass_roll=pass_roll,
        settle_s=settle,
    )
