"""Does strategy matter, and is any one strategy an obvious best? (SPEC 5.3 and 9, M4)

    uv run python -m f1game.balance            # writes reports/m5a-balance.md
    uv run python -m f1game.balance --races 200

Every car is equally quick. One car swaps its own plan for the strategy under test, with the same
seeds, so its luck and the safety cars stay the same and only the strategy differs.
"""

import argparse
import os
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace

import numpy as np

from f1game.ai.simulate import pace_grid, run
from f1game.ai.strategies import (
    MAX_STOPS,
    NEVER,
    Plan,
    Rivals,
    candidate_plans,
    choose_rivals,
    stint_orders,
)
from f1game.engine import Decisions, Visible, classify, rng
from f1game.engine.params import (
    COMPOUNDS,
    CONSERVE,
    HARD,
    MEDIUM,
    NORMAL,
    PUSH,
    SOFT,
    Floats,
    Ints,
    RaceParams,
)
from f1game.models.charts import NAMES
from f1game.models.config import ROOT, load_model_config
from f1game.models.race_params import race_params

CAR = 0
BATCH = 100
MIN_TIMED = 30
RANDOM_STOPS, RANDOM_TYRE, RANDOM_LAP, RANDOM_MODE = 301, 310, 320, 330
ModeRule = Callable[[Visible, Ints], Ints]
"""The pace mode for the test car, from what it sees and the lap it plans to stop."""


def equal_cars(params: RaceParams) -> RaceParams:
    cars = params.cars
    n = len(cars.name)
    level = replace(
        cars, pace_pct=np.zeros(n), spread_pct=np.full(n, float(np.median(cars.spread_pct)))
    )
    return replace(params, cars=level)


# --- Pace modes on paper ---------------------------------------------------------------------


def best_modes(params: RaceParams, compound: int, laps: int) -> tuple[float, list[int]]:
    """The quickest way to drive a stint on a clear track: seconds gained on normal pace all the
    way, and the mode for each lap. Found by working back from the end over every amount of wear."""
    grain, modes, tyres = 0.1, params.modes, params.tyres
    use = np.rint(modes.tyre_wear / grain).astype(int)
    worn = np.arange(laps * int(use.max()) + 1) * grain
    loss = tyres.wear_s_per_lap[compound] * worn + tyres.cliff_s_per_lap[compound] * np.maximum(
        worn - tyres.cliff_age[compound], 0
    )
    at = np.arange(len(worn))
    ahead, picks = np.zeros(len(worn)), []
    for _ in range(laps):
        options = np.stack(
            [
                modes.lap_time_s[m] + loss + ahead[np.minimum(at + use[m], len(at) - 1)]
                for m in range(3)
            ]
        )
        picks.append(options.argmin(axis=0))
        ahead = options.min(axis=0)
    chosen, wear = [], 0
    for pick in reversed(picks):
        chosen.append(int(pick[wear]))
        wear += int(use[chosen[-1]])
    normal = float(loss[np.arange(laps) * use[NORMAL]].sum())
    return normal - float(ahead[0]), chosen


def one_mode(params: RaceParams, mode: int) -> RaceParams:
    """Parameters under which normal pace costs what a race in one mode does, for planning."""
    tyres, wear = params.tyres, float(params.modes.tyre_wear[mode])
    return replace(
        params,
        tyres=replace(
            tyres,
            wear_s_per_lap=tyres.wear_s_per_lap * wear,
            cliff_age=tyres.cliff_age / wear,
            cliff_s_per_lap=tyres.cliff_s_per_lap * wear,
        ),
    )


def mode_costs(params: RaceParams) -> dict[str, float]:
    """Seconds lost over a race on a clear track against normal pace, each with its best stops."""
    normal = candidate_plans(params)[0]
    costs = {}
    for mode, name in ((PUSH, "push"), (CONSERVE, "conserve")):
        plan = candidate_plans(one_mode(params, mode))[0]
        costs[name] = plan.cost_s + params.laps * float(params.modes.lap_time_s[mode])
        costs[name] -= normal.cost_s
    ends = [0, *normal.stop_laps, params.laps]
    costs["mixed"] = -sum(
        best_modes(params, c, b - a)[0]
        for c, a, b in zip(normal.compounds, ends[:-1], ends[1:], strict=True)
    )
    return costs


# --- Strategies under test -------------------------------------------------------------------


