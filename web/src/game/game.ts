// One live race: it takes orders, runs steps and describes what a player may see.
// As src/f1game/api/game.py.
import type { Advanced, Caution, MyCar, RaceEvent, ResultRow, Results, Status, TowerCar, View } from "../api";
import { data, type Params } from "./data";
import { firstAcross, keyMoments, lapTable, place, type Stop } from "./moments";
import * as pitwall from "./pitwall";
import { chooseRivals, decide, paceGrid, type Rival } from "./rivals";
import {
  classify, COMPOUNDS, GREEN, isOver, kindsUsed, NO_CHANGE, ON_TRACK, positions, type State, startRace, type Visible,
  visible,
} from "./state";
import { advance } from "./step";

const STATUS: Status[] = ["green", "safety_car", "vsc"];
const TITLES = ["Track clear", "Safety car", "Virtual safety car"];
const round = (x: number, places: number) => Number(x.toFixed(places));

export interface Setup {
  track: string;
  team: string;
  tyres: number[];
  seed: number;
}
/** Car, compound (or NO_CHANGE or CANCEL) and pace mode (or NO_CHANGE). */
export type EngineOrder = [car: number, pit: number, mode: number];

export class Game {
  readonly mine: number[];
  state: State;
  private readonly params: Params;
  private readonly rivals: Rival[];
  private readonly grid: number[];
  private readonly events: RaceEvent[] = [];
  private readonly lapTimes: number[][];
  private readonly crossed: number[][];
  private readonly stops: Stop[] = [];
  private readonly cautions: Caution[] = [];
  private readonly cautionTimes: [number, number][] = [];
  private readonly stints: { compound: number; from_lap: number; to_lap: number | null }[][];
  private readonly warned = new Set<string>();

  constructor(readonly setup: Setup) {
    const { params, plans } = data.tracks[setup.track]!;
    const team = data.teams.indexOf(setup.team);
    this.params = params;
    this.mine = params.cars.team.flatMap((t, car) => (t === team ? [car] : []));
    this.rivals = chooseRivals(setup.seed, plans, params);
    const starting = this.rivals.map((r) => r.compounds[0]!);
    this.mine.forEach((car, i) => (starting[car] = setup.tyres[i]!));
    this.grid = paceGrid(setup.seed, params);
    this.state = startRace(setup.seed, this.grid, starting, params);
    this.lapTimes = starting.map(() => []);
    this.crossed = starting.map(() => []);
    this.stints = starting.map((compound) => [{ compound, from_lap: 1, to_lap: null }]);
  }

  get over(): boolean {
    return isOver(this.state);
  }

  /** Carry out orders from the next step, and run up to `steps` steps, stopping when a caution appears. */
  advance(steps: number, orders: EngineOrder[], pauseOnCaution: boolean): Omit<Advanced, "view"> {
    const out: Omit<Advanced, "view"> = { from_step: this.state.step, frames: [], stopped: null, gaps: [] };
    const before = this.crossed.map((c) => c.length);
    for (let i = 0; i < steps && !this.over; i++) {
      const { status } = this.state;
      this.step(i === 0 ? orders : []);
      out.frames.push(this.progress());
      const now = this.state.status;
      if (this.over) out.stopped = "finished";
      else if (now !== status && now !== GREEN && pauseOnCaution) out.stopped = STATUS[now] as "safety_car" | "vsc";
      else if (this.newCompoundWarning()) out.stopped = "compound";
      if (out.stopped) break;
    }
    this.gaps().forEach((row, car) => {
      for (let lap = before[car]! + 1; lap <= row.length; lap++) out.gaps.push([car, lap, row[lap - 1]!]);
    });
    return out;
  }

  progress(): number[] {
    return this.state.cars.map((c) => c.progress);
  }

  /** Seconds behind the first car to finish each lap, for every car and lap so far. */
  gaps(): number[][] {
    const first = firstAcross(lapTable(this.crossed));
    return this.crossed.map((times) => times.map((t, i) => round(t - first[i + 1]!, 2)));
  }

  /** Rebuild a saved race. */
  replay(step: number, orders: { step: number; order: EngineOrder }[]) {
    while (this.state.step < step && !this.over) {
      this.step(orders.filter((o) => o.step === this.state.step).map((o) => o.order));
      this.newCompoundWarning();
    }
  }

