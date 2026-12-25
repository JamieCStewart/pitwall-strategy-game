// What a pit wall could work out, from what is visible alone. As src/f1game/api/pitwall.py.
import type { MyCar, Rejoin, Rule } from "../api";
import type { Params } from "./data";
import { GREEN, kindsUsed, nominalLap, type Visible } from "./state";

const [WARN_LAPS, URGENT_LAPS, PACE_LAPS] = [15, 5, 4] as const;
export const DIRTY_AIR_S = 2;

/** How long a lap takes at the moment. */
export const lapSeconds = (view: Visible, params: Params) =>
  nominalLap(params) * (view.status === GREEN ? 1 : params.cautions.lap_time_ratio[1]!);

/** The lap this car will finish on. A lapped car stops racing when the winner finishes. */
function lastLap(view: Visible, car: number, params: Params): number {
  const leader = view.cars.find((c) => c.position === 1)!.progress;
  return params.laps - Math.max(0, Math.trunc(leader - view.cars[car]!.progress));
}

/** What happens to a car if it is ordered in now. */
export function pitCall(view: Visible, car: number, params: Params): MyCar["pit"] {
  const c = view.cars[car]!;
  const missed = c.progress >= c.lap - 1 + params.pit.entry_fraction;
  const lap = c.lap + (missed ? 1 : 0);
  // A car cannot stop at the end of its last lap.
  const chances = c.running ? Math.max(0, lastLap(view, car, params) - lap) : 0;
  const left = lap - 1 + params.pit.entry_fraction - c.progress;
  let state: MyCar["pit"]["state"] = missed ? "missed" : "open";
  if (!c.running) state = "over";
  else if (c.in_pit) state = "in_pit";
  else if (lap >= params.laps) state = "over";
  return { state, lap, laps_to_entry: left, seconds_to_entry: left * lapSeconds(view, params), chances };
}

/** Where a car would come out if it stopped now, with a normal stop and everyone else as is. */
export function rejoin(view: Visible, car: number, params: Params): Rejoin {
  const pace = lapSeconds(view, params);
  const loss = params.pit.loss_s * params.pit.caution_ratio[view.status]!;
  const own = view.cars[car]!.progress;
  let ahead: { car: number; gap: number } | undefined;
  let behind: { car: number; gap: number } | undefined;
  let position = 1;
  for (const [i, c] of view.cars.entries()) {
    if (i === car || !c.running) continue;
    const gap = (c.progress - own) * pace + loss;
    if (gap > 0) {
      position += 1;
      if (!ahead || gap < ahead.gap) ahead = { car: i, gap };
    } else if (!behind || gap > behind.gap) behind = { car: i, gap };
  }
  return {
    position,
    ahead: ahead?.car ?? null,
    gap_ahead_s: ahead?.gap ?? null,
    behind: behind?.car ?? null,
    gap_behind_s: behind ? -behind.gap : null,
    loss_s: loss,
    loss_laps: loss / pace,
    traffic: ahead !== undefined && ahead.gap < DIRTY_AIR_S,
  };
}

function median(values: number[]): number {
  const sorted = values.toSorted((a, b) => a - b);
  const half = sorted.length >> 1;
  return sorted.length % 2 ? sorted[half]! : (sorted[half - 1]! + sorted[half]!) / 2;
}

/** Each car's recent pace: seconds a lap against the middle of the field on the same laps. */
export function recentPace(lapTimes: number[][], normal: boolean[][]): (number | null)[] {
  const longest = Math.max(0, ...lapTimes.map((t) => t.length));
  const middle = new Map<number, number>();
  for (let lap = Math.max(0, longest - 2 * PACE_LAPS); lap < longest; lap++) {
    const finished = lapTimes.filter((t) => t.length > lap).length;
    if (2 * finished < lapTimes.length) continue;
    const field = lapTimes.filter((t, c) => t.length > lap && normal[c]![lap]).map((t) => t[lap]!);
    if (field.length >= 5) middle.set(lap, median(field));
  }
  return lapTimes.map((times, c) => {
    const off = [...middle]
      .filter(([lap]) => times.length > lap && normal[c]![lap])
      .map(([lap, m]) => times[lap]! - m);
    const last = off.slice(-PACE_LAPS);
    return off.length >= 2 ? last.reduce((a, b) => a + b) / last.length : null;
  });
}

/** How long a car would wait for its team-mate if both stopped on the same lap. */
export function queueSeconds(view: Visible, car: number, mate: number, params: Params): number {
  const gap = (view.cars[mate]!.progress - view.cars[car]!.progress) * lapSeconds(view, params);
  if (gap < 0 || !view.cars[mate]!.running) return 0;
  return Math.max(0, params.pit.typical_stop_s - gap);
}

/** Seconds a lap lost to wear, as expected before the race, and how far off that may be. */
export function tyreEstimate(view: Visible, car: number, { tyres }: Params): [number, number] {
  const { compound, tyre_age } = view.cars[car]!;
  const worn = tyres.wear_s_per_lap[compound]! * tyre_age;
  const cliff = tyres.cliff_s_per_lap[compound]! * Math.max(0, tyre_age - tyres.cliff_age[compound]!);
  return [worn + cliff, worn * tyres.race_spread + cliff / 2];
}

/** How pressing the two-compound rule is. */
export function compoundWarning(view: Visible, car: number, chances: number): Rule {
  const { used, order } = view.cars[car]!;
  if (kindsUsed(used) >= 2) return "met";
  if (order >= 0 && !(used & (1 << order))) return "planned";
  if (chances <= 1) return chances ? "last" : "broken";
  return chances <= URGENT_LAPS ? "urgent" : chances <= WARN_LAPS ? "warn" : "note";
}
