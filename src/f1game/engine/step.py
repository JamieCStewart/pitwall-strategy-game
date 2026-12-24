"""Advance a race by one small step of time (SPEC 6.2)."""

from dataclasses import replace

import numpy as np

from f1game.engine import rng
from f1game.engine.params import (
    GREEN,
    SAFETY_CAR,
    VSC,
    Bools,
    Floats,
    Ints,
    RaceParams,
)
from f1game.engine.state import (
    CANCEL,
    IN_BOX,
    NO_CHANGE,
    ON_TRACK,
    TO_BOX,
    TO_EXIT,
    Decisions,
    RaceState,
    draw_lap,
)


def advance(state: RaceState, decisions: Decisions, params: RaceParams) -> RaceState:
    """The race one step later. Nothing passed in is changed."""
    state = _apply(state, decisions)
    state = _update_status(state, params)
    state = replace(state, retired=state.retired | (state.running & _reached_retirement(state)))

    clean, actual = lap_times(state, params)
    moved = state.progress + np.where(state.running, params.step_s / actual, 0.0)
    state, moved = _pit_lane(state, moved, actual, params)
    state, moved = _pass_and_follow(state, moved, clean, actual, params)
    return _cross_line(state, moved, params)


def _reached_retirement(state: RaceState) -> Bools:
    return np.asarray(state.progress >= state.retire_at)


def _apply(state: RaceState, decisions: Decisions) -> RaceState:
    order = np.where(decisions.pit >= 0, decisions.pit, state.order)
    order = np.where(decisions.pit == CANCEL, NO_CHANGE, order)
    # A car already in the pit lane keeps the tyres it was going to get.
    order = np.where(state.pit_phase == ON_TRACK, order, state.order)
    mode = np.where(decisions.mode >= 0, decisions.mode, state.mode)
    return replace(state, order=order, mode=mode)


# --- Track status ----------------------------------------------------------------------------


def caution_start(seed: Ints, lap: int, kind: int, params: RaceParams) -> Floats:
    """When, by the race clock, a caution of this kind begins during a nominal lap, or infinity.

    It depends on the seed and the clock alone, so nothing any car does can move it.
    """
    cautions, which = params.cautions, kind - SAFETY_CAR
    chance = (cautions.lap_1_chance if lap == 0 else cautions.chance_per_lap)[which]
    happens = rng.uniform(seed, rng.CAUTION + which, lap, 0) < chance
    at = (lap + rng.uniform(seed, rng.CAUTION_AT + which, lap, 0)) * params.nominal_lap_s
    return np.where(happens, at, np.inf)


