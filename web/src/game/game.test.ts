import { expect, test } from "vitest";
import { Game, type EngineOrder } from "./game";

/** Races recorded from the Python game by `uv run python -m f1game.export`. */
interface Recorded {
  setup: { track: string; team: string; tyres: number[]; seed: number };
  orders: [step: number, ...EngineOrder][];
  positions: number[][];
  stopped: [number, string][];
  views: unknown[];
  end: unknown;
  results: unknown;
}
const races = Object.values(import.meta.glob<Recorded>("./recorded/*.json", { eager: true, import: "default" }));
const CHUNK = 20;

/** The same in every part, apart from the last digits of a calculation. */
function same(got: unknown, wanted: unknown, where = "") {
  if (typeof wanted === "number" && typeof got === "number") {
    if (!(Math.abs(got - wanted) < 1e-4)) expect.fail(`${where}: ${got} is not ${wanted}`);
  } else if (typeof wanted === "object" && wanted !== null && typeof got === "object" && got !== null) {
    expect(Object.keys(got).sort(), where).toEqual(Object.keys(wanted).sort());
    for (const [key, value] of Object.entries(wanted))
      same((got as Record<string, unknown>)[key], value, `${where}.${key}`);
  } else if (got !== wanted) expect.fail(`${where}: ${String(got)} is not ${String(wanted)}`);
}

test("there is a recorded race for every track", () => expect(races).toHaveLength(7));

test.each(races)("the race at $setup.track is the same as in Python", (race) => {
  const game = new Game(race.setup);
  const waiting = [...race.orders];
  const [positions, views, stopped]: [number[][], unknown[], unknown[]] = [[], [], []];
  while (!game.over) {
    const { step } = game.state;
    if (step % 1000 === 0) views.push(game.view());
    const orders: EngineOrder[] = [];
    while (waiting[0]?.[0] === step) orders.push(waiting.shift()!.slice(1) as EngineOrder);
    const done = game.advance(CHUNK - (step % CHUNK), orders, false);
    if (done.stopped) stopped.push([game.state.step, done.stopped]);
    if (game.state.step % (10 * CHUNK) === 0) positions.push(game.progress());
  }
  expect(waiting).toEqual([]);
  same(positions, race.positions, "positions");
  same(stopped, race.stopped, "stopped");
  same(views, race.views, "views");
  same(game.view(), race.end, "end");
  same(game.results(), race.results, "results");
});