  private step(orders: EngineOrder[]) {
    const before = this.state;
    const decisions = decide(this.rivals, visible(before));
    for (const car of this.mine) decisions[car]!.pit = NO_CHANGE;
    for (const [car, pit, mode] of orders) {
      if (!this.mine.includes(car)) throw new Error("Orders can only be given to your own cars.");
      if (pit !== NO_CHANGE) decisions[car]!.pit = pit;
      if (mode !== NO_CHANGE) decisions[car]!.mode = mode;
    }
    this.state = advance(before, decisions, this.params);
    this.record(before, this.state);
  }

  private record(before: State, after: State) {
    const { name } = this.params.cars;
    const leaderLap = Math.max(...after.cars.map((c) => c.lap));
    const note = (kind: string, text: string, car: number | null = null) => {
      const lap = car === null ? leaderLap : after.cars[car]!.lap;
      this.events.push({ step: after.step, lap, kind, text, car });
    };

    if (before.status !== after.status) {
      note(STATUS[after.status]!, TITLES[after.status]!);
      const lap = Math.min(leaderLap, this.params.laps);
      const now = after.step * this.params.step_s;
      if (before.status !== GREEN) {
        this.cautions.at(-1)!.to_lap = lap;
        this.cautionTimes.at(-1)![1] = now;
      }
      if (after.status !== GREEN) {
        this.cautions.push({ kind: STATUS[after.status] as Caution["kind"], from_lap: lap, to_lap: null });
        this.cautionTimes.push([now, Infinity]);
      }
    }
    const each = after.cars.map((now, car) => ({ car, now, was: before.cars[car]! }));
    const finished = each.filter(({ now, was }) => now.finished_at < Infinity && was.finished_at === Infinity);
    for (const { car, now, was } of each)
      if (now.lap > was.lap || (now.finished_at < Infinity && was.finished_at === Infinity)) {
        this.lapTimes[car]!.push(now.last_lap_s);
        this.crossed[car]!.push(now.lap_started);
      }
    for (const { car, now, was } of each)
      if (now.stops > was.stops) {
        const lap = Math.floor(now.progress + 0.5);
        this.stints[car]!.at(-1)!.to_lap = lap;
        this.stints[car]!.push({ compound: now.compound, from_lap: lap + 1, to_lap: null });
        const caution = after.status === GREEN ? null : this.cautions.length - 1;
        this.stops.push({ car, lap, compound: now.compound, caution });
      }
    for (const { car, now, was } of each)
      if (was.pit_phase !== ON_TRACK && now.pit_phase === ON_TRACK && !now.retired && now.finished_at === Infinity)
        note("pit", `${name[car]} pits for ${COMPOUNDS[now.compound]}s, rejoins P${positions(after)[car]}`, car);
    for (const { car, now, was } of each) if (now.retired && !was.retired) note("retired", `${name[car]} retires`, car);
    if (after.chequered_at < Infinity && before.chequered_at === Infinity) {
      const winner = finished.reduce((a, b) => (b.now.finished_at < a.now.finished_at ? b : a)).car;
      note("finish", `${name[winner]} wins`, winner);
    }
  }

  /** Whether a car has just come within a few laps of breaking the two-compound rule. */
  private newCompoundWarning(): boolean {
    const cars = this.mine.filter((c) => !this.warned.has(`${c} last`) && kindsUsed(this.state.cars[c]!.used) < 2);
    if (cars.length === 0) return false;
    const view = visible(this.state);
    let fresh = false;
    for (const car of cars) {
      const call = pitwall.pitCall(view, car, this.params);
      const level = pitwall.compoundWarning(view, car, call.chances);
      if ((level !== "urgent" && level !== "last") || call.state === "in_pit" || call.state === "over") continue;
      if (this.warned.has(`${car} ${level}`)) continue;
      this.warned.add(`${car} ${level}`).add(`${car} urgent`);
      const left = level === "last" ? "last chance" : `${call.chances} chances left`;
      const text = `${this.params.cars.name[car]} still needs a second compound: ${left}`;
      this.events.push({ step: this.state.step, lap: this.state.cars[car]!.lap, kind: "warning", text, car });
      fresh = true;
    }
    return fresh;
  }

  // --- What the player sees -------------------------------------------------------------------

