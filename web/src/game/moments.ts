// The moments that decided a race (SPEC 8.1). As src/f1game/api/moments.py.
import type { Caution, Moment } from "../api";
import { COMPOUNDS } from "./state";

const [MOST, CLOSE_S, NEARBY_LAPS] = [8, 5, 8] as const;

export interface Stop {
  car: number;
  /** The lap it finished in the pits. */
  lap: number;
  compound: number;
  /** Which caution it was made under, if any. */
  caution: number | null;
}
/** Everything the moments are worked out from. */
export interface Story {
  names: string[];
  mine: number[];
  grid: number[];
  /** When each car finished each lap, in race seconds. */
  crossed: number[][];
  stops: Stop[];
  cautions: Caution[];
  retired: number[];
  disqualified: number[];
  winner: number;
}
type Weighed = Moment & { weight: number };
/** When each car finished each lap, by car and lap. Lap 0 is the start; infinite if never. */
type LapTable = number[][];

const longest = (crossed: number[][]) => Math.max(0, ...crossed.map((c) => c.length));

export function lapTable(crossed: number[][]): LapTable {
  const laps = longest(crossed);
  return crossed.map((times) => [0, ...times, ...Array<number>(laps - times.length).fill(Infinity)]);
}

/** When the first car finished each lap, from lap 0. */
export function firstAcross(table: LapTable): number[] {
  return table[0]!.map((_, lap) => Math.min(...table.map((row) => row[lap]!)));
}

export const place = (table: LapTable, car: number, lap: number) =>
  table.filter((row) => row[lap]! < table[car]![lap]!).length + 1;

const listed = (words: string[]) =>
  words.length === 1 ? words[0]! : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;

export function keyMoments(story: Story): Moment[] {
  const table = lapTable(story.crossed);
  const { moment, told } = lead(story, table);
  const found = [moment, ...cautions(story, table)];
  for (const car of story.mine) {
    const name = story.names[car]!;
    found.push(...start(story, table, car), ...stops(story, table, car), ...passes(story, table, car, told));
    if (story.retired.includes(car))
      found.push({ lap: story.crossed[car]!.length + 1, kind: "retired", text: `${name} retires`, car, weight: 20 });
    if (story.disqualified.includes(car)) {
      const text = `${name} is disqualified for using only one compound`;
      found.push({ lap: longest(story.crossed), kind: "warning", text, car, weight: 20 });
    }
  }
  return found
    .sort((a, b) => b.weight - a.weight)
    .slice(0, MOST)
    .sort((a, b) => a.lap - b.lap)
    .map(({ weight: _, ...shown }) => shown);
}

const stopped = (story: Story, car: number, first: number, last: number) =>
  story.stops.some((s) => s.car === car && first <= s.lap && s.lap <= last);

/** How the race was won, and the two cars involved if it was by a pass on track. */
function lead({ names, winner, ...story }: Story, table: LapTable): { moment: Weighed; told: number[] } {
  const leaders = firstAcross(table).map((first, lap) => table.findIndex((row) => row[lap] === first)).slice(1);
  const tell = (lap: number, text: string, told: number[] = []) => ({
    moment: { lap, kind: "lead", text: `${names[winner]} ${text}`, car: winner, weight: 10 },
    told,
  });
  const lap = leaders.findLastIndex((car) => car !== winner) + 1; // the last lap that somebody else led
  if (lap === 0) return tell(1, "leads every lap");
  const before = leaders[lap - 1]!;
  if (lap === leaders.length) return tell(lap, `inherits the win from ${names[before]}`);
  const for_good = "takes the lead for good,";
  if (story.retired.includes(before) && story.crossed[before]!.length <= lap + 1)
    return tell(lap + 1, `${for_good} as ${names[before]} retires`);
  if (stopped({ names, winner, ...story }, before, lap, lap + 1))
    return tell(lap + 1, `${for_good} as ${names[before]} stops`);
  return tell(lap + 1, `${for_good} getting past ${names[before]} on track`, [winner, before]);
}

function cautions(story: Story, table: LapTable): Weighed[] {
  const out: Weighed[] = [];
  const last = longest(story.crossed);
  story.cautions.forEach((caution, i) => {
    const title = { safety_car: "Safety car", vsc: "Virtual safety car" }[caution.kind];
    const took = new Set(story.stops.filter((s) => s.caution === i).map((s) => s.car));
    if (took.size === 0) return;
    const words = [`${title}: ${took.size} car${took.size > 1 ? "s" : ""} stopped cheaply.`];
    const before = Math.max(caution.from_lap - 1, 0);
    const after = Math.min((caution.to_lap || last) + 1, last);
    for (const car of story.mine) {
      if (story.crossed[car]!.length < after) continue;
      const did = took.has(car) ? "stopped" : "stayed out";
      const was = before ? place(table, car, before) : story.grid[car]!;
      const now = place(table, car, after);
      words.push(`${story.names[car]} ${did}: ${was !== now ? `P${was} to P${now}` : `still P${now}`}.`);
    }
    const weight = 8 + took.size / 4;
    out.push({ lap: caution.from_lap, kind: caution.kind, text: words.join(" "), car: null, weight });
  });
  return out;
}

