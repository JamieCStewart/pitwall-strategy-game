"""What a pit wall could work out: when a car can stop, where it would rejoin, and the tyre rule.

Everything comes from what is visible and from the fitted parameters. Nothing here may use a hidden
value or a future event.
"""

from dataclasses import dataclass

import numpy as np

from f1game.engine import Visible, next_stop_lap
from f1game.engine.params import GREEN, RaceParams

WARN_LAPS, URGENT_LAPS = 15, 5
DIRTY_AIR_S = 2.0
PACE_LAPS = 4
"""Recent pace is the average of up to this many laps."""


@dataclass(frozen=True)
class PitCall:
    """What happens to a car if it is ordered in now."""

    state: str
    """open: it stops at the end of this lap. missed: it has passed the entry, so the next lap.
    in_pit, over: no order can be carried out."""
    lap: int
    laps_to_entry: float
    seconds_to_entry: float
    chances: int
    """Laps still left at whose end the car could stop, this one included."""


@dataclass(frozen=True)
class Rejoin:
    position: int
    ahead: int | None
    gap_ahead_s: float | None
    behind: int | None
    gap_behind_s: float | None
    loss_s: float
    loss_laps: float
    """The same loss as a share of a lap, which is how far back the car would drop."""
    traffic: bool
    """Whether it would come out close enough to the car ahead to lose time."""


def lap_seconds(view: Visible, params: RaceParams) -> float:
    """How long a lap takes at the moment."""
    status = int(view.status[0])
    ratio = 1.0 if status == GREEN else float(params.cautions.lap_time_ratio[1])
    return params.nominal_lap_s * ratio


def last_lap(view: Visible, car: int, params: RaceParams) -> int:
    """The lap this car will finish on. A lapped car stops racing when the winner finishes."""
    leader = float(view.progress[0][view.position[0] == 1][0])
    return params.laps - max(0, int(leader - view.progress[0, car]))


def pit_call(view: Visible, car: int, params: RaceParams) -> PitCall:
    lap, progress = int(view.lap[0, car]), float(view.progress[0, car])
    stops_on = int(next_stop_lap(view, params)[0, car])
    # A car cannot stop at the end of its last lap.
    chances = max(0, last_lap(view, car, params) - stops_on)
    entry = stops_on - 1 + params.pit.entry_fraction
    left = entry - progress
    if not view.running[0, car]:
        state, chances = "over", 0
    elif view.in_pit[0, car]:
        state = "in_pit"
    elif stops_on >= params.laps:
        state = "over"
    else:
        state = "open" if stops_on == lap else "missed"
    return PitCall(state, stops_on, left, left * lap_seconds(view, params), chances)


def rejoin(view: Visible, car: int, params: RaceParams) -> Rejoin:
    """Where a car would come out if it stopped now, with a normal stop and everyone else as is."""
    pace = lap_seconds(view, params)
    loss = params.pit.loss_s * float(params.pit.caution_ratio[int(view.status[0])])
    gap = (view.progress[0] - view.progress[0, car]) * pace + loss
    others = view.running[0] & (np.arange(len(gap)) != car)
    ahead, behind = np.flatnonzero(others & (gap > 0)), np.flatnonzero(others & (gap <= 0))
    front = int(ahead[gap[ahead].argmin()]) if len(ahead) else None
    back = int(behind[gap[behind].argmax()]) if len(behind) else None
    return Rejoin(
        position=len(ahead) + 1,
        ahead=front,
        gap_ahead_s=None if front is None else float(gap[front]),
        behind=back,
        gap_behind_s=None if back is None else float(-gap[back]),
        loss_s=loss,
        loss_laps=loss / pace,
        traffic=front is not None and float(gap[front]) < DIRTY_AIR_S,
    )


def recent_pace(lap_times: list[list[float]], normal: list[list[bool]]) -> list[float | None]:
    """Each car's recent pace: seconds a lap against the middle of the field on the same laps.

    Only laps that are `normal` count, and only those since the car's last stop, so that old tyres
    say nothing about new ones. A lap counts once half the field has finished it: before that, the
    middle of the field would be the middle of the leaders. None until there are two such laps.
    """
    longest = max((len(times) for times in lap_times), default=0)
    middle: dict[int, float] = {}
    for lap in range(max(0, longest - 2 * PACE_LAPS), longest):
        if 2 * sum(len(times) > lap for times in lap_times) < len(lap_times):
            continue
        field = [
            t[lap] for t, ok in zip(lap_times, normal, strict=True) if len(t) > lap and ok[lap]
        ]
        if len(field) >= 5:
            middle[lap] = float(np.median(field))
    out: list[float | None] = []
    for times, ok in zip(lap_times, normal, strict=True):
        off = [times[lap] - m for lap, m in middle.items() if len(times) > lap and ok[lap]]
        out.append(float(np.mean(off[-PACE_LAPS:])) if len(off) >= 2 else None)
    return out


def queue_seconds(view: Visible, car: int, mate: int, params: RaceParams) -> float:
    """How long a car would wait for its team-mate if both stopped on the same lap."""
    gap = float(view.progress[0, mate] - view.progress[0, car]) * lap_seconds(view, params)
    if gap < 0 or not view.running[0, mate]:
        return 0.0
    return max(0.0, params.pit.typical_stop_s - gap)


def tyre_estimate(view: Visible, car: int, params: RaceParams) -> tuple[float, float]:
    """Seconds a lap lost to wear, as expected before the race, and how far off that may be.

    Today's true wear is hidden. A player has to notice from lap times when it is not as expected.
    """
    tyres, compound, age = params.tyres, view.compound[0, car], float(view.tyre_age[0, car])
    worn = float(tyres.wear_s_per_lap[compound]) * age
    cliff = float(tyres.cliff_s_per_lap[compound]) * max(0.0, age - tyres.cliff_age[compound])
    return worn + cliff, worn * tyres.race_spread + cliff / 2


def compound_warning(view: Visible, car: int, chances: int) -> str:
    """How pressing the two-compound rule is: met, planned, note, warn, urgent, last or broken."""
    used, order = int(view.used[0, car]), int(view.order[0, car])
    if used.bit_count() >= 2:
        return "met"
    if order >= 0 and not used & (1 << order):
        return "planned"
    if chances <= 1:
        return "last" if chances else "broken"
    return "urgent" if chances <= URGENT_LAPS else "warn" if chances <= WARN_LAPS else "note"
