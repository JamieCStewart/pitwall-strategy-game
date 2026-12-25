// What Python worked out beforehand: `uv run python -m f1game.export` writes data.json.
import type { SetupInfo } from "../api";
import raw from "./data.json";

/** A distribution given by its quantiles. */
export interface Table {
  chance: number[];
  value: number[];
}
/** The same as RaceParams in src/f1game/engine/params.py, which says what each number means. */
export interface Params {
  laps: number;
  step_s: number;
  base_lap_s: number;
  fuel_s: number;
  tyres: {
    offset_s: number[];
    wear_s_per_lap: number[];
    cliff_age: number[];
    cliff_s_per_lap: number[];
    race_spread: number;
  };
  cars: { name: string[]; team: number[]; pace_pct: number[]; spread_pct: number[] };
  pit: {
    entry_fraction: number;
    exit_fraction: number;
    loss_s: number;
    caution_ratio: number[];
    typical_stop_s: number;
    stop_s: Table;
    slow_chance: number;
    slow_stop_s: Table;
  };
  cautions: { lap_1_chance: number[]; chance_per_lap: number[]; seconds: Table[]; lap_time_ratio: number[] };
  variation: {
    race_day_sd_pct: number;
    shape: Table;
    slow_chance: number;
    slow_least_pct: number;
    slow_mean_pct: number;
  };
  following: {
    min_gap_s: number;
    settle_gap_s: number[];
    settle_laps: number;
    press_s: number;
    settle_rate: number;
    queue_gap_s: number;
    pass_gap_s: number;
    pass_intercept: number;
    pass_slope: number;
    pass_gap_slope: number;
    pass_s: number;
  };
  start: { extra_s: number; spacing_s: number; grid_gap_s: number; gained: Table[] };
  modes: { lap_time_s: number[]; tyre_wear: number[]; slow_chance: number[] };
  retire_lap_1: number;
  retire_per_lap: number;
}
/** One choice of tyres. `up_to` is the running total of how often each order of them is used. */
export interface Plan {
  weight: number;
  up_to: number[];
  orders: { compounds: number[]; stop_laps: number[] }[];
}
interface Data {
  setup: SetupInfo;
  /** In the order the engine numbers them. */
  teams: string[];
  tracks: Record<string, { params: Params; plans: Plan[] }>;
}

export const data = raw as unknown as Data;
