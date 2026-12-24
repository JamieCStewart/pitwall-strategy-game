import { expect, test } from "vitest";
import type { MyCar } from "./api";
import { addLaps, scale } from "./chart";
import { KEYS, orderFor } from "./keys";

const car = (n: number, state: MyCar["pit"]["state"], order = -1) => ({ car: n, order, pit: { state } }) as MyCar;

test("every key gives one order to one car", () => {
  const cars = [car(4, "open", 1), car(9, "open", 1)];
  expect(orderFor("e", cars)).toEqual({ car: 4, pit: 2 });
  expect(orderFor("U", cars)).toEqual({ car: 9, pit: 0 });
  expect(orderFor("p", cars)).toEqual({ car: 9, pit: "cancel" });
  expect(orderFor("a", cars)).toEqual({ car: 4, mode: 0 });
  expect(orderFor("x", cars)).toBeNull();
  const all = KEYS.flatMap((k) => [...k.pit, k.cancel, ...k.mode]);
  expect(new Set(all).size).toBe(14);
});

test("keys allow only what the buttons allow", () => {
  expect(orderFor("q", [car(4, "in_pit")])).toBeNull();
  expect(orderFor("r", [car(4, "open")])).toBeNull(); // nothing to cancel
  expect(orderFor("a", [car(4, "over")])).toBeNull();
});

test("laps are added once, even if an answer is repeated", () => {
  const laps: [number, number, number][] = [[0, 1, 0], [1, 1, 2.5]];
  const once = addLaps([[], []], laps);
  expect(once).toEqual([[0], [2.5]]);
  expect(addLaps(once, laps)).toEqual(once);
});

test("the chart fits the player's cars and not a car far behind", () => {
  expect(scale([[0, 0], [5, 31], [40, 400]], [1])).toEqual({ top: 40, ticks: [0, 10, 20, 30, 40] });
});
