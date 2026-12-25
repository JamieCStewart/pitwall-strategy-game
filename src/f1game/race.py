"""Run one race and print it lap by lap.

    uv run python -m f1game.race Monza --seed 7
    uv run python -m f1game.race Monza --seed 7 --car NOR --pit 20.5:HARD --pit SC:MEDIUM

`--pit` gives your car orders in place of its planned stops. `20.5:HARD` orders it in halfway round
lap 21. `SC` or `VSC` orders it in the moment one appears. It pits on that lap if it has not yet
passed the pit entry, and otherwise on the next.
"""

import argparse
from dataclasses import dataclass

import numpy as np

from f1game.ai.simulate import pace_grid
from f1game.ai.strategies import choose_rivals
from f1game.engine import advance, classify, next_stop_lap, start_race, visible
from f1game.engine.params import COMPOUNDS, GREEN, SAFETY_CAR, VSC, RaceParams
from f1game.engine.state import IN_BOX, NO_CHANGE, ON_TRACK, RaceState
from f1game.models.config import load_model_config
from f1game.models.race_params import race_params

STATUS = {SAFETY_CAR: "SC", VSC: "VSC"}


@dataclass(frozen=True)
class Order:
    when: str
    """A distance in laps, or SC or VSC."""
    compound: int

    @staticmethod
    def parse(text: str) -> "Order":
        when, _, compound = text.upper().partition(":")
        if compound not in COMPOUNDS:
            raise argparse.ArgumentTypeError(f"{text}: the tyre must be one of {COMPOUNDS}")
        if when not in STATUS.values():
            try:
                float(when)
            except ValueError:
                raise argparse.ArgumentTypeError(f"{text}: expected laps, SC or VSC") from None
        return Order(when, COMPOUNDS.index(compound))

    def is_due(self, before: RaceState, state: RaceState, car: int) -> bool:
        if self.when in STATUS.values():
            now = STATUS.get(int(state.status[0]))
            return now == self.when and state.status[0] != before.status[0]
        at = float(self.when)
        return bool(before.progress[0, car] < at <= state.progress[0, car])


def race(params: RaceParams, seed: int, car: int | None, orders: list[Order]) -> list[str]:
    """The race as lines of text."""
    names, seeds = params.cars.name, np.array([seed])
    rivals = choose_rivals(seeds, params)
    state = before = start_race(seeds, pace_grid(params, seeds), rivals.starting, params)
    lines: list[str] = []
    notes: list[str] = []
    waiting = list(orders)
    while not state.over.all():
        view = visible(state, params)
        decisions = rivals.decide(view)
        if car is not None and orders and state.running[0, car]:
            decisions.pit[0, car] = NO_CHANGE
            for order in [o for o in waiting if o.is_due(before, state, car)]:
                waiting.remove(order)
                decisions.pit[0, car] = order.compound
                lap = next_stop_lap(view, params)[0, car]
                notes.append(
                    f"{names[car]} called in at {state.progress[0, car]:.2f} laps,"
                    f" stops at the end of lap {lap}"
                )
        after = advance(state, decisions, params)
        notes += _events(state, after, names)
        leading_lap = int(state.lap[0].max())
        if after.lap[0].max() > leading_lap or np.isfinite(after.chequered_at[0]) > np.isfinite(
            state.chequered_at[0]
        ):
            lines.append(_lap_line(leading_lap, after, params, car, notes))
            notes = []
        before, state = state, after
    return lines + _results(state, params)


def _events(before: RaceState, after: RaceState, names: tuple[str, ...]) -> list[str]:
    notes = []
    old, new = int(before.status[0]), int(after.status[0])
    if old != new:
        where = after.progress[0].max()
        what = "track clear" if new == GREEN else f"{STATUS[new]} deployed"
        notes.append(f"{what} (leader at {where:.2f} laps)")
    for c in np.flatnonzero(after.stops[0] > before.stops[0]):
        tyre = COMPOUNDS[after.compound[0, c]].lower()
        notes.append(f"{names[c]} fits {tyre}s")
    for c in np.flatnonzero(after.retired[0] & ~before.retired[0]):
        notes.append(f"{names[c]} retires")
    return notes


def _lap_line(
    lap: int, state: RaceState, params: RaceParams, car: int | None, notes: list[str]
) -> str:
    view, names = visible(state, params), params.cars.name
    order = np.argsort(view.position[0])
    pace = params.nominal_lap_s

    def gap(c: int) -> str:
        return f"+{(state.progress[0].max() - state.progress[0, c]) * pace:.1f}"

    top = f"{names[order[0]]} " + " ".join(f"{names[c]} {gap(c)}" for c in order[1:3])
    text = f"{lap:>3}  {STATUS.get(int(state.status[0]), ''):<3} {top:<28}"
    if car is not None and state.retired[0, car]:
        text += f" | {names[car]} out"
    elif car is not None:
        tyre = COMPOUNDS[view.compound[0, car]][0]
        box = {ON_TRACK: "", IN_BOX: " in box"}.get(int(state.pit_phase[0, car]), " in pits")
        text += f" | {names[car]} P{view.position[0, car]} {gap(car)} {tyre}"
        text += f"{view.tyre_age[0, car]:.0f}{box}"
    return f"{text} | {'; '.join(notes)}" if notes else text.rstrip()


def _results(state: RaceState, params: RaceParams) -> list[str]:
    result = classify(state)
    winner = float(np.nanmin(np.where(result.position == 1, result.time_s, np.nan)))
    lines = ["", "Result"]
    for c in np.argsort(result.position[0]):
        laps = params.laps - result.laps[0, c]
        if result.retired[0, c]:
            time = f"retired after {result.laps[0, c]} laps"
        elif result.disqualified[0, c]:
            time = "disqualified: only one compound used"
        elif laps:
            time = f"+{laps} lap{'s' if laps > 1 else ''}"
        else:
            time = f"+{result.time_s[0, c] - winner:.1f}"
        place = f"{result.position[0, c]:>2}" if result.classified[0, c] else " -"
        lines.append(f"{place}  {params.cars.name[c]}  {time}, stops: {state.stops[0, c]}")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("track", choices=load_model_config().tracks)
    parser.add_argument("--year", type=int, default=2025, help="whose cars and drivers to use")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--car", help="a driver to follow, such as NOR")
    parser.add_argument("--pit", action="append", type=Order.parse, default=[], metavar="WHEN:TYRE")
    args = parser.parse_args()
    params = race_params(args.track, args.year)
    if args.car and args.car.upper() not in params.cars.name:
        parser.error(f"--car must be one of {', '.join(params.cars.name)}")
    if args.pit and not args.car:
        parser.error("--pit needs --car")
    car = params.cars.name.index(args.car.upper()) if args.car else None
    print("\n".join(race(params, args.seed, car, args.pit)))


if __name__ == "__main__":
    main()
