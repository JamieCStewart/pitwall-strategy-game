import { beforeEach, expect, test, vi } from "vitest";

const stored = new Map<string, string>();
const storage = {
  getItem: (key: string) => stored.get(key) ?? null,
  setItem: (key: string, value: string) => {
    stored.set(key, value);
    Object.assign(storage, { [key]: value }); // Object.keys lists what is stored, as in a browser
  },
  removeItem: (key: string) => {
    stored.delete(key);
    delete (storage as Record<string, unknown>)[key];
  },
};
const NEW = { track: "Monza", team: "McLaren", tyres: [1, 2] };
/** The module afresh, as after a reload. */
const reload = () => {
  vi.resetModules();
  return import("./races");
};

beforeEach(() => {
  for (const key of [...stored.keys()]) storage.removeItem(key);
  vi.stubGlobal("localStorage", storage);
});

test("a reload carries on with the same race", async () => {
  let races = await reload();
  const { id, view } = races.createRace(NEW);
  let step = 0;
  let last = view;
  for (let i = 0; i < 40; i++) {
    const orders = i === 12 ? [{ car: view.mine[0]!.car, pit: 2, mode: 0 }] : [];
    last = races.advance(id, { expected_step: step, steps: 25, orders, pause_on_caution: false }).view;
    step = last.step;
  }
  races = await reload();
  const found = races.getRace(id);
  expect(found.view.step).toBe(step);
  expect(found.view).toEqual(last);
  expect(found.view.mine[0]!.mode).toBe(0);
});

test("a race from another version of the game is refused", async () => {
  let races = await reload();
  const { id } = races.createRace(NEW);
  const key = [...stored.keys()][0]!;
  storage.setItem(key, stored.get(key)!.replace(__GAME_VERSION__, "older"));
  races = await reload();
  expect(() => races.getRace(id)).toThrow("The game has changed");
  expect(() => races.getRace("none")).toThrow("There is no such race");
});

test("only the latest races are kept", async () => {
  const races = await reload();
  for (let i = 0; i < 8; i++) races.createRace(NEW);
  expect(stored.size).toBe(5);
});

test("a race can be played when the browser stores nothing", async () => {
  vi.stubGlobal("localStorage", undefined);
  const races = await reload();
  const { id } = races.createRace(NEW);
  const request = { expected_step: 0, steps: 5, orders: [], pause_on_caution: true };
  expect(races.advance(id, request).frames).toHaveLength(5);
  expect(() => races.advance(id, request)).toThrow("The race is at step 5");
});

test("nothing hidden is sent to the screen", async () => {
  const races = await reload();
  const race = races.createRace(NEW);
  const answer = races.advance(race.id, { expected_step: 0, steps: 5, orders: [], pause_on_caution: true });
  const text = JSON.stringify([race, answer]);
  for (const word of ["seed", "race_wear", "race_day", "caution_at", "retire_at", "status_until", "noise"])
    expect(text).not.toContain(word);
});
