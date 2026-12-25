// What the server sends (see src/f1game/api). The screen shows it and never works out a result.
// The hosted game has no server: src/game/ takes its place, and answers in the same form.

export type Status = "green" | "safety_car" | "vsc";

export interface Track {
  id: string;
  name: string;
  laps: number;
  points: [number, number][];
  pit_entry: number;
  pit_exit: number;
  pit_loss_s: number;
  steps_per_second: number;
}
export interface Team {
  id: string;
  name: string;
  colour: string;
  drivers: string[];
}
export interface SetupInfo {
  tracks: Track[];
  teams: Team[];
  compounds: string[];
  cars: { name: string; team: string }[];
}
export interface TowerCar {
  car: number;
  position: number;
  gap_s: number;
  laps_down: number;
  interval_s: number | null;
  compound: number;
  tyre_age: number;
  stops: number;
  in_pit: boolean;
  out: boolean;
  dirty_air: boolean;
  /** Seconds a lap against the middle of the field on recent laps. Negative is quicker. */
  pace_s: number | null;
  last_lap_s: number | null;
}
export interface Rejoin {
  position: number;
  ahead: number | null;
  gap_ahead_s: number | null;
  behind: number | null;
  gap_behind_s: number | null;
  loss_s: number;
  loss_laps: number;
  traffic: boolean;
}
export type Rule = "met" | "planned" | "note" | "warn" | "urgent" | "last" | "broken";
export interface MyCar {
  car: number;
  mode: number;
  order: number;
  used: number[];
  pit: {
    state: "open" | "missed" | "in_pit" | "over";
    lap: number;
    laps_to_entry: number;
    seconds_to_entry: number;
    chances: number;
  };
  rejoin: Rejoin | null;
  queue_s: number;
  wear_s: number;
  wear_error_s: number;
  compound_rule: Rule;
  lap_times: number[];
}
export interface Caution {
  kind: "safety_car" | "vsc";
  from_lap: number;
  to_lap: number | null;
}
export interface RaceEvent {
  step: number;
  lap: number;
  kind: string;
  text: string;
  car: number | null;
}
export interface View {
  step: number;
  clock_s: number;
  /** How long a lap takes at the moment. */
  lap_s: number;
  lap: number;
  status: Status;
  over: boolean;
  cars: TowerCar[];
  mine: MyCar[];
  events: RaceEvent[];
  cautions: Caution[];
}
export interface RaceStart {
  id: string;
  track: string;
  team: string;
  progress: number[];
  /** Seconds behind the first car to finish each lap, by car and then lap. */
  gaps: number[][];
  view: View;
}
export interface Order {
  car: number;
  pit?: number | "cancel";
  mode?: number;
}
export interface Advanced {
  from_step: number;
  frames: number[][];
  /** Laps finished in these frames: car, lap, seconds behind the first to finish it. */
  gaps: [number, number, number][];
  stopped: "safety_car" | "vsc" | "compound" | "finished" | null;
  view: View;
}
export interface ResultRow {
  car: number;
  position: number | null;
  grid: number;
  laps: number;
  gap_s: number | null;
  retired: boolean;
  disqualified: boolean;
  stops: number;
  best_lap_s: number | null;
  stints: { compound: number; from_lap: number; to_lap: number }[];
}
export interface Moment {
  lap: number;
  kind: string;
  text: string;
  car: number | null;
}
export interface Results {
  rows: ResultRow[];
  events: RaceEvent[];
  moments: Moment[];
  /** Place on the grid, then at the end of each lap, by car. */
  places: number[][];
  gaps: number[][];
  cautions: Caution[];
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const answer = await fetch(`/api${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!answer.ok) {
    const problem = (await answer.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(
      typeof problem?.detail === "string" ? problem.detail : `The server answered ${answer.status}.`,
    );
  }
  return (await answer.json()) as T;
}

type NewRace = { track: string; team: string; tyres: number[] };
type Request = { expected_step: number; steps: number; orders: Order[]; pause_on_caution: boolean };

/** Whether this is the hosted game. Fixed when it is built, so each build holds only what it uses. */
export const HOSTED = import.meta.env.MODE === "static";
const races = () => import("./game/races");

export const getSetup = async () => (HOSTED ? (await races()).getSetup() : call<SetupInfo>("/setup"));
export const getRace = async (id: string) =>
  HOSTED ? (await races()).getRace(id) : call<RaceStart>(`/races/${id}`);
export const getResults = async (id: string) =>
  HOSTED ? (await races()).getResults(id) : call<Results>(`/races/${id}/results`);
export const createRace = async (race: NewRace) =>
  HOSTED ? (await races()).createRace(race) : call<RaceStart>("/races", race);
export const advance = async (id: string, request: Request) =>
  HOSTED ? (await races()).advance(id, request) : call<Advanced>(`/races/${id}/advance`, request);