@dataclass(frozen=True)
class Strategy:
    name: str
    kind: str
    """own: the car's own AI plan. replanned: stops chosen to suit `mode`. random. fixed: `plan`."""
    mode: int | None = NORMAL
    """A pace mode for the whole race, or None for the best mix found on paper."""
    plan: Plan | None = None


class OneTested:
    """Rivals as usual, with one car following the strategy under test."""

    def __init__(self, strategy: Strategy, seeds: Ints, params: RaceParams) -> None:
        self.strategy, self.seeds, self.params = strategy, seeds, params
        base = choose_rivals(seeds, params)
        compounds, laps = base.compounds.copy(), base.stop_laps.copy()
        if strategy.kind == "replanned" and strategy.mode is not None:
            other = choose_rivals(seeds, one_mode(params, strategy.mode))
            compounds[:, CAR], laps[:, CAR] = other.compounds[:, CAR], other.stop_laps[:, CAR]
        elif strategy.kind == "random":
            for i, seed in enumerate(seeds):
                compounds[i, CAR], laps[i, CAR] = random_plan(int(seed), params.laps)
        elif strategy.plan is not None:
            n = len(strategy.plan.stop_laps)
            compounds[:, CAR], laps[:, CAR] = 0, NEVER
            compounds[:, CAR, : n + 1] = strategy.plan.compounds
            laps[:, CAR, :n] = strategy.plan.stop_laps
        self.rivals = Rivals(compounds, laps, base.nerve)
        self.longest = params.laps + 1
        if strategy.mode is None:
            # Mode by laps left in the stint, for each compound, from the paper answer.
            self.by_left = np.full((3, self.longest + 1), NORMAL)
            for c in range(3):
                known = min(30, params.laps)
                chosen = best_modes(params, c, known)[1]
                self.by_left[c, 1 : known + 1] = chosen[::-1]
                self.by_left[c, known + 1 :] = chosen[0]

    @property
    def starting(self) -> Ints:
        return self.rivals.starting

    def decide(self, view: Visible) -> Decisions:
        decisions = self.rivals.decide(view)
        lap = view.lap[:, CAR]
        if self.strategy.kind == "random":
            roll = rng.uniform(self.seeds[:, None], RANDOM_MODE, lap[:, None], CAR)[:, 0]
            decisions.mode[:, CAR] = np.floor(3 * roll).astype(np.int64)
        elif self.strategy.mode is None:
            done = view.stops[:, CAR]
            due = np.take_along_axis(
                self.rivals.stop_laps[:, CAR], np.minimum(done, MAX_STOPS - 1)[:, None], axis=1
            )[:, 0]
            ends = np.where(done < MAX_STOPS, np.minimum(due, view.laps), view.laps)
            left = np.clip(ends - lap + 1, 1, self.longest)
            decisions.mode[:, CAR] = self.by_left[view.compound[:, CAR], left]
        else:
            decisions.mode[:, CAR] = self.strategy.mode
        return decisions


def random_plan(seed: int, laps: int) -> tuple[Ints, Ints]:
    """Any legal plan: one to three stops, on any laps at least five apart, for any tyres."""
    draw = np.random.default_rng([RANDOM_STOPS, seed])
    stops = int(draw.integers(1, MAX_STOPS + 1))
    compounds, at = np.zeros(MAX_STOPS + 1, np.int64), np.full(MAX_STOPS, NEVER)
    while len(set(compounds[: stops + 1].tolist())) < 2:
        compounds[: stops + 1] = draw.integers(0, 3, stops + 1)
    while True:
        chosen = np.sort(draw.integers(5, laps - 4, stops))
        if (np.diff(chosen) >= 5).all():
            at[:stops] = chosen
            return compounds, at


# --- Races -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    place: Floats
    time_s: Floats
    """Race time, or nan if the car did not cover the full distance."""


def _batch(job: tuple[Strategy, RaceParams, int, int]) -> Outcome:
    strategy, params, first, count = job
    seeds = np.arange(first, first + count)
    end = run(params, seeds, pace_grid(params, seeds), OneTested(strategy, seeds, params))
    result = classify(end)
    full = result.classified[:, CAR] & (result.laps[:, CAR] == params.laps)
    return Outcome(
        result.position[:, CAR].astype(float),
        np.where(full, result.time_s[:, CAR], np.nan),
    )


Job = tuple[Strategy, RaceParams]


