// The state of one race, and what a player may see of it. As src/f1game/engine/state.py and results.py.
import type { Params, Table } from "./data";
import * as rng from "./rng";

export const COMPOUNDS = ["soft", "medium", "hard"];
export const [NORMAL, NO_CHANGE, CANCEL] = [1, -1, -2] as const;
export const [GREEN, SAFETY_CAR, VSC] = [0, 1, 2] as const;
export const [ON_TRACK, TO_BOX, IN_BOX, TO_EXIT] = [0, 1, 2, 3] as const;

export interface Car {
  /** Laps covered, counting part laps. Slightly below zero on the grid. */
  progress: number;
  /** The lap a car is on, from 1. */
  lap: number;
  lap_started: number;
  last_lap_s: number;
  /** Gap to the car ahead when this lap began. */
  line_gap_s: number;
  compound: number;
  /** Compounds used so far, one bit each. */
  used: number;
  tyre_age: number;
  /** Laps of wear on this set, counting pace modes. */
  tyre_wear: number;
  stops: number;
  mode: number;
  /** Compound to fit at the next stop, or NO_CHANGE. */
  order: number;
  pit_phase: number;
  pit_speed: number;
  pit_wait: number;
  pass_left_s: number;
  pass_rate: number;
  retired: boolean;
  finished_at: number;
  // Hidden: the future or the car's true pace. Never shown to players or rivals.
  race_day_pct: number;
  lap_1_s: number;
  lap_noise_pct: number;
  slow_roll: number;
  slow_pct: number;
  retire_at: number;
  pass_at: number;
  pass_roll: number;
  settle_s: number;
}

export interface State {
  seed: number;
  step: number;
  status: number;
  status_until: number;
  /** When the winner finished; infinite until then. */
  chequered_at: number;
  cars: Car[];
  // Hidden
  caution_at: [number, number];
  race_wear: number;
}

/** What a pit wall can see of a car. Rivals and the pit wall's estimates get this and nothing else. */
export interface VisibleCar {
  readonly progress: number;
  readonly lap: number;
  readonly position: number;
  readonly compound: number;
  readonly tyre_age: number;
  readonly stops: number;
  readonly used: number;
  readonly mode: number;
  readonly order: number;
  readonly in_pit: boolean;
  readonly running: boolean;
}
export interface Visible {
  readonly status: number;
  readonly cars: readonly VisibleCar[];
}

export const running = (car: Car) => !car.retired && car.finished_at === Infinity;
export const isOver = (state: State) => !state.cars.some(running);
/** A typical racing lap, used to turn odds per lap into odds over time. */
export const nominalLap = (params: Params) => params.base_lap_s + params.fuel_s / 2;

/** Read a value off the quantiles, as numpy.interp does. */
export function draw({ chance, value }: Table, at: number): number {
  const last = chance.length - 1;
  if (at <= chance[0]!) return value[0]!;
  if (at >= chance[last]!) return value[last]!;
  let [low, high] = [0, last]; // the last point at or below, and the first above
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (chance[middle]! <= at) low = middle;
    else high = middle;
  }
  const slope = (value[high]! - value[low]!) / (chance[high]! - chance[low]!);
  return slope * (at - chance[low]!) + value[low]!;
}

/** For each item, its place from 0 when they are put in order. */
export function ranks<T>(items: readonly T[], compare: (a: T, b: T) => number): number[] {
  const out: number[] = [];
  items
    .map((_, i) => i)
    .sort((a, b) => compare(items[a]!, items[b]!))
    .forEach((item, rank) => (out[item] = rank));
  return out;
}

/** Running order from 1. Finishers rank by laps then time; retired cars come last. */
export function positions(state: State): number[] {
  const laps = (c: Car) => (c.retired ? c.progress - 1e6 : c.progress);
  const time = (c: Car) => (c.finished_at === Infinity ? 0 : c.finished_at);
  return ranks(state.cars, (a, b) => laps(b) - laps(a) || time(a) - time(b)).map((r) => r + 1);
}

export function visible(state: State): Visible {
  const place = positions(state);
  return {
    status: state.status,
    cars: state.cars.map((c, i) => ({
      progress: c.progress,
      lap: c.lap,
      position: place[i]!,
      compound: c.compound,
      tyre_age: c.tyre_age,
      stops: c.stops,
      used: c.used,
      mode: c.mode,
      order: c.order,
      in_pit: c.pit_phase !== ON_TRACK,
      running: running(c),
    })),
  };
}

export const kindsUsed = (used: number) => (used & 1) + ((used >> 1) & 1) + ((used >> 2) & 1);

