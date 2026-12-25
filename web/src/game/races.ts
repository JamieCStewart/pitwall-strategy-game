// Takes the place of the server (src/f1game/api/app.py and store.py) in the hosted game: races run in
// this page, and are saved in this browser as the set-up and every order, which is enough to replay one.
import type { Advanced, Order, RaceStart, SetupInfo } from "../api";
import { data } from "./data";
import { type EngineOrder, Game, type Setup } from "./game";
import { CANCEL, NO_CHANGE } from "./state";

const PREFIX = "pitwall.race.";
const KEEP = 5;

interface Saved {
  setup: Setup;
  /** The game this race was played with. Another version may not replay it the same way. */
  version: string;
  created: number;
  step: number;
  orders: { step: number; order: EngineOrder }[];
}
const live = new Map<string, { game: Game; saved: Saved }>();

/** A race still plays if the browser refuses to store it, but a reload then loses it. */
function save(id: string, saved: Saved) {
  try {
    localStorage.setItem(PREFIX + id, JSON.stringify(saved));
  } catch {
    // Storage is full or turned off.
  }
}

function load(id: string): Saved | null {
  try {
    return JSON.parse(localStorage.getItem(PREFIX + id) ?? "null") as Saved | null;
  } catch {
    return null;
  }
}

/** Drop all but the latest few races. */
function tidy() {
  try {
    Object.keys(localStorage)
      .filter((key) => key.startsWith(PREFIX))
      .map((key) => ({ key, created: load(key.slice(PREFIX.length))?.created ?? 0 }))
      .sort((a, b) => b.created - a.created)
      .slice(KEEP)
      .forEach(({ key }) => localStorage.removeItem(key));
  } catch {
    // As above.
  }
}

function find(id: string) {
  const playing = live.get(id);
  if (playing) return playing;
  const saved = load(id);
  if (!saved) throw new Error("There is no such race.");
  if (saved.version !== __GAME_VERSION__)
    throw new Error("The game has changed since this race, so it cannot go on.");
  const game = new Game(saved.setup);
  game.replay(saved.step, saved.orders);
  const found = { game, saved };
  live.set(id, found);
  return found;
}

function describe(id: string, game: Game): RaceStart {
  const { track, team } = game.setup;
  return { id, track, team, progress: game.progress(), gaps: game.gaps(), view: game.view() };
}

export const getSetup = (): SetupInfo => data.setup;
export const getRace = (id: string) => describe(id, find(id).game);
export const getResults = (id: string) => find(id).game.results();

export function createRace(race: { track: string; team: string; tyres: number[] }): RaceStart {
  const [high, low] = crypto.getRandomValues(new Uint32Array(2)) as unknown as [number, number];
  const setup = { ...race, seed: (high % 2 ** 16) * 2 ** 32 + low };
  // Not randomUUID, which is missing on a plain http address.
  const id = setup.seed.toString(36);
  const saved = { setup, version: __GAME_VERSION__, created: Date.now(), step: 0, orders: [] };
  const game = new Game(setup);
  live.set(id, { game, saved });
  save(id, saved);
  tidy();
  return describe(id, game);
}

export function advance(
  id: string,
  request: { expected_step: number; steps: number; orders: Order[]; pause_on_caution: boolean },
): Advanced {
  const { game, saved } = find(id);
  const { step } = game.state;
  if (request.expected_step !== step) throw new Error(`The race is at step ${step}, not ${request.expected_step}.`);
  const orders = request.orders.map(({ car, pit, mode }): EngineOrder => [
    car,
    pit === "cancel" ? CANCEL : (pit ?? NO_CHANGE),
    mode ?? NO_CHANGE,
  ]);
  // Orders given while paused are carried out on the spot, so the player sees them stand.
  const steps = orders.length > 0 ? Math.max(request.steps, 1) : request.steps;
  const done = game.advance(steps, orders, request.pause_on_caution);
  saved.step = game.state.step;
  saved.orders.push(...orders.map((order) => ({ step, order })));
  save(id, saved);
  return { ...done, view: game.view() };
}
