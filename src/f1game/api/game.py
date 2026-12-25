"""One live race: it takes orders, runs steps and describes what a player may see."""

import hashlib
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

from f1game.ai.simulate import pace_grid
from f1game.ai.strategies import Rivals, choose_rivals
from f1game.api import pitwall
from f1game.api.moments import Caution, Moment, Stop, Story, key_moments, lap_table, place
from f1game.engine import RaceState, advance, classify, positions, start_race, visible
from f1game.engine.params import COMPOUNDS, GREEN, SAFETY_CAR, VSC, RaceParams
from f1game.engine.state import NO_CHANGE, ON_TRACK, Decisions
from f1game.models.config import ROOT
from f1game.models.fit import VERSION
from f1game.models.race_params import load_parameters, race_params, regular_entries

SEASON = 2025
STATUS = {GREEN: "green", SAFETY_CAR: "safety_car", VSC: "vsc"}
MAX_STEPS = 40
Order = tuple[int, int, int]
"""Car, compound (or NO_CHANGE or CANCEL) and pace mode (or NO_CHANGE)."""


@cache
def fingerprint() -> str:
    """Changes whenever a saved race would no longer replay the same way."""
    files = [ROOT / "params" / f"v{VERSION}.json", ROOT / "config" / "race.toml"]
    source = Path(__file__).parents[1]
    files += [p for folder in ("engine", "ai") for p in sorted((source / folder).glob("*.py"))]
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


@cache
def team_names() -> tuple[str, ...]:
    """Teams in the order the engine numbers them."""
    entries = regular_entries(load_parameters(), SEASON)
    return tuple(dict.fromkeys(team for _, team in entries))


@dataclass(frozen=True)
class Setup:
    track: str
    team: str
    tyres: tuple[int, int]
    seed: int


@dataclass
class Stint:
    compound: int
    from_lap: int
    to_lap: int | None = None


@dataclass
class Event:
    step: int
    lap: int
    kind: str
    text: str
    car: int | None = None


@dataclass
class Advanced:
    """The outcome of one request."""

    from_step: int
    frames: list[list[float]] = field(default_factory=list)
    """Laps covered by each car after each step."""
    stopped: str | None = None
    """Why the race should pause: safety_car, vsc, compound or finished."""
    gaps: list[tuple[int, int, float]] = field(default_factory=list)
    """Laps finished in these steps: car, lap, and seconds behind the first car to finish it."""


