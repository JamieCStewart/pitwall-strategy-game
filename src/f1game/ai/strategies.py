"""A small set of varied strategies, and rivals that follow them (SPEC 6.4).

Rivals see only `Visible`. They know the tyre estimates, as a pit wall would.
"""

from dataclasses import dataclass
from itertools import permutations, product

import numpy as np

from f1game.engine import rng
from f1game.engine.params import COMPOUNDS, GREEN, Bools, Floats, Ints, RaceParams
from f1game.engine.state import NO_CHANGE, Decisions, Visible

MAX_STOPS = 3
MIN_STINT = 8
NEVER = 10_000
# Purposes for the shared random lookup, clear of the engine's own.
PLAN, JITTER, NERVE, ORDER = 101, 102, 103, 104
# How often classified cars used each order of tyres: 285 cars in 16 dry races of 2023-2024.
SEEN_ORDERS = {
    "MH": 76, "HM": 23, "SH": 2, "MS": 2,
    "MHH": 55, "HHM": 5, "HMH": 3, "MMH": 11, "MHM": 44, "HMM": 8,
    "SHH": 5, "HSH": 1, "SMH": 16, "MHS": 6, "SHM": 6, "HMS": 1,
    "SSH": 3, "SMS": 8, "MSS": 1, "SSMS": 1, "SMHS": 1, "SMHM": 2,
    "MHHM": 2, "HMMM": 1, "MHHS": 1, "MHMS": 1,
}  # fmt: skip


@dataclass(frozen=True)
class Plan:
    compounds: tuple[int, ...]
    stop_laps: tuple[int, ...]
    cost_s: float
    """Time lost to tyres and stops on an empty track."""


def stint_costs(params: RaceParams) -> np.ndarray[tuple[int, int], np.dtype[np.float64]]:
    """Seconds lost to a compound over a stint, indexed [compound, laps]."""
    age, tyres = np.arange(params.laps), params.tyres
    loss = (
        tyres.offset_s[:, None]
        + tyres.wear_s_per_lap[:, None] * age
        + tyres.cliff_s_per_lap[:, None] * np.maximum(age - tyres.cliff_age[:, None], 0)
    )
    return np.hstack([np.zeros((3, 1)), loss.cumsum(axis=1)])


def candidate_plans(params: RaceParams, within_s: float = 15.0, most: int = 6) -> list[Plan]:
    """The best timing for each choice of tyres, then the quickest few that differ, and at least one
    for every number of stops that comes close."""
    costs, laps = stint_costs(params), params.laps
    # best[c][n]: cheapest way to cover n laps ending a given sequence, built stint by stint.
    plans: dict[tuple[int, ...], Plan] = {}
    for stops in range(1, MAX_STOPS + 1):
        for compounds in product(range(3), repeat=stops + 1):
            if len(set(compounds)) < 2:
                continue
            kind = tuple(sorted(compounds))
            plan = _best_timing(compounds, costs, laps, params.pit.loss_s)
            # Stint order hardly matters to an empty track; keep the first of equals.
            if kind not in plans or plan.cost_s < plans[kind].cost_s - 1e-9:
                plans[kind] = plan
    ranked = sorted(plans.values(), key=lambda p: p.cost_s)
    close = [p for p in ranked if p.cost_s <= ranked[0].cost_s + within_s]
    kept, spare = close[:most], close[most:]
    for p in spare:
        if len(p.stop_laps) not in {len(k.stop_laps) for k in kept}:
            kept.append(p)
    return kept


def stint_orders(plan: Plan, params: RaceParams) -> tuple[list[Plan], Floats]:
    """The same tyres in every order, and how often each is used. An empty track does not care about
    the order, so real habits decide it: usually softer first, but not always."""
    costs = stint_costs(params)
    orders = [
        _best_timing(c, costs, params.laps, params.pit.loss_s)
        for c in sorted(set(permutations(plan.compounds)))
    ]
    # One is added to each count, so that an order nobody happened to use is rare, not impossible.
    names = ["".join(COMPOUNDS[c][0] for c in p.compounds) for p in orders]
    share = np.array([SEEN_ORDERS.get(name, 0) + 1.0 for name in names])
    return orders, share / share.sum()


