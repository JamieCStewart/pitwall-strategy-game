"""The moments that decided a race, worked out from what happened in it (SPEC 8.1).

Each comes from lap times, stops and cautions, so none claims more than those show. Only the winner
and the player's cars are covered.
"""

from dataclasses import dataclass

import numpy as np

from f1game.engine.params import COMPOUNDS, Floats

MOST = 8
CLOSE_S, NEARBY_LAPS = 5.0, 8
"""Two cars fight over a stop if this close beforehand, and if they stop this near each other."""


@dataclass(frozen=True)
class Stop:
    car: int
    lap: int
    """The lap it finished in the pits."""
    compound: int
    caution: int | None
    """Which caution it was made under, if any."""


@dataclass
class Caution:
    kind: str
    from_lap: int
    to_lap: int | None = None


@dataclass(frozen=True)
class Moment:
    lap: int
    kind: str
    text: str
    car: int | None
    weight: float


@dataclass(frozen=True)
class Story:
    """Everything the moments are worked out from."""

    names: tuple[str, ...]
    mine: list[int]
    grid: list[int]
    crossed: list[list[float]]
    """When each car finished each lap, in race seconds."""
    stops: list[Stop]
    cautions: list[Caution]
    retired: list[int]
    disqualified: list[int]
    winner: int


def lap_table(crossed: list[list[float]]) -> Floats:
    """When each car finished each lap, indexed [car, lap]. Lap 0 is the start; inf if never."""
    laps = max((len(c) for c in crossed), default=0)
    table = np.full((len(crossed), laps + 1), np.inf)
    table[:, 0] = 0
    for car, times in enumerate(crossed):
        table[car, 1 : len(times) + 1] = times
    return table


