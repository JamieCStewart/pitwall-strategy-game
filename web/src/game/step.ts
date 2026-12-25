// Advance a race by one small step of time (SPEC 6.2). As src/f1game/engine/step.py, for one race.
// Change the two together: engine.test.ts replays races recorded from the Python.
import type { Params } from "./data";
import * as rng from "./rng";
import {
  CANCEL, type Car, draw, drawLap, GREEN, IN_BOX, NO_CHANGE, nominalLap, ON_TRACK, running, SAFETY_CAR,
  type State, TO_BOX, TO_EXIT, VSC,
} from "./state";

/** Orders for one car: a compound, NO_CHANGE or CANCEL, and a pace mode or NO_CHANGE. */
export interface Decision {
  pit: number;
  mode: number;
}

/** The race one step later. Nothing passed in is changed. */
export function advance(before: State, decisions: readonly Decision[], params: Params): State {
  const state: State = { ...before, caution_at: [...before.caution_at], cars: before.cars.map((c) => ({ ...c })) };
  applyOrders(state, decisions);
  updateStatus(state, params);
  for (const c of state.cars) if (running(c) && c.progress >= c.retire_at) c.retired = true;

  const { clean, actual } = lapTimes(state, params);
  const moved = state.cars.map((c, i) => c.progress + (running(c) ? params.step_s / actual[i]! : 0));
  pitLane(state, moved, actual, params);
  passAndFollow(state, moved, clean, actual, params);
  crossLine(state, moved, params);
  return state;
}

function applyOrders(state: State, decisions: readonly Decision[]) {
  state.cars.forEach((c, i) => {
    const { pit, mode } = decisions[i]!;
    // A car already in the pit lane keeps the tyres it was going to get.
    if (c.pit_phase === ON_TRACK) {
      if (pit >= 0) c.order = pit;
      else if (pit === CANCEL) c.order = NO_CHANGE;
    }
    if (mode >= 0) c.mode = mode;
  });
}

// --- Track status -----------------------------------------------------------------------------

/** When a caution of this kind (0 safety car, 1 VSC) begins during a nominal lap, or infinity. */
function cautionStart(seed: number, lap: number, which: number, params: Params): number {
  const { lap_1_chance, chance_per_lap } = params.cautions;
  const chance = (lap === 0 ? lap_1_chance : chance_per_lap)[which]!;
  if (rng.uniform(seed, rng.CAUTION + which, lap, 0) >= chance) return Infinity;
  return (lap + rng.uniform(seed, rng.CAUTION_AT + which, lap, 0)) * nominalLap(params);
}

/** Whole times that b goes into a, as Python's // does it: not always the floor of a / b. */
const goesInto = (a: number, b: number) => Math.round((a - (a % b)) / b);

function updateStatus(state: State, params: Params) {
  const clock = state.step * params.step_s;
  const nominal = nominalLap(params);
  // A caution's odds are per lap, so time is cut into nominal laps and each has its own draw.
  const lap = goesInto(clock, nominal);
  if (state.step === 0 || lap !== goesInto(clock - params.step_s, nominal))
    state.caution_at = [cautionStart(state.seed, lap, 0, params), cautionStart(state.seed, lap, 1, params)];

  let leader = -Infinity;
  for (const c of state.cars) if (running(c)) leader = Math.max(leader, c.progress);
  if (leader === -Infinity) leader = 0;
  const scLap = params.base_lap_s * params.cautions.lap_time_ratio[0]!;
  if (state.status === VSC && clock >= state.status_until) state.status = GREEN;
  else if (state.status === SAFETY_CAR) {
    // The race restarts at the line, at whichever crossing is nearest the drawn length.
    const justCrossed = (leader - Math.floor(leader)) * scLap <= params.step_s;
    if ((justCrossed && clock >= state.status_until - scLap / 2) || clock >= state.status_until + scLap)
      state.status = GREEN;
  }

  const begins = state.caution_at.map((at) => at < clock + params.step_s);
  for (const kind of [VSC, SAFETY_CAR]) {
    const which = kind - SAFETY_CAR;
    if (!begins[which]) continue;
    state.caution_at[which] = Infinity;
    // A safety car takes over from a VSC.
    const free = state.status === GREEN || (state.status === VSC && kind === SAFETY_CAR);
    if (!free || state.chequered_at !== Infinity) continue;
    const roll = rng.uniform(state.seed, rng.CAUTION_LENGTH + which, lap, 0);
    state.status = kind;
    state.status_until = clock + draw(params.cautions.seconds[which]!, roll);
  }
}

// --- Pace -------------------------------------------------------------------------------------

/** Seconds per lap against a new medium. */
function tyreLoss(c: Car, raceWear: number, { tyres }: Params): number {
  const worn = c.tyre_wear - 0.5;
  const beyond = Math.max(worn - tyres.cliff_age[c.compound]!, 0);
  return (
    tyres.offset_s[c.compound]! +
    tyres.wear_s_per_lap[c.compound]! * raceWear * worn +
    tyres.cliff_s_per_lap[c.compound]! * beyond
  );
}