def _update_status(state: RaceState, params: RaceParams) -> RaceState:
    clock = state.step * params.step_s
    status, until = state.status.copy(), state.status_until.copy()
    caution_at = state.caution_at
    # A caution's odds are per lap, so time is cut into nominal laps and each has its own draw.
    lap = int(clock // params.nominal_lap_s)
    if state.step == 0 or lap != int((clock - params.step_s) // params.nominal_lap_s):
        kinds = [caution_start(state.seed, lap, kind, params) for kind in (SAFETY_CAR, VSC)]
        caution_at = np.stack(kinds, axis=1)

    leader = np.where(state.running, state.progress, -np.inf).max(axis=1)
    leader = np.where(np.isinf(leader), 0.0, leader)
    sc_lap = params.base_lap_s * params.cautions.lap_time_ratio[0]
    # The race restarts at the line, at whichever crossing is nearest the drawn length.
    just_crossed = (leader % 1) * sc_lap <= params.step_s
    ends = (status == VSC) & (clock >= until)
    ends |= (status == SAFETY_CAR) & just_crossed & (clock >= until - sc_lap / 2)
    ends |= (status == SAFETY_CAR) & (clock >= until + sc_lap)
    status[ends] = GREEN

    begins = caution_at < clock + params.step_s
    if begins.any():
        caution_at = np.where(begins, np.inf, caution_at)
        for kind in (VSC, SAFETY_CAR):  # a safety car takes over from a VSC
            which = kind - SAFETY_CAR
            now = begins[:, which] & np.isinf(state.chequered_at)
            now &= (status == GREEN) | ((status == VSC) & (kind == SAFETY_CAR))
            roll = rng.uniform(state.seed, rng.CAUTION_LENGTH + which, lap, 0)
            length = params.cautions.seconds[which].draw(roll)
            status = np.where(now, kind, status)
            until = np.where(now, clock + length, until)
    return replace(state, status=status, status_until=until, caution_at=caution_at)


# --- Pace ------------------------------------------------------------------------------------


def tyre_loss(compound: Ints, wear: Floats, race_wear: Floats, params: RaceParams) -> Floats:
    """Seconds per lap against a new medium. The fits use wear at the start of a lap, which is
    half a lap less than the average over it.

    The day's wear factor scales the fitted slope alone. The cliff is assumed, so there is no
    evidence that it moves.
    """
    tyres = params.tyres
    worn = wear - 0.5
    beyond = np.maximum(worn - tyres.cliff_age[compound], 0)
    return np.asarray(
        tyres.offset_s[compound]
        + tyres.wear_s_per_lap[compound] * race_wear[:, None] * worn
        + tyres.cliff_s_per_lap[compound] * beyond
    )


def lap_times(state: RaceState, params: RaceParams) -> tuple[Floats, Floats]:
    """Each car's current pace, as seconds for a whole lap: on a clear track without luck, and
    as it really is now."""
    level = params.base_lap_s * (1 + (params.cars.pace_pct + state.race_day_pct) / 100)
    fuel = params.fuel_s * np.clip(1 - (state.progress - 0.5) / params.laps, 0, None)
    clean = level + fuel + tyre_loss(state.compound, state.tyre_wear, state.race_wear, params)
    clean = clean + params.modes.lap_time_s[state.mode]

    slow = state.slow_roll < params.variation.slow_chance * params.modes.slow_chance[state.mode]
    luck = 1 + (state.lap_noise_pct + slow * state.slow_pct) / 100
    actual = np.where(state.lap == 1, state.lap_1_s, clean * luck)

    status = state.status[:, None]
    if (state.status != GREEN).any():
        queue, delta = params.cautions.lap_time_ratio
        first = _first_on_track(state)
        ratio = np.where(status == GREEN, 1.0, delta)
        # The leader drives behind the safety car; the rest catch up at the delta time.
        ratio = np.where((status == SAFETY_CAR) & first, queue, ratio)
        # Everyone drives to the same target time, whatever their car or tyres.
        actual = np.where(status == GREEN, actual, params.nominal_lap_s * ratio)
    return clean, actual


def _first_on_track(state: RaceState) -> Bools:
    racing = state.running & (state.pit_phase == ON_TRACK)
    progress = np.where(racing, state.progress, -np.inf)
    return np.asarray(racing & (progress == progress.max(axis=1, keepdims=True)))


# --- Pit lane --------------------------------------------------------------------------------


def _pit_lane(
    state: RaceState, moved: Floats, actual: Floats, params: RaceParams
) -> tuple[RaceState, Floats]:
    pit = params.pit
    gate = state.lap - 1 + pit.entry_fraction
    enters = (
        state.running
        & (state.pit_phase == ON_TRACK)
        & (state.order >= 0)
        & (state.lap < params.laps)
        & (state.progress < gate)
        & (moved >= gate)
    )
    inside = state.running & (state.pit_phase != ON_TRACK)
    if not (enters.any() or inside.any()):
        return state, moved

    race, car = np.nonzero(enters | inside)
    path = 1 + pit.exit_fraction - pit.entry_fraction
    entering = enters[race, car]
    pace = actual[race, car]
    at, left = state.progress[race, car], np.full(len(race), params.step_s)
    phase, speed = state.pit_phase[race, car], state.pit_speed[race, car]
    wait = state.pit_wait[race, car]

    # Come in.
    left = np.where(entering, left - (gate[race, car] - at) * pace, left)
    at = np.where(entering, gate[race, car], at)
    loss = pit.loss_s * pit.caution_ratio[state.status[race]]
    speed = np.where(entering, path / (path * pace + loss - pit.typical_stop_s), speed)
    phase = np.where(entering, TO_BOX, phase)
    in_lap = np.floor(at + 1 - pit.entry_fraction + 1e-9)

    # Drive to the box, and queue if a team-mate is in it.
    at, left = _drive(at, in_lap - 1 + pit.entry_fraction + path / 2, speed, left, phase == TO_BOX)
    ready = (phase == TO_BOX) & (left > 0)
    if ready.any():
        teams = params.cars.team[car] + race * (params.cars.team.max() + 1)
        ready &= ~np.isin(teams, teams[phase == IN_BOX])
        first = np.lexsort((-left, -state.progress[race, car], ~ready))
        served = np.zeros(len(race), dtype=bool)
        served[first[np.unique(teams[first], return_index=True)[1]]] = True
        served &= ready
        wait[served] = _stop_times(state, race[served], car[served], params)
        phase = np.where(served, IN_BOX, phase)

    # Change tyres.
    working = phase == IN_BOX
    work = np.where(working, np.minimum(left, wait), 0.0)
    wait, left = wait - work, left - work
    done = working & (wait <= 0)
    phase = np.where(done, TO_EXIT, phase)
    compound, used, stops = state.compound.copy(), state.used.copy(), state.stops.copy()
    age, wear, order = state.tyre_age.copy(), state.tyre_wear.copy(), state.order.copy()
    fitted = (race[done], car[done])
    compound[fitted] = state.order[fitted]
    used[fitted] |= 1 << compound[fitted]
    stops[fitted] += 1
    age[fitted] = wear[fitted] = 0.0
    order[fitted] = NO_CHANGE

    # Drive out, and rejoin.
    leave = in_lap + pit.exit_fraction
    at, left = _drive(at, leave, speed, left, phase == TO_EXIT)
    out = (phase == TO_EXIT) & (at >= leave - 1e-12)
    phase = np.where(out, ON_TRACK, phase)
    at = np.where(out, at + left / pace, at)

    moved = moved.copy()
    moved[race, car] = at
    all_phase, all_speed, all_wait = (
        state.pit_phase.copy(),
        state.pit_speed.copy(),
        state.pit_wait.copy(),
    )
    all_phase[race, car], all_speed[race, car], all_wait[race, car] = phase, speed, wait
    state = replace(
        state,
        pit_phase=all_phase,
        pit_speed=all_speed,
        pit_wait=all_wait,
        compound=compound,
        used=used,
        stops=stops,
        tyre_age=age,
        tyre_wear=wear,
        order=order,
    )
    return state, moved


def _drive(
    at: Floats, target: Floats, speed: Floats, left: Floats, going: Bools
) -> tuple[Floats, Floats]:
    """Move towards a point for as long as the step allows; return the time left over."""
    travel = np.where(going, np.minimum(left, np.maximum(target - at, 0) / speed), 0.0)
    return at + travel * speed, left - travel


def _stop_times(state: RaceState, race: Ints, car: Ints, params: RaceParams) -> Floats:
    pit, seed, number = params.pit, state.seed[race], state.stops[race, car]
    slow = rng.uniform(seed, rng.SLOW_STOP, number, car) < pit.slow_chance
    return np.where(
        slow,
        pit.slow_stop_s.draw(rng.uniform(seed, rng.SLOW_STOP_TIME, number, car)),
        pit.stop_s.draw(rng.uniform(seed, rng.STOP_TIME, number, car)),
    )


# --- Passing and following -------------------------------------------------------------------


def _pass_and_follow(
    state: RaceState, moved: Floats, clean: Floats, actual: Floats, params: RaceParams
) -> tuple[RaceState, Floats]:
    follow = params.following
    racing = state.running & (state.pit_phase == ON_TRACK)
    order = np.where(racing, -state.progress, np.inf).argsort(axis=1)

    races, cars = order.shape
    flat = order + np.arange(races)[:, None] * cars  # quicker than take_along_axis

    def ordered(values: Floats) -> Floats:
        return np.asarray(values.take(flat))

    def shifted(values: Floats, fill: float) -> Floats:
        """The value for the car one place ahead."""
        out = np.full_like(values, fill)
        out[:, 1:] = values[:, :-1]
        return out

    on = racing.take(flat)
    after_lap_1 = state.lap.take(flat) > 1
    was, now, pace = ordered(state.progress), ordered(moved), ordered(actual)
    left, rate = ordered(state.pass_left_s), ordered(state.pass_rate)

    typical = ordered(clean)
    # Each car gets one chance a lap to pass, at a random point round it.
    at = ordered(state.pass_at)
    due = on & (was < at) & (now >= at) & (state.status == GREEN)[:, None]
    due &= after_lap_1 & (left <= 0) & (shifted(left, 1.0) <= 0)
    if due.any():
        gap = (shifted(was, np.inf) - was) * pace
        with np.errstate(invalid="ignore", over="ignore"):
            score = follow.pass_intercept + follow.pass_slope * (shifted(typical, 0.0) - typical)
            score = score + follow.pass_gap_slope * (ordered(state.line_gap_s) - 1)
            chance = 1 / (1 + np.exp(-score))
        due &= (gap <= follow.pass_gap_s) & (ordered(state.pass_roll) < chance)
        due[:, 1:] &= ~due[:, :-1]  # a car cannot pass one that is itself passing
        if due.any():
            # Over the move, one gains and the other loses half the time needed to swap.
            swing = (gap + follow.min_gap_s) / 2 / follow.pass_s
            passed = np.zeros_like(due)
            passed[:, :-1] = due[:, 1:]
            left = np.where(due | passed, follow.pass_s, left)
            rate = np.where(due, swing, rate)
            victim = np.zeros_like(rate)
            victim[:, :-1] = -swing[:, 1:]
            rate = np.where(passed, victim, rate)

    moving = on & (left > 0)
    now = now + np.where(moving, rate * params.step_s / pace, 0.0)
    left = np.where(moving, np.maximum(left - params.step_s, 0), 0.0)

    # Everyone else stops closing in at the gap they like to keep, and matches the car ahead. A car
    # that finds itself nearer drops back gradually. Lap 1 is a free-for-all.
    held = on & ~moving & after_lap_1
    queueing = (state.status == SAFETY_CAR)[:, None]
    quicker = np.maximum(shifted(typical, 0.0) - typical, 0)  # a quicker car presses closer
    liked = ordered(state.settle_s) - follow.press_s * quicker
    liked = np.where(queueing, follow.queue_gap_s, liked)
    with np.errstate(invalid="ignore"):
        apart = (shifted(was, np.inf) - was) * params.base_lap_s
    apart = np.where(held, np.fmin(liked, apart + follow.settle_rate * params.step_s), 0.0)
    apart = np.where(held, np.maximum(apart, follow.min_gap_s), 0.0)
    apart[:, 0] = 0.0
    behind = apart.cumsum(axis=1) / params.base_lap_s
    limit = np.minimum.accumulate(np.where(held, now + behind, np.inf), axis=1) - behind
    slowest = was + 0.5 * (now - was)  # ease off, never stop or reverse
    now = np.where(held & (limit < now), np.maximum(limit, slowest), now)

    def restored(values: Floats) -> Floats:
        out = np.empty_like(values)
        out.reshape(-1)[flat] = values
        return out

    return replace(state, pass_left_s=restored(left), pass_rate=restored(rate)), restored(now)


# --- Laps ------------------------------------------------------------------------------------


def _cross_line(state: RaceState, moved: Floats, params: RaceParams) -> RaceState:
    clock = state.step * params.step_s
    step = moved - state.progress
    crossed = state.running & (moved >= state.lap)
    age, wear = state.tyre_age + step, state.tyre_wear + step * params.modes.tyre_wear[state.mode]
    # Tyres fitted during this step start from zero.
    fresh = (state.tyre_age == 0) & (state.stops > 0)
    age, wear = np.where(fresh, 1e-9, age), np.where(fresh, 1e-9, wear)
    state = replace(state, step=state.step + 1, progress=moved, tyre_age=age, tyre_wear=wear)
    if not crossed.any():
        return state

    with np.errstate(divide="ignore", invalid="ignore"):
        at = clock + params.step_s * (state.lap - (moved - step)) / step
    winner = np.where(crossed & (state.lap == params.laps), at, np.inf).min(axis=1)
    chequered = np.minimum(state.chequered_at, winner)
    done = crossed & ((state.lap == params.laps) | (at >= chequered[:, None]))
    goes_on = crossed & ~done

    lap = np.where(goes_on, state.lap + 1, state.lap)
    luck = [
        state.lap_noise_pct.copy(),
        state.slow_roll.copy(),
        state.slow_pct.copy(),
        state.retire_at.copy(),
        state.pass_at.copy(),
        state.pass_roll.copy(),
        state.settle_s.copy(),
    ]
    race, car = np.nonzero(goes_on)
    for kept, new in zip(
        luck, draw_lap(state.seed[race], lap[race, car], car, params), strict=True
    ):
        kept[race, car] = new
    started = np.where(crossed, at, state.lap_started)
    # How long after the car ahead, on the same lap, each car crossed the line.
    line_gap = state.line_gap_s.copy()
    behind = at[race, car, None] - started[race]
    behind = np.where((lap[race] == lap[race, car, None]) & (behind > 0), behind, np.inf)
    line_gap[race, car] = behind.min(axis=1, initial=np.inf)
    return replace(
        state,
        chequered_at=chequered,
        progress=np.where(done, state.lap, moved),
        lap=lap,
        last_lap_s=np.where(crossed, at - state.lap_started, state.last_lap_s),
        lap_started=started,
        line_gap_s=line_gap,
        finished_at=np.where(done, at, state.finished_at),
        lap_noise_pct=luck[0],
        slow_roll=luck[1],
        slow_pct=luck[2],
        retire_at=luck[3],
        pass_at=luck[4],
        pass_roll=luck[5],
        settle_s=luck[6],
    )
