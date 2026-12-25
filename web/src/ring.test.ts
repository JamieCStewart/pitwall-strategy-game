import { expect, test } from "vitest";
import { KEYS, VIEW_KEYS } from "./keys";
import { at, CENTRE, spread } from "./ring";

test("cars race clockwise with the leader at the top", () => {
  expect(at(0, 100)[0]).toBeCloseTo(CENTRE.x);
  expect(at(0, 100)[1]).toBeCloseTo(CENTRE.y - 100);
  expect(at(0.25, 100)[0]).toBeCloseTo(CENTRE.x - 100); // a quarter of a lap behind is on the left
});

test("names that have room stay beside their cars", () => {
  const out = spread([0, 0.2, 0.7], () => 0.05);
  [0, 0.2, 0.7].forEach((t, i) => expect(((out[i]! % 1) + 1) % 1).toBeCloseTo(t));
});

test("bunched names are spread evenly around their cars and keep their order", () => {
  const out = spread([0.3, 0.301, 0.302], () => 0.05);
  expect(out[1]! - out[0]!).toBeCloseTo(0.05);
  expect(out[2]! - out[1]!).toBeCloseTo(0.05);
  expect(out[1]).toBeCloseTo(0.301);
});

test("a group across the top of the circle is not split, and lapped cars wrap round", () => {
  const out = spread([0.0, 1.99, 0.01], () => 0.04).map((t) => ((t + 0.5) % 1) - 0.5);
  expect(out[0]! - out[1]!).toBeCloseTo(0.04);
  expect(out[2]! - out[0]!).toBeCloseTo(0.04);
});

test("a key that changes the view gives no order", () => {
  const orders = KEYS.flatMap((k) => [...k.pit, k.cancel, ...k.mode]);
  for (const key of Object.values(VIEW_KEYS)) expect(orders).not.toContain(key);
});