/** Each car's current pace, as seconds for a whole lap: clear of luck and traffic, and as it is now. */
function lapTimes(state: State, params: Params): { clean: number[]; actual: number[] } {
  const { cars, modes, variation, cautions } = params;
  const clean = state.cars.map((c, i) => {
    const level = params.base_lap_s * (1 + (cars.pace_pct[i]! + c.race_day_pct) / 100);
    const fuel = params.fuel_s * Math.max(1 - (c.progress - 0.5) / params.laps, 0);
    return level + fuel + tyreLoss(c, state.race_wear, params) + modes.lap_time_s[c.mode]!;
  });
  if (state.status !== GREEN) {
    // The leader drives behind the safety car; everyone else, and all under a VSC, keep to one time.
    const [queue, delta] = cautions.lap_time_ratio as [number, number];
    const racing = state.cars.map((c) => running(c) && c.pit_phase === ON_TRACK);
    const front = Math.max(...state.cars.map((c, i) => (racing[i] ? c.progress : -Infinity)));
    const actual = state.cars.map((c, i) => {
      const leads = state.status === SAFETY_CAR && racing[i] && c.progress === front;
      return nominalLap(params) * (leads ? queue : delta);
    });
    return { clean, actual };
  }
  const actual = state.cars.map((c, i) => {
    if (c.lap === 1) return c.lap_1_s;
    const slow = c.slow_roll < variation.slow_chance * modes.slow_chance[c.mode]!;
    return clean[i]! * (1 + (c.lap_noise_pct + (slow ? c.slow_pct : 0)) / 100);
  });
  return { clean, actual };
}

// --- Pit lane ---------------------------------------------------------------------------------

/** A car in the pit lane during this step: where it is, and how much of the step it has left. */
interface Visit {
  i: number;
  c: Car;
  at: number;
  left: number;
  inLap: number;
}

function pitLane(state: State, moved: number[], actual: number[], params: Params) {
  const { pit, cars } = params;
  const path = 1 + pit.exit_fraction - pit.entry_fraction;
  const visits: Visit[] = [];
  for (const [i, c] of state.cars.entries()) {
    if (!running(c)) continue;
    const gate = c.lap - 1 + pit.entry_fraction;
    const enters =
      c.pit_phase === ON_TRACK && c.order >= 0 && c.lap < params.laps && c.progress < gate && moved[i]! >= gate;
    if (!enters && c.pit_phase === ON_TRACK) continue;
    const visit = { i, c, at: c.progress, left: params.step_s, inLap: 0 };
    if (enters) {
      visit.left -= (gate - c.progress) * actual[i]!;
      visit.at = gate;
      const loss = pit.loss_s * pit.caution_ratio[state.status]!;
      c.pit_speed = path / (path * actual[i]! + loss - pit.typical_stop_s);
      c.pit_phase = TO_BOX;
    }
    visit.inLap = Math.floor(visit.at + 1 - pit.entry_fraction + 1e-9);
    visits.push(visit);
  }
  /** Move towards a point for as long as the step allows. */
  const drive = (visit: Visit, target: number) => {
    const travel = Math.min(visit.left, Math.max(target - visit.at, 0) / visit.c.pit_speed);
    visit.at += travel * visit.c.pit_speed;
    visit.left -= travel;
  };

  // Drive to the box, and queue if a team-mate is in it.
  for (const v of visits) if (v.c.pit_phase === TO_BOX) drive(v, v.inLap - 1 + pit.entry_fraction + path / 2);
  const team = (v: Visit) => cars.team[v.i]!;
  const busy = new Set(visits.filter((v) => v.c.pit_phase === IN_BOX).map(team));
  const ready = visits.filter((v) => v.c.pit_phase === TO_BOX && v.left > 0);
  ready.sort((a, b) => b.c.progress - a.c.progress || b.left - a.left);
  for (const v of ready) {
    if (busy.has(team(v))) continue;
    busy.add(team(v));
    v.c.pit_wait = stopTime(state.seed, v.c.stops, v.i, params);
    v.c.pit_phase = IN_BOX;
  }

  for (const v of visits) {
    const { c } = v;
    // Change tyres.
    if (c.pit_phase === IN_BOX) {
      const work = Math.min(v.left, c.pit_wait);
      c.pit_wait -= work;
      v.left -= work;
      if (c.pit_wait <= 0) {
        c.pit_phase = TO_EXIT;
        c.compound = c.order;
        c.used |= 1 << c.compound;
        c.stops += 1;
        c.tyre_age = c.tyre_wear = 0;
        c.order = NO_CHANGE;
      }
    }
    // Drive out, and rejoin.
    if (c.pit_phase === TO_EXIT) {
      const leave = v.inLap + pit.exit_fraction;
      drive(v, leave);
      if (v.at >= leave - 1e-12) {
        c.pit_phase = ON_TRACK;
        v.at += v.left / actual[v.i]!;
      }
    }
    moved[v.i] = v.at;
  }
}

function stopTime(seed: number, number: number, car: number, { pit }: Params): number {
  const slow = rng.uniform(seed, rng.SLOW_STOP, number, car) < pit.slow_chance;
  return slow
    ? draw(pit.slow_stop_s, rng.uniform(seed, rng.SLOW_STOP_TIME, number, car))
    : draw(pit.stop_s, rng.uniform(seed, rng.STOP_TIME, number, car));
}