def play(jobs: list[Job], races: list[int]) -> list[Outcome]:
    """Each job's races, spread over the processor's cores."""
    batches, owner = [], []
    for i, ((s, p), wanted) in enumerate(zip(jobs, races, strict=True)):
        for first in range(0, wanted, BATCH):
            batches.append((s, p, 5_000_000 + first, min(BATCH, wanted - first)))
            owner.append(i)
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        done = list(pool.map(_batch, batches))
    out = []
    for i in range(len(jobs)):
        mine = [o for o, job in zip(done, owner, strict=True) if job == i]
        out.append(
            Outcome(
                np.concatenate([o.place for o in mine]), np.concatenate([o.time_s for o in mine])
            )
        )
    return out


@dataclass(frozen=True)
class Difference:
    """A strategy less the one it is compared with, in the same races."""

    places: float
    places_error: float
    """One standard error."""
    seconds: float
    """Over races where both covered the full distance; nan if there are too few of those."""
    seconds_error: float
    better: float
    """Share of races in which it finished higher, counting half for the same place."""

    @property
    def loses(self) -> bool:
        return self.places > 2 * self.places_error


def compare(tested: Outcome, base: Outcome) -> Difference:
    n = min(len(tested.place), len(base.place))  # both start from the same seed
    places = tested.place[:n] - base.place[:n]
    seconds = tested.time_s[:n] - base.time_s[:n]
    seconds = seconds[~np.isnan(seconds)]

    if len(seconds) < MIN_TIMED:
        seconds = np.full(2, np.nan)

    def error(values: Floats) -> float:
        return float(values.std(ddof=1) / len(values) ** 0.5)

    return Difference(
        float(places.mean()),
        error(places),
        float(seconds.mean()),
        error(seconds),
        float((places < 0).mean() + (places == 0).mean() / 2),
    )


# --- Report ----------------------------------------------------------------------------------

OWN = Strategy("AI plan", "own")
MUST_LOSE = [
    Strategy("Always push, AI's stops", "own", PUSH),
    Strategy("Always push, stops to suit", "replanned", PUSH),
    Strategy("Always conserve, AI's stops", "own", CONSERVE),
    Strategy("Always conserve, stops to suit", "replanned", CONSERVE),
    Strategy("Random stops, tyres and modes", "random"),
]
MIXED = Strategy("Best mix of modes on paper", "own", None)


def letters(plan: Plan) -> str:
    return "-".join(COMPOUNDS[c][0] for c in plan.compounds)


def usual_order(plan: Plan, params: RaceParams) -> Plan:
    orders, share = stint_orders(plan, params)
    return orders[int(share.argmax())]


def swap_pairs(params: RaceParams) -> list[tuple[Plan, Plan]]:
    """The same stops with mediums, then with hards."""
    out = []
    for stops in (1, 2):
        plans = [
            p
            for p in candidate_plans(params, within_s=1e9, most=1000)
            if len(p.stop_laps) == stops and p.compounds.count(SOFT) == 1
        ]
        found = usual_order(plans[0], params)
        first = tuple(SOFT if i == 0 else MEDIUM for i in range(stops + 1))
        second = tuple(SOFT if i == 0 else HARD for i in range(stops + 1))
        out.append((Plan(first, found.stop_laps, 0.0), Plan(second, found.stop_laps, 0.0)))
    return out


def same_cliff(params: RaceParams) -> RaceParams:
    """Hards given the medium's cliff: what is left is what the data says about them."""
    age = params.tyres.cliff_age.copy()
    age[HARD] = age[MEDIUM]
    return replace(params, tyres=replace(params.tyres, cliff_age=age))