  view(): View {
    const { state, params } = this;
    const seen = visible(state);
    const lap_s = pitwall.lapSeconds(seen, params);
    const paces = this.paces();
    const order = seen.cars.map((_, car) => car).sort((a, b) => seen.cars[a]!.position - seen.cars[b]!.position);
    const leader = seen.cars[order[0]!]!.progress;
    let ahead: number | null = null;
    const cars = order.map((car): TowerCar => {
      const c = seen.cars[car]!;
      const { finished_at } = state.cars[car]!;
      const done = finished_at < Infinity;
      const inRace = c.running || done;
      const behind = leader - c.progress;
      const onTrack = c.running && !c.in_pit;
      const interval_s = ahead !== null && !done ? (seen.cars[ahead]!.progress - c.progress) * lap_s : null;
      if (inRace) ahead = car;
      const last = this.lapTimes[car]!.at(-1);
      return {
        car,
        position: c.position,
        // Once cars have finished, what separates them is time and not distance.
        gap_s: done ? finished_at - state.chequered_at : behind * lap_s,
        laps_down: Math.trunc(behind),
        interval_s,
        compound: c.compound,
        tyre_age: Math.trunc(c.tyre_age),
        stops: c.stops,
        in_pit: c.in_pit && inRace,
        out: !inRace,
        dirty_air: state.status === GREEN && onTrack && interval_s !== null && interval_s < pitwall.DIRTY_AIR_S,
        pace_s: onTrack ? paces[car]! : null,
        last_lap_s: last === undefined ? null : round(last, 3),
      };
    });
    return {
      step: state.step,
      clock_s: state.step * params.step_s,
      lap_s,
      lap: Math.min(Math.max(...seen.cars.map((c) => c.lap)), params.laps),
      status: STATUS[state.status]!,
      over: this.over,
      cars,
      mine: this.mine.map((car) => this.myCar(seen, car)),
      cautions: this.cautions.map((c) => ({ ...c })),
      events: this.events.slice(-40),
    };
  }

  /** Recent pace from laps run at racing speed: green throughout, and no start or stop. */
  private paces(): (number | null)[] {
    const normal = this.crossed.map((crossed, car) => {
      const lastStop = Math.max(0, ...this.stops.filter((s) => s.car === car).map((s) => s.lap));
      return crossed.map((end, i) => {
        const begin = i > 0 ? crossed[i - 1]! : 0;
        const slowed = this.cautionTimes.some(([a, b]) => a < end && b > begin);
        return i + 1 > Math.max(1, lastStop + 1) && !slowed;
      });
    });
    return pitwall.recentPace(this.lapTimes, normal);
  }

  private myCar(seen: Visible, car: number): MyCar {
    const { params } = this;
    const c = seen.cars[car]!;
    const pit = pitwall.pitCall(seen, car, params);
    const active = pit.state === "open" || pit.state === "missed";
    const [wear_s, wear_error_s] = pitwall.tyreEstimate(seen, car, params);
    const mate = this.mine.find((other) => other !== car)!;
    return {
      car,
      mode: c.mode,
      order: c.order,
      used: [0, 1, 2].filter((tyre) => c.used & (1 << tyre)),
      pit,
      rejoin: active ? pitwall.rejoin(seen, car, params) : null,
      queue_s: active ? pitwall.queueSeconds(seen, car, mate, params) : 0,
      wear_s,
      wear_error_s,
      compound_rule: pitwall.compoundWarning(seen, car, pit.chances),
      lap_times: this.lapTimes[car]!.slice(-6).map((t) => round(t, 3)),
    };
  }

  results(): Results {
    const result = classify(this.state);
    const where = (test: (r: (typeof result)[number]) => boolean) => result.flatMap((r, car) => (test(r) ? [car] : []));
    const winner = result.findIndex((r) => r.position === 1);
    const rows = result.map((r, car): ResultRow => {
      const finished = !r.retired && !r.disqualified;
      const times = this.lapTimes[car]!;
      return {
        car,
        position: finished ? r.position : null,
        grid: this.grid[car]!,
        laps: r.laps,
        gap_s: finished ? r.time_s - result[winner]!.time_s : null,
        retired: r.retired,
        disqualified: r.disqualified,
        stops: this.state.cars[car]!.stops,
        stints: this.stints[car]!.map((s) => ({ ...s, to_lap: s.to_lap || r.laps })),
        best_lap_s: times.length > 0 ? round(Math.min(...times), 3) : null,
      };
    });
    const table = lapTable(this.crossed);
    return {
      rows: rows.sort((a, b) => result[a.car]!.position - result[b.car]!.position),
      events: [...this.events],
      moments: keyMoments({
        names: this.params.cars.name,
        mine: this.mine,
        grid: this.grid,
        crossed: this.crossed,
        stops: this.stops,
        cautions: this.cautions,
        retired: where((r) => r.retired),
        disqualified: where((r) => r.disqualified),
        winner,
      }),
      gaps: this.gaps(),
      places: this.crossed.map((times, car) => [this.grid[car]!, ...times.map((_, i) => place(table, car, i + 1))]),
      cautions: this.cautions.map((c) => ({ ...c })),
    };
  }
}
