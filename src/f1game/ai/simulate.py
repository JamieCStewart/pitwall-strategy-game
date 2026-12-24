"""Run whole races between rivals."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from f1game.ai.strategies import choose_rivals
from f1game.engine import Decisions, RaceState, Visible, advance, rng, start_race, visible
from f1game.engine.params import SAFETY_CAR, VSC, Bools, Floats, Ints, RaceParams
from f1game.engine.state import ON_TRACK

MAX_STEPS = 40_000


class Strategist(Protocol):
    """Anything that can run every car's strategy."""

    @property
    def starting(self) -> Ints: ...

    def decide(self, view: Visible) -> Decisions: ...


@dataclass
class History:
    """What happened, gathered by watching each step. Indexed [race, car, lap - 1] or [race]."""

    line_at: Floats
    """When each car finished each lap."""
    pitted: Bools
    """Whether it came in at the end of that lap."""
    compound: Ints
    """Tyre and its age, in whole laps at the start of the lap."""
    tyre_age: Ints
    under: Bools
    """Whether a caution touched the lap, indexed [race, car, lap - 1, kind]."""
    cautions: Ints
    """How many began, indexed [race, kind]."""

    @staticmethod
    def empty(races: int, params: RaceParams) -> "History":
        shape = (races, len(params.cars.name), params.laps)
        return History(
            line_at=np.full(shape, np.nan),
            pitted=np.zeros(shape, bool),
            compound=np.zeros(shape, int),
            tyre_age=np.zeros(shape, int),
            under=np.zeros((*shape, 2), bool),
            cautions=np.zeros((races, 2), int),
        )

    def __call__(self, before: RaceState, after: RaceState) -> None:
        done = (after.lap > before.lap) | (
            np.isfinite(after.finished_at) & np.isinf(before.finished_at)
        )
        race, car = np.nonzero(done)
        self.line_at[race, car, before.lap[race, car] - 1] = after.lap_started[race, car]
        race, car = np.nonzero((before.pit_phase == ON_TRACK) & (after.pit_phase != ON_TRACK))
        self.pitted[race, car, before.lap[race, car] - 1] = True
        # A stop can fall either side of the line, so tyres are read halfway round.
        half = before.lap - 0.5
        race, car = np.nonzero((before.progress < half) & (after.progress >= half))
        lap = before.lap[race, car] - 1
        self.compound[race, car, lap] = after.compound[race, car]
        self.tyre_age[race, car, lap] = np.rint(after.tyre_age[race, car] - 0.5)
        if (after.status > 0).any():
            race, car = np.nonzero(after.running & (after.status > 0)[:, None])
            self.under[race, car, after.lap[race, car] - 1, after.status[race] - SAFETY_CAR] = True
        for kind in (SAFETY_CAR, VSC):
            began = (after.status == kind) & (before.status != kind)
            self.cautions[:, kind - SAFETY_CAR] += began


def pace_grid(params: RaceParams, seeds: Ints) -> Ints:
    """A grid in order of pace, with some variation, for games without a real one."""
    cars = np.arange(len(params.cars.name))[None, :]
    luck = rng.normal(np.asarray(seeds)[:, None], (201, 202), 0, cars)
    pace = params.cars.pace_pct + params.variation.race_day_sd_pct * luck
    return np.asarray(pace.argsort(axis=1).argsort(axis=1) + 1)


def run(
    params: RaceParams,
    seeds: Ints,
    grid: Ints,
    rivals: Strategist | None = None,
    watch: Callable[[RaceState, RaceState], None] | None = None,
) -> RaceState:
    """Simulate to the finish. `watch` is called with the race before and after every step."""
    rivals = rivals or choose_rivals(seeds, params)
    state = start_race(seeds, grid, rivals.starting, params)
    for _ in range(MAX_STEPS):
        if state.over.all():
            return state
        after = advance(state, rivals.decide(visible(state, params)), params)
        if watch:
            watch(state, after)
        state = after
    raise RuntimeError("the race never finished")