function start(story: Story, table: LapTable, car: number): Weighed[] {
  if (story.crossed[car]!.length === 0) return [];
  const gained = story.grid[car]! - place(table, car, 1);
  const places = Math.abs(gained);
  if (places < 2) return [];
  const text = `${story.names[car]} ${gained > 0 ? "gains" : "loses"} ${places} places on the first lap`;
  return [{ lap: 1, kind: gained > 0 ? "gain" : "loss", text, car, weight: places }];
}

/** Places that changed hands because two cars stopped at different times. */
function stops(story: Story, table: LapTable, car: number): Weighed[] {
  const out: Weighed[] = [];
  const last = longest(story.crossed);
  const by = (who: number) => story.stops.filter((s) => s.car === who);
  by(car).forEach((stop, n) => {
    const won = new Map<string, { good: boolean; rivals: string[] }>();
    story.names.forEach((name, rival) => {
      const other = by(rival)[n];
      if (rival === car || !other) return;
      const first = Math.min(stop.lap, other.lap) - 1;
      const end = Math.max(stop.lap, other.lap) + 2;
      if (Math.abs(stop.lap - other.lap) > NEARBY_LAPS || first < 1 || end > last) return;
      if (stop.caution !== null || other.caution !== null) return; // told with the caution
      const before = table[rival]![first]! - table[car]![first]!;
      const after = table[rival]![end]! - table[car]![end]!;
      if (!Number.isFinite(after) || !(Math.abs(before) <= CLOSE_S) || before * after >= 0) return;
      const good = after > 0;
      const sooner = stop.lap < other.lap;
      let how = good ? "beats" : "is beaten by";
      if (stop.lap !== other.lap) {
        if (good) how = sooner ? "undercuts" : "stays out longer and jumps";
        else how = sooner ? "loses out to the later stop of" : "is undercut by";
      }
      if (!won.has(how)) won.set(how, { good, rivals: [] });
      won.get(how)!.rivals.push(name);
    });
    for (const [how, { good, rivals }] of won) {
      const text = `${story.names[car]} stops for ${COMPOUNDS[stop.compound]}s and ${how} ${listed(rivals)}`;
      out.push({ lap: stop.lap, kind: good ? "gain" : "loss", text, car, weight: 4 + rivals.length });
    }
  });
  return out;
}

/** Places won or lost for good on track, gathered by stint, unless already `told`. */
function passes(story: Story, table: LapTable, car: number, told: number[]): Weighed[] {
  const groups = new Map<string, { stint: number; lost: boolean; passes: { lap: number; rival: number }[] }>();
  const own = story.stops.filter((s) => s.car === car);
  const end = story.crossed[car]!.length;
  story.names.forEach((_, rival) => {
    if (rival === car || story.retired.includes(rival)) return;
    const laps = Math.min(end, story.crossed[rival]!.length);
    const ahead = Array.from({ length: laps }, (_, i) => table[rival]![i + 1]! < table[car]![i + 1]!);
    const change = ahead.findLastIndex((now, i) => i > 0 && now !== ahead[i - 1]);
    if (change < 0) return;
    const lap = change + 1; // the first lap finished in the final order
    if (stopped(story, car, lap - 2, lap + 1) || stopped(story, rival, lap - 2, lap + 1)) return;
    const stint = own.filter((s) => s.lap < lap).length;
    const lost = ahead.at(-1)!;
    const key = `${stint} ${lost}`;
    if (!groups.has(key)) groups.set(key, { stint, lost, passes: [] });
    groups.get(key)!.passes.push({ lap, rival });
  });
  const out: Weighed[] = [];
  for (const { stint, lost, passes } of groups.values()) {
    if (passes.length === 1 && told.includes(car) && told.includes(passes[0]!.rival)) continue;
    passes.sort((a, b) => a.lap - b.lap || a.rival - b.rival);
    const [lap, until] = [passes[0]!.lap, passes.at(-1)!.lap];
    const age = until - (stint ? own[stint - 1]!.lap : 0);
    const rivals = listed(passes.map((p) => story.names[p.rival]!));
    const by = until > lap ? ` by lap ${until}` : "";
    const text = `${story.names[car]} ${lost ? "is passed by" : "passes"} ${rivals}${by}, on tyres ${age} laps old`;
    const weight = (lap > end - 10 ? 1.5 : 1) * (1 + passes.length);
    out.push({ lap, kind: lost ? "loss" : "gain", text, car, weight });
  }
  return out;
}