class Game:
    def __init__(self, setup: Setup, params: RaceParams | None = None) -> None:
        self.setup = setup
        self.params = params or race_params(setup.track, SEASON)
        seeds = np.array([setup.seed])
        team = team_names().index(setup.team)
        self.mine = np.flatnonzero(self.params.cars.team == team).tolist()
        self.rivals: Rivals = choose_rivals(seeds, self.params)
        starting = self.rivals.starting.copy()
        starting[0, self.mine] = setup.tyres
        self.grid = pace_grid(self.params, seeds)
        self.state: RaceState = start_race(seeds, self.grid, starting, self.params)
        cars = len(self.params.cars.name)
        self.events: list[Event] = []
        self.lap_times: list[list[float]] = [[] for _ in range(cars)]
        self.crossed: list[list[float]] = [[] for _ in range(cars)]
        self.stops: list[Stop] = []
        self.cautions: list[Caution] = []
        self.caution_times: list[list[float]] = []
        self.stints = [[Stint(int(starting[0, c]), 1)] for c in range(cars)]
        self.warned: set[tuple[int, str]] = set()
        self.last: Advanced | None = None

    @property
    def over(self) -> bool:
        return bool(self.state.over[0])

    def advance(self, steps: int, orders: list[Order], pause_on_caution: bool) -> Advanced:
        """Carry out orders from the next step, and run up to `steps` steps.

        It stops on the very step a caution appears, so nothing beyond what the player sees has
        been decided yet.
        """
        out = Advanced(self.state.step)
        laps_before = [len(c) for c in self.crossed]
        for _ in range(steps):
            if self.over:
                break
            status = int(self.state.status[0])
            self._step(orders)
            orders = []
            out.frames.append([round(p, 6) for p in self.state.progress[0].tolist()])
            now = int(self.state.status[0])
            if self.over:
                out.stopped = "finished"
                break
            if now not in (status, GREEN) and pause_on_caution:
                out.stopped = STATUS[now]
                break
            if self._new_compound_warning():
                out.stopped = "compound"
                break
        first = lap_table(self.crossed).min(axis=0)
        for c, times in enumerate(self.crossed):
            for lap in range(laps_before[c] + 1, len(times) + 1):
                out.gaps.append((c, lap, round(times[lap - 1] - float(first[lap]), 2)))
        self.last = out
        return out

    def gaps(self) -> list[list[float]]:
        """Seconds behind the first car to finish each lap, for every car and lap so far."""
        first = lap_table(self.crossed).min(axis=0)
        return [
            [round(t - float(first[lap]), 2) for lap, t in enumerate(times, 1)]
            for times in self.crossed
        ]

    def replay(self, step: int, orders: list[tuple[int, int, int, int]]) -> None:
        """Rebuild a saved race."""
        waiting: dict[int, list[Order]] = {}
        for at, car, pit, mode in orders:
            waiting.setdefault(at, []).append((car, pit, mode))
        while self.state.step < step and not self.over:
            self._step(waiting.get(self.state.step, []))
            self._new_compound_warning()

    def _step(self, orders: list[Order]) -> None:
        before = self.state
        decisions: Decisions = self.rivals.decide(visible(before, self.params))
        decisions.pit[0, self.mine] = NO_CHANGE
        for car, pit, mode in orders:
            if car not in self.mine:
                raise ValueError("a player may only give orders to their own cars")
            if pit != NO_CHANGE:
                decisions.pit[0, car] = pit
            if mode != NO_CHANGE:
                decisions.mode[0, car] = mode
        self.state = advance(before, decisions, self.params)
        self._record(before, self.state)

    def _record(self, before: RaceState, after: RaceState) -> None:
        names = self.params.cars.name

        def note(kind: str, text: str, car: int | None = None) -> None:
            lap = int(after.lap[0].max() if car is None else after.lap[0, car])
            self.events.append(Event(after.step, lap, kind, text, car))

        old, new = int(before.status[0]), int(after.status[0])
        if old != new:
            titles = {GREEN: "Track clear", SAFETY_CAR: "Safety car", VSC: "Virtual safety car"}
            note(STATUS[new], titles[new])
            lap = min(int(after.lap[0].max()), self.params.laps)
            now = after.step * self.params.step_s
            if old != GREEN:
                self.cautions[-1].to_lap = lap
                self.caution_times[-1][1] = now
            if new != GREEN:
                self.cautions.append(Caution(STATUS[new], lap))
                self.caution_times.append([now, np.inf])
        finished = np.isfinite(after.finished_at[0]) & np.isinf(before.finished_at[0])
        for c in np.flatnonzero((after.lap[0] > before.lap[0]) | finished).tolist():
            self.lap_times[c].append(float(after.last_lap_s[0, c]))
            at = after.finished_at[0, c] if finished[c] else after.lap_started[0, c]
            self.crossed[c].append(float(at))
        for c in np.flatnonzero(after.stops[0] > before.stops[0]).tolist():
            lap = int(np.floor(after.progress[0, c] + 0.5))
            self.stints[c][-1].to_lap = lap
            self.stints[c].append(Stint(int(after.compound[0, c]), lap + 1))
            caution = len(self.cautions) - 1 if new != GREEN else None
            self.stops.append(Stop(c, lap, int(after.compound[0, c]), caution))
        out = (before.pit_phase[0] != ON_TRACK) & (after.pit_phase[0] == ON_TRACK)
        for c in np.flatnonzero(out & after.running[0]).tolist():
            tyre = COMPOUNDS[int(after.compound[0, c])].lower()
            place = int(positions(after)[0, c])
            note("pit", f"{names[c]} pits for {tyre}s, rejoins P{place}", c)
        for c in np.flatnonzero(after.retired[0] & ~before.retired[0]).tolist():
            note("retired", f"{names[c]} retires", c)
        if np.isfinite(after.chequered_at[0]) and np.isinf(before.chequered_at[0]):
            winner = int(np.flatnonzero(finished)[after.finished_at[0, finished].argmin()])
            note("finish", f"{names[winner]} wins", winner)

    def _new_compound_warning(self) -> bool:
        """Whether a car has just come within a few laps of breaking the two-compound rule."""
        cars = [c for c in self.mine if (c, "last") not in self.warned]
        cars = [c for c in cars if int(self.state.used[0, c]).bit_count() < 2]
        if not cars:
            return False
        view, fresh = visible(self.state, self.params), False
        for car in cars:
            call = pitwall.pit_call(view, car, self.params)
            level = pitwall.compound_warning(view, car, call.chances)
            if level not in ("urgent", "last") or call.state in ("in_pit", "over"):
                continue
            if (car, level) in self.warned:
                continue
            self.warned |= {(car, level)} | ({(car, "urgent")} if level == "last" else set())
            left = "last chance" if level == "last" else f"{call.chances} chances left"
            text = f"{self.params.cars.name[car]} still needs a second compound: {left}"
            self.events.append(
                Event(self.state.step, int(self.state.lap[0, car]), "warning", text, car)
            )
            fresh = True
        return fresh

    # --- What the player sees ----------------------------------------------------------------

    def view(self) -> dict[str, Any]:
        state, params = self.state, self.params
        seen = visible(state, params)
        order = np.argsort(seen.position[0])
        pace = pitwall.lap_seconds(seen, params)
        leader = float(seen.progress[0, order[0]])
        racing = int(state.status[0]) == GREEN
        paces = self._paces()
        cars, ahead = [], None
        for c in order.tolist():
            running = bool(seen.running[0, c]) or bool(np.isfinite(state.finished_at[0, c]))
            behind = leader - float(seen.progress[0, c])
            # Once cars have finished, what separates them is time and not distance.
            done = bool(np.isfinite(state.finished_at[0, c]))
            gap_leader_s = behind * pace
            if done:
                gap_leader_s = float(state.finished_at[0, c] - state.chequered_at[0])
            on_track = bool(seen.running[0, c]) and not bool(seen.in_pit[0, c])
            gap_s = None
            if ahead is not None and not done:
                gap_s = float(seen.progress[0, ahead] - seen.progress[0, c]) * pace
            cars.append(
                {
                    "car": c,
                    "position": int(seen.position[0, c]),
                    "gap_s": gap_leader_s,
                    "laps_down": int(behind),
                    "interval_s": gap_s,
                    "compound": int(seen.compound[0, c]),
                    "tyre_age": int(seen.tyre_age[0, c]),
                    "stops": int(seen.stops[0, c]),
                    "in_pit": bool(seen.in_pit[0, c]) and running,
                    "out": not running,
                    "dirty_air": racing
                    and on_track
                    and gap_s is not None
                    and gap_s < pitwall.DIRTY_AIR_S,
                    "pace_s": paces[c] if on_track else None,
                    "last_lap_s": round(self.lap_times[c][-1], 3) if self.lap_times[c] else None,
                }
            )
            if running:
                ahead = c
        return {
            "step": state.step,
            "clock_s": seen.clock_s,
            "lap_s": pace,
            "lap": min(int(seen.lap[0].max()), params.laps),
            "status": STATUS[int(state.status[0])],
            "over": self.over,
            "cars": cars,
            "mine": [self._my_car(seen, c) for c in self.mine],
            "cautions": [vars(c) for c in self.cautions],
            "events": [vars(e) for e in self.events[-40:]],
        }

    def _paces(self) -> list[float | None]:
        """Recent pace from laps run at racing speed: green throughout, and no start or stop."""
        normal = []
        for c, crossed in enumerate(self.crossed):
            stopped = max((s.lap for s in self.stops if s.car == c), default=0)
            row = []
            for lap, end in enumerate(crossed, 1):
                start = crossed[lap - 2] if lap > 1 else 0.0
                slowed = any(a < end and b > start for a, b in self.caution_times)
                row.append(lap > max(1, stopped + 1) and not slowed)
            normal.append(row)
        return pitwall.recent_pace(self.lap_times, normal)

    def _places(self) -> list[list[int]]:
        """Each car's place on the grid and at the end of every lap it finished."""
        table = lap_table(self.crossed)
        return [
            [int(self.grid[0, c]), *(place(table, c, lap) for lap in range(1, len(times) + 1))]
            for c, times in enumerate(self.crossed)
        ]

    def _my_car(self, seen: Any, car: int) -> dict[str, Any]:  # noqa: ANN401
        params = self.params
        mate = next(c for c in self.mine if c != car)
        call = pitwall.pit_call(seen, car, params)
        wear_s, wear_error_s = pitwall.tyre_estimate(seen, car, params)
        active = call.state in ("open", "missed")
        return {
            "car": car,
            "mode": int(seen.mode[0, car]),
            "order": int(seen.order[0, car]),
            "used": [c for c in range(3) if int(seen.used[0, car]) & (1 << c)],
            "pit": vars(call),
            "rejoin": vars(pitwall.rejoin(seen, car, params)) if active else None,
            "queue_s": pitwall.queue_seconds(seen, car, mate, params) if active else 0.0,
            "wear_s": wear_s,
            "wear_error_s": wear_error_s,
            "compound_rule": pitwall.compound_warning(seen, car, call.chances),
            "lap_times": [round(t, 3) for t in self.lap_times[car][-6:]],
        }

    def results(self) -> dict[str, Any]:
        result, state = classify(self.state), self.state
        winner = float(result.time_s[0][result.position[0] == 1][0])
        rows = []
        for c in np.argsort(result.position[0]).tolist():
            end = int(result.laps[0, c])
            stints = [vars(s) | {"to_lap": s.to_lap or end} for s in self.stints[c]]
            finished = bool(result.classified[0, c])
            rows.append(
                {
                    "car": c,
                    "position": int(result.position[0, c]) if finished else None,
                    "grid": int(self.grid[0, c]),
                    "laps": int(result.laps[0, c]),
                    "gap_s": float(result.time_s[0, c]) - winner if finished else None,
                    "retired": bool(result.retired[0, c]),
                    "disqualified": bool(result.disqualified[0, c]),
                    "stops": int(state.stops[0, c]),
                    "stints": stints,
                    "best_lap_s": round(min(self.lap_times[c]), 3) if self.lap_times[c] else None,
                }
            )
        story = Story(
            names=self.params.cars.name,
            mine=self.mine,
            grid=self.grid[0].tolist(),
            crossed=self.crossed,
            stops=self.stops,
            cautions=self.cautions,
            retired=np.flatnonzero(result.retired[0]).tolist(),
            disqualified=np.flatnonzero(result.disqualified[0]).tolist(),
            winner=int(np.flatnonzero(result.position[0] == 1)[0]),
        )
        return {
            "rows": rows,
            "events": [vars(e) for e in self.events],
            "moments": [_shown(m) for m in key_moments(story)],
            "gaps": self.gaps(),
            "places": self._places(),
            "cautions": [vars(c) for c in self.cautions],
        }


def _shown(moment: Moment) -> dict[str, Any]:
    return {k: v for k, v in vars(moment).items() if k != "weight"}