def listed(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def place(table: Floats, car: int, lap: int) -> int:
    return int((table[:, lap] < table[car, lap]).sum()) + 1


def key_moments(story: Story) -> list[Moment]:
    table = lap_table(story.crossed)
    lead, told = _lead(story, table)
    found = [lead, *_cautions(story, table)]
    for car in story.mine:
        found += _start(story, table, car) + _stops(story, table, car)
        found += _passes(story, table, car, told)
        if car in story.retired:
            lap = len(story.crossed[car]) + 1
            found.append(Moment(lap, "retired", f"{story.names[car]} retires", car, 20))
        if car in story.disqualified:
            text = f"{story.names[car]} is disqualified for using only one compound"
            found.append(Moment(table.shape[1] - 1, "warning", text, car, 20))
    best = sorted(found, key=lambda m: -m.weight)[:MOST]
    return sorted(best, key=lambda m: m.lap)


def _stopped(story: Story, car: int, first: int, last: int) -> bool:
    return any(s.car == car and first <= s.lap <= last for s in story.stops)


def _lead(story: Story, table: Floats) -> tuple[Moment, set[int]]:
    """How the race was won, and the two cars involved if it was by a pass on track."""
    name, winner = story.names, story.winner
    leaders = table[:, 1:].argmin(axis=0)
    others = np.flatnonzero(leaders != winner)
    if len(others) == 0:
        return Moment(1, "lead", f"{name[winner]} leads every lap", winner, 10), set()
    lap = int(others[-1]) + 1  # the last lap that somebody else led
    before = int(leaders[lap - 1])
    if lap == len(leaders):
        text = f"{name[winner]} inherits the win from {name[before]}"
        return Moment(lap, "lead", text, winner, 10), set()
    how, told = f"getting past {name[before]} on track", {winner, before}
    if before in story.retired and len(story.crossed[before]) <= lap + 1:
        how, told = f"as {name[before]} retires", set()
    elif _stopped(story, before, lap, lap + 1):
        how, told = f"as {name[before]} stops", set()
    text = f"{name[winner]} takes the lead for good, {how}"
    return Moment(lap + 1, "lead", text, winner, 10), told


def _cautions(story: Story, table: Floats) -> list[Moment]:
    out = []
    last = table.shape[1] - 1
    for i, caution in enumerate(story.cautions):
        title = {"safety_car": "Safety car", "vsc": "Virtual safety car"}[caution.kind]
        took = {s.car for s in story.stops if s.caution == i}
        if not took:
            continue
        words = [f"{title}: {len(took)} car{'s' if len(took) > 1 else ''} stopped cheaply."]
        before = max(caution.from_lap - 1, 0)
        after = min((caution.to_lap or last) + 1, last)
        for car in story.mine:
            if len(story.crossed[car]) < after:
                continue
            did = "stopped" if car in took else "stayed out"
            was = place(table, car, before) if before else story.grid[car]
            now = place(table, car, after)
            moved = f"P{was} to P{now}" if was != now else f"still P{now}"
            words.append(f"{story.names[car]} {did}: {moved}.")
        out.append(Moment(caution.from_lap, caution.kind, " ".join(words), None, 8 + len(took) / 4))
    return out


def _start(story: Story, table: Floats, car: int) -> list[Moment]:
    if not story.crossed[car]:
        return []
    gained = story.grid[car] - place(table, car, 1)
    if abs(gained) < 2:
        return []
    verb = "gains" if gained > 0 else "loses"
    text = f"{story.names[car]} {verb} {abs(gained)} places on the first lap"
    return [Moment(1, "gain" if gained > 0 else "loss", text, car, abs(gained))]


def _stops(story: Story, table: Floats, car: int) -> list[Moment]:
    """Places that changed hands because two cars stopped at different times."""
    out = []
    mine = [s for s in story.stops if s.car == car]
    last = table.shape[1] - 1
    for n, stop in enumerate(mine):
        won: dict[str, list[str]] = {}
        for rival in range(len(story.names)):
            theirs = [s for s in story.stops if s.car == rival]
            if rival == car or len(theirs) <= n:
                continue
            other = theirs[n]
            first, end = min(stop.lap, other.lap) - 1, max(stop.lap, other.lap) + 2
            if abs(stop.lap - other.lap) > NEARBY_LAPS or first < 1 or end > last:
                continue
            if stop.caution is not None or other.caution is not None:
                continue  # told with the caution
            before = table[rival, first] - table[car, first]
            after = table[rival, end] - table[car, end]
            if not np.isfinite(after) or abs(before) > CLOSE_S or before * after >= 0:
                continue
            if after > 0:
                how = "undercuts" if stop.lap < other.lap else "stays out longer and jumps"
                how = "beats" if stop.lap == other.lap else how
            else:
                how = "is undercut by" if other.lap < stop.lap else "loses out to the later stop of"
                how = "is beaten by" if stop.lap == other.lap else how
            won.setdefault(how, []).append(story.names[rival])
        tyre = COMPOUNDS[stop.compound].lower()
        for how, rivals in won.items():
            good = how in ("undercuts", "stays out longer and jumps", "beats")
            text = f"{story.names[car]} stops for {tyre}s and {how} {listed(rivals)}"
            out.append(Moment(stop.lap, "gain" if good else "loss", text, car, 4 + len(rivals)))
    return out


def _passes(story: Story, table: Floats, car: int, told: set[int]) -> list[Moment]:
    """Places won or lost for good on track, gathered by stint, unless already `told`."""
    groups: dict[tuple[int, bool], list[tuple[int, int]]] = {}
    own = [s for s in story.stops if s.car == car]
    end = len(story.crossed[car])
    for rival in range(len(story.names)):
        if rival == car or rival in story.retired:
            continue
        laps = min(end, len(story.crossed[rival]))
        ahead = table[rival, 1 : laps + 1] < table[car, 1 : laps + 1]
        changes = np.flatnonzero(ahead[1:] != ahead[:-1])
        if len(changes) == 0:
            continue
        lap = int(changes[-1]) + 2  # the first lap finished in the final order
        near = (lap - 2, lap + 1)
        if _stopped(story, car, *near) or _stopped(story, rival, *near):
            continue
        stint = sum(s.lap < lap for s in own)
        groups.setdefault((stint, bool(ahead[-1])), []).append((lap, rival))
    out = []
    for (stint, lost), passes in groups.items():
        if len(passes) == 1 and {car, passes[0][1]} == told:
            continue
        passes.sort()
        lap = passes[0][0]
        age = passes[-1][0] - (own[stint - 1].lap if stint else 0)
        rivals = listed([story.names[r] for _, r in passes])
        verb = "is passed by" if lost else "passes"
        until = f" by lap {passes[-1][0]}" if passes[-1][0] > lap else ""
        text = f"{story.names[car]} {verb} {rivals}{until}, on tyres {age} laps old"
        late = 1.5 if lap > end - 10 else 1.0
        out.append(Moment(lap, "loss" if lost else "gain", text, car, late * (1 + len(passes))))
    return out