export interface Classified {
  position: number;
  laps: number;
  time_s: number;
  retired: boolean;
  disqualified: boolean;
}
/** Results once a race is over. Retired cars, then disqualified ones, come last. */
export function classify(state: State): Classified[] {
  if (!isOver(state)) throw new Error("the race is still running");
  const place = positions(state);
  const out = state.cars.map((c) => !c.retired && kindsUsed(c.used) < 2);
  const position = ranks(place.map((p, i) => p + (out[i] ? 1000 : 0)), (a, b) => a - b);
  return state.cars.map((c, i) => ({
    position: position[i]! + 1,
    laps: c.retired ? c.lap - 1 : Math.round(c.progress),
    time_s: c.finished_at,
    retired: c.retired,
    disqualified: out[i]!,
  }));
}

/** A car's luck for one lap: noise, slow-lap roll and size, retirement, passing, following. */
export function drawLap(seed: number, lap: number, car: number, params: Params) {
  const { variation, following } = params;
  const roll = (purpose: number, at = lap) => rng.uniform(seed, purpose, at, car);
  const extra = variation.slow_mean_pct - variation.slow_least_pct;
  const retires = roll(rng.RETIRE) < (lap === 1 ? params.retire_lap_1 : params.retire_per_lap);
  const [nearest, furthest] = following.settle_gap_s as [number, number];
  return {
    lap_noise_pct: draw(variation.shape, roll(rng.LAP_SHAPE)) * params.cars.spread_pct[car]!,
    slow_roll: roll(rng.SLOW_LAP),
    slow_pct: variation.slow_least_pct - extra * Math.log1p(-roll(rng.SLOW_SIZE)),
    retire_at: retires ? lap - 1 + roll(rng.RETIRE_AT) : Infinity,
    pass_at: lap - 1 + 0.98 * roll(rng.PASS_AT),
    pass_roll: roll(rng.PASS),
    settle_s:
      nearest + (furthest - nearest) * roll(rng.SETTLE, Math.floor(lap / following.settle_laps)),
  };
}

function drawRaceWear(seed: number, params: Params): number {
  const sd = Math.sqrt(Math.log1p(params.tyres.race_spread ** 2));
  return Math.exp(sd * rng.normal(seed, rng.RACE_WEAR, 0, 0) - sd ** 2 / 2);
}

/** Cars on the grid. `grid` (from 1) and `compounds` are by car. */
export function startRace(seed: number, grid: number[], compounds: number[], params: Params): State {
  const { start } = params;
  // Everyone's lap 1 is timed so that they finish it in a drawn order, evenly spaced.
  const score = grid.map((slot, car) => {
    const table = start.gained[Math.min(slot, start.gained.length) - 1]!;
    const gained = draw(table, rng.uniform(seed, rng.LAP_1_GAIN, 1, car));
    return slot - gained + 0.5 * rng.uniform(seed, rng.LAP_1_TIE, 1, car);
  });
  const rank = ranks(score, (a, b) => a - b);
  const raceDay = grid.map(
    (_, car) => params.variation.race_day_sd_pct * rng.normal(seed, rng.RACE_DAY, 0, car),
  );
  const first = rank.indexOf(0);
  const leader =
    params.base_lap_s * (1 + (params.cars.pace_pct[first]! + raceDay[first]!) / 100) +
    params.tyres.offset_s[compounds[first]!]! +
    params.fuel_s;
  return {
    seed,
    step: 0,
    status: GREEN,
    status_until: 0,
    chequered_at: Infinity,
    caution_at: [Infinity, Infinity],
    race_wear: drawRaceWear(seed, params),
    cars: grid.map((slot, car) => {
      const progress = (-(slot - 1) * start.grid_gap_s) / params.base_lap_s;
      return {
        progress,
        lap: 1,
        lap_started: 0,
        last_lap_s: NaN,
        line_gap_s: Infinity,
        compound: compounds[car]!,
        used: 1 << compounds[car]!,
        tyre_age: 0,
        tyre_wear: 0,
        stops: 0,
        mode: NORMAL,
        order: NO_CHANGE,
        pit_phase: ON_TRACK,
        pit_speed: 0,
        pit_wait: 0,
        pass_left_s: 0,
        pass_rate: 0,
        retired: false,
        finished_at: Infinity,
        race_day_pct: raceDay[car]!,
        lap_1_s: (leader + start.extra_s + rank[car]! * start.spacing_s) / (1 - progress),
        ...drawLap(seed, 1, car, params),
      };
    }),
  };
}