def report(races: int) -> str:
    tracks = {t: equal_cars(race_params(t, 2025)) for t in load_model_config().tracks}
    jobs: list[Job] = []
    # What each job is for: (track, group, name), in step with `jobs`.
    labels: list[tuple[str, str, str]] = []

    def add(track: str, group: str, strategy: Strategy, params: RaceParams) -> None:
        jobs.append((strategy, params))
        labels.append((track, group, strategy.name))

    for track, params in tracks.items():
        for strategy in (OWN, *MUST_LOSE, MIXED):
            add(track, "main", strategy, params)
        for plan in candidate_plans(params):
            ordered = usual_order(plan, params)
            add(track, "plans", Strategy(letters(ordered), "fixed", plan=ordered), params)
        for variant, changed in (("as fitted", params), ("same cliff", same_cliff(params))):
            for medium, hard in swap_pairs(params):
                for plan in (medium, hard):
                    name = f"{variant}|{len(plan.stop_laps)}|{letters(plan)[-1]}"
                    add(track, "swap", Strategy(name, "fixed", plan=plan), changed)
    fewer = max(1, races * 2 // 5)
    wanted = [races if group == "main" else fewer for _, group, _ in labels]
    found = dict(zip(labels, play(jobs, wanted), strict=True))

    modes = tracks["Monza"].modes
    lines = [
        "# M5a balance",
        "",
        f"Generated by `uv run python -m f1game.balance --races {races}`. {races:,} races for each"
        " strategy at each track, with 20 equally quick cars. One car follows the strategy; the"
        " rest follow AI plans. Differences are against the same car on its AI plan in the same"
        f" races. ± is one standard error. The last two sections use {fewer:,} races.",
        "",
        "Pace modes: "
        + "; ".join(
            f"{name} {modes.lap_time_s[m]:+.1f} s a lap, {modes.tyre_wear[m]:g}x wear"
            for m, name in ((PUSH, "push"), (CONSERVE, "conserve"))
        )
        + ".",
        "",
        "## Must lose to the AI plan",
        "",
        "| Track | Strategy | Places lost | Seconds lost | |",
        "|---|---|---|---|---|",
    ]

    def row(track: str, name: str, d: Difference, verdict: str) -> str:
        time = f"{d.seconds:+.1f} ± {d.seconds_error:.1f}"
        if np.isnan(d.seconds):
            time = "usually lapped"
        return (
            f"| {NAMES.get(track, track)} | {name} | {d.places:+.2f} ± {d.places_error:.2f}"
            f" | {time} | {verdict} |"
        )

    for track in tracks:
        base = found[track, "main", OWN.name]
        for s in MUST_LOSE:
            d = compare(found[track, "main", s.name], base)
            lines.append(row(track, s.name, d, "loses" if d.loses else "**does not lose**"))
    lines += [
        "",
        "## How much modes are worth",
        "",
        "The best mix conserves early in a stint and pushes at its end, as worked out for a clear"
        " track. It should help a little and not decide races.",
        "",
        "| Track | Strategy | Places lost | Seconds lost | On paper |",
        "|---|---|---|---|---|",
    ]
    for track, params in tracks.items():
        d = compare(found[track, "main", MIXED.name], found[track, "main", OWN.name])
        lines.append(row(track, MIXED.name, d, f"{mode_costs(params)['mixed']:+.1f} s"))
    lines += [
        "",
        "## Is there an obvious best plan?",
        "",
        "Each quick plan, followed whatever happens (stops still come forward under a caution)."
        " Best in: how often it beats all the other plans here in the same race, sharing ties.",
        "",
        "| Track | Plan | Places against AI plans | Seconds | Best in |",
        "|---|---|---|---|---|",
    ]
    for track in tracks:
        names = [n for t, g, n in labels if t == track and g == "plans"]
        places = np.stack([found[track, "plans", n].place for n in names])
        top = places == places.min(axis=0)
        wins = (top / top.sum(axis=0)).mean(axis=1)
        for name, share in zip(names, wins, strict=True):
            d = compare(found[track, "plans", name], found[track, "main", OWN.name])
            lines.append(row(track, name, d, f"{share:.0%}"))
    lines += [
        "",
        "## Medium or hard?",
        "",
        "The same stops after a first stint on softs, with hards in place of mediums. Negative"
        " means hards are better. The second set gives hards the medium's assumed cliff, which"
        " leaves only what the data shows.",
        "",
        "| Track | Stops | Cliff | Places | Seconds | Hards finish higher |",
        "|---|---|---|---|---|---|",
    ]
    for track in tracks:
        for variant in ("as fitted", "same cliff"):
            for stops in (1, 2):
                key = f"{variant}|{stops}|"
                d = compare(found[track, "swap", key + "H"], found[track, "swap", key + "M"])
                lines.append(
                    f"| {NAMES.get(track, track)} | {stops} | {variant}"
                    f" | {d.places:+.2f} ± {d.places_error:.2f}"
                    f" | {d.seconds:+.1f} ± {d.seconds_error:.1f} | {d.better:.0%} |"
                )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Check that strategy matters and none is best.")
    parser.add_argument("--races", type=int, default=1000)
    args = parser.parse_args()
    text = report(args.races)
    (ROOT / "reports" / "m5a-balance.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
