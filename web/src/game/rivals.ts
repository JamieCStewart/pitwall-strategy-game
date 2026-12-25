// Rivals that follow a plan (SPEC 6.4). As src/f1game/ai/strategies.py, which works the plans out.
import type { Params, Plan } from "./data";
import * as rng from "./rng";
import { GREEN, NO_CHANGE, ranks, type Visible } from "./state";
import type { Decision } from "./step";

const [PLAN, JITTER, NERVE, ORDER] = [101, 102, 103, 104] as const;
const MAX_STOPS = 3;

/** What one car means to do, and how many laps early it will stop to use a safety car. */
export interface Rival {
  compounds: number[];
  stop_laps: number[];
  nerve: number;
}

/** A grid in order of pace, with some variation. */
export function paceGrid(seed: number, params: Params): number[] {
  const pace = params.cars.pace_pct.map(
    (pct, car) => pct + params.variation.race_day_sd_pct * rng.normal(seed, [201, 202], 0, car),
  );
  return ranks(pace, (a, b) => a - b).map((r) => r + 1);
}

/** Give each car a plan: quicker ones more often, and never the same for both team-mates. */
export function chooseRivals(seed: number, plans: readonly Plan[], params: Params): Rival[] {
  const chosen: number[] = [];
  return params.cars.team.map((team, car) => {
    const keys = plans.map(
      ({ weight }, i) => Math.log(rng.uniform(seed, PLAN + 1000 * i, 0, car) + 1e-300) / weight,
    );
    const rank = ranks(keys, (a, b) => b - a);
    const mate = params.cars.team.indexOf(team);
    chosen[car] = rank.indexOf(0);
    if (mate < car && chosen[mate] === chosen[car] && plans.length > 1) chosen[car] = rank.indexOf(1);

    const { up_to, orders } = plans[chosen[car]!]!;
    const roll = rng.uniform(seed, ORDER, 0, car);
    const which = up_to.findIndex((share) => share >= roll);
    const { compounds, stop_laps } = orders[which < 0 ? orders.length - 1 : which]!;
    return {
      compounds,
      stop_laps: stop_laps.map((lap, s) => {
        const jitter = Math.floor(7 * rng.uniform(seed, JITTER, s, car)) - 3;
        return Math.min(Math.max(lap + jitter, 2), params.laps - 2);
      }),
      nerve: 5 + Math.floor(8 * rng.uniform(seed, NERVE, 0, car)),
    };
  });
}

export function decide(rivals: readonly Rival[], view: Visible): Decision[] {
  return view.cars.map((c, i) => {
    const { compounds, stop_laps, nerve } = rivals[i]!;
    const due = c.stops < MAX_STOPS ? stop_laps[c.stops] : undefined;
    const caution = view.status !== GREEN && c.lap > 1 && c.tyre_age >= 5;
    const now =
      due !== undefined && c.lap >= due - (caution ? nerve : 0) && c.running && !c.in_pit && c.order === NO_CHANGE;
    return { pit: now ? compounds[c.stops + 1]! : NO_CHANGE, mode: NO_CHANGE };
  });
}