// --- Passing and following --------------------------------------------------------------------

function passAndFollow(state: State, moved: number[], clean: number[], actual: number[], params: Params) {
  const follow = params.following;
  // Cars on track, first to last. The rest take no part, and any move they were making is over.
  const field = state.cars
    .map((c, i) => ({
      i, c, was: c.progress, now: moved[i]!, pace: actual[i]!, typical: clean[i]!,
      on: running(c) && c.pit_phase === ON_TRACK, left: c.pass_left_s,
    }))
    .filter((d) => {
      if (!d.on) d.c.pass_left_s = 0;
      return d.on;
    })
    .sort((a, b) => b.was - a.was);

  // Each car gets one chance a lap to pass, at a random point round it.
  const due = field.map((d, k) => {
    const ahead = field[k - 1];
    if (!ahead || state.status !== GREEN || d.c.lap <= 1 || d.left > 0 || ahead.left > 0) return false;
    if (!(d.was < d.c.pass_at && d.now >= d.c.pass_at)) return false;
    const score =
      follow.pass_intercept +
      follow.pass_slope * (ahead.typical - d.typical) +
      follow.pass_gap_slope * (d.c.line_gap_s - 1);
    const gap = (ahead.was - d.was) * d.pace;
    return gap <= follow.pass_gap_s && d.c.pass_roll < 1 / (1 + Math.exp(-score));
  });
  field.forEach((d, k) => {
    if (!due[k] || due[k - 1]) return; // a car cannot pass one that is itself passing
    // Over the move, one gains and the other loses half the time needed to swap.
    const ahead = field[k - 1]!;
    const swing = ((ahead.was - d.was) * d.pace + follow.min_gap_s) / 2 / follow.pass_s;
    d.left = ahead.left = follow.pass_s;
    d.c.pass_rate = swing;
    ahead.c.pass_rate = -swing;
  });

  // Everyone else stops closing in at the gap they like to keep, and matches the car ahead. A car
  // that finds itself nearer drops back gradually. Lap 1 is a free-for-all.
  let apart = 0;
  let nearest = Infinity;
  field.forEach((d, k) => {
    const moving = d.left > 0;
    if (moving) d.now += (d.c.pass_rate * params.step_s) / d.pace;
    d.c.pass_left_s = moving ? Math.max(d.left - params.step_s, 0) : 0;
    const held = !moving && d.c.lap > 1;
    const ahead = field[k - 1];
    if (held && ahead) {
      const quicker = Math.max(ahead.typical - d.typical, 0); // a quicker car presses closer
      const liked = state.status === SAFETY_CAR ? follow.queue_gap_s : d.c.settle_s - follow.press_s * quicker;
      const eased = (ahead.was - d.was) * params.base_lap_s + follow.settle_rate * params.step_s;
      apart += Math.max(Math.min(liked, eased), follow.min_gap_s);
    }
    const behind = apart / params.base_lap_s;
    if (held) {
      nearest = Math.min(nearest, d.now + behind);
      const limit = nearest - behind;
      // Ease off, never stop or reverse.
      if (limit < d.now) d.now = Math.max(limit, d.was + 0.5 * (d.now - d.was));
    }
    moved[d.i] = d.now;
  });
}

// --- Laps -------------------------------------------------------------------------------------

function crossLine(state: State, moved: number[], params: Params) {
  const clock = state.step * params.step_s;
  state.step += 1;
  const crossed: { i: number; c: Car; at: number }[] = [];
  state.cars.forEach((c, i) => {
    const step = moved[i]! - c.progress;
    // Tyres fitted during this step start from zero.
    const fresh = c.tyre_age === 0 && c.stops > 0;
    c.tyre_age = fresh ? 1e-9 : c.tyre_age + step;
    c.tyre_wear = fresh ? 1e-9 : c.tyre_wear + step * params.modes.tyre_wear[c.mode]!;
    if (running(c) && moved[i]! >= c.lap)
      crossed.push({ i, c, at: clock + (params.step_s * (c.lap - (moved[i]! - step))) / step });
    c.progress = moved[i]!;
  });
  for (const { c, at } of crossed) if (c.lap === params.laps) state.chequered_at = Math.min(state.chequered_at, at);

  const goesOn = [];
  for (const one of crossed) {
    const { i, c, at } = one;
    c.last_lap_s = at - c.lap_started;
    c.lap_started = at;
    if (c.lap === params.laps || at >= state.chequered_at) {
      c.progress = c.lap;
      c.finished_at = at;
    } else {
      c.lap += 1;
      Object.assign(c, drawLap(state.seed, c.lap, i, params));
      goesOn.push(one);
    }
  }
  // How long after the car ahead, on the same lap, each car crossed the line.
  for (const { c, at } of goesOn) {
    c.line_gap_s = Infinity;
    for (const other of state.cars)
      if (other.lap === c.lap && at > other.lap_started) c.line_gap_s = Math.min(c.line_gap_s, at - other.lap_started);
  }
}