def _best_timing(
    compounds: tuple[int, ...],
    costs: np.ndarray[tuple[int, int], np.dtype[np.float64]],
    laps: int,
    pit_loss: float,
) -> Plan:
    total = np.where(np.arange(laps + 1) >= MIN_STINT, costs[compounds[0]], np.inf)
    history = []
    for c in compounds[1:]:
        lengths = np.arange(laps + 1)[:, None] - np.arange(laps + 1)[None, :]
        usable = lengths >= MIN_STINT
        options = np.where(usable, total[None, :] + costs[c][np.where(usable, lengths, 0)], np.inf)
        history.append(options.argmin(axis=1))
        total = options.min(axis=1) + pit_loss
    at, stop_laps = laps, []
    for choice in reversed(history):
        at = int(choice[at])
        stop_laps.append(at)
    return Plan(compounds, tuple(reversed(stop_laps)), float(total[laps]))


@dataclass(frozen=True)
class Rivals:
    """Plans for every car in every race, indexed [race, car, stop]."""

    compounds: Ints
    stop_laps: Ints
    nerve: Ints
    """How many laps early each car will stop to use a safety car."""

    @property
    def starting(self) -> Ints:
        return np.asarray(self.compounds[:, :, 0])

    def decide(self, view: Visible) -> Decisions:
        done = np.minimum(view.stops, MAX_STOPS - 1)[:, :, None]
        due = np.take_along_axis(self.stop_laps, done, axis=2)[:, :, 0]
        tyre = np.take_along_axis(self.compounds, done + 1, axis=2)[:, :, 0]
        left: Bools = view.stops < MAX_STOPS
        caution = (view.status != GREEN)[:, None] & (view.lap > 1) & (view.tyre_age >= 5)
        now = left & (view.lap >= due - np.where(caution, self.nerve, 0)) & (due < NEVER)
        now &= view.running & ~view.in_pit & (view.order == NO_CHANGE)
        return Decisions(
            pit=np.where(now, tyre, NO_CHANGE), mode=np.full(view.lap.shape, NO_CHANGE)
        )


def choose_rivals(seeds: Ints, params: RaceParams, spread_s: float = 6.0) -> Rivals:
    """Give each car a plan: quicker ones more often, and never the same for both team-mates."""
    plans = candidate_plans(params)
    seed, cars = np.asarray(seeds)[:, None], len(params.cars.name)
    car = np.arange(cars)[None, :]
    weight = np.exp(-np.array([p.cost_s - plans[0].cost_s for p in plans]) / spread_s)
    # Weighted choice without repeats inside a team: each car ranks the plans its own way.
    keys = np.stack(
        [
            np.log(rng.uniform(seed, PLAN + 1000 * i, 0, car) + 1e-300) / w
            for i, w in enumerate(weight)
        ],
        axis=2,
    )
    ranking = (-keys).argsort(axis=2)
    chosen = ranking[:, :, 0].copy()
    if len(plans) > 1:
        for c in range(cars):
            mates = [m for m in range(c) if params.cars.team[m] == params.cars.team[c]]
            for m in mates[:1]:
                clash = chosen[:, c] == chosen[:, m]
                chosen[clash, c] = ranking[clash, c, 1]

    compounds = np.zeros((*chosen.shape, MAX_STOPS + 1), dtype=np.int64)
    laps = np.full((*chosen.shape, MAX_STOPS), NEVER)
    roll = np.broadcast_to(rng.uniform(seed, ORDER, 0, car), chosen.shape)
    for i, plan in enumerate(plans):
        orders, share = stint_orders(plan, params)
        which = np.minimum(np.searchsorted(share.cumsum(), roll), len(orders) - 1)
        for j, ordered in enumerate(orders):
            here = (chosen == i) & (which == j)
            compounds[here, : len(ordered.compounds)] = ordered.compounds
            laps[here, : len(ordered.stop_laps)] = ordered.stop_laps
    jitter = np.stack([rng.uniform(seed, JITTER, s, car) for s in range(MAX_STOPS)], axis=2)
    shifted = np.clip(laps + np.floor(7 * jitter).astype(np.int64) - 3, 2, params.laps - 2)
    return Rivals(
        compounds=compounds,
        stop_laps=np.where(laps == NEVER, NEVER, shifted),
        nerve=5 + np.floor(8 * rng.uniform(seed, NERVE, 0, car)).astype(np.int64),
    )
