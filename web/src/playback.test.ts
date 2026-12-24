import { expect, test } from "vitest";
import { chunk, Playback } from "./playback";

test("cars move evenly between steps and never past the last one", () => {
  const p = new Playback(10, [0, 1]);
  p.add(10, [
    [0.1, 1.2],
    [0.2, 1.4],
  ]);
  p.move(0.5);
  expect(p.progress()[0]).toBeCloseTo(0.05);
  p.move(1);
  expect(p.progress()[1]).toBeCloseTo(1.3);
  p.move(50);
  expect(p.at).toBe(12);
  expect(p.caughtUp).toBe(true);
  expect(p.progress()).toEqual([0.2, 1.4]);
});

test("old steps are dropped without a jump", () => {
  const p = new Playback(0, [0]);
  p.add(0, [[1], [2], [3]]);
  p.move(2.5);
  p.add(3, [[4]]);
  expect(p.progress()[0]).toBeCloseTo(2.5);
  p.move(1);
  expect(p.progress()[0]).toBeCloseTo(3.5);
});

test("steps with a gap are refused", () => {
  const p = new Playback(0, [0]);
  expect(() => p.add(4, [[1]])).toThrow();
});

test("chunks stay near a tenth of a second at every speed", () => {
  expect([1, 2, 4].map((s) => chunk(20, s))).toEqual([2, 4, 8]);
});

test("time never runs backwards", () => {
  const p = new Playback(5, [0.5]);
  p.move(-0.2);
  expect(p.at).toBe(5);
  expect(p.progress()).toEqual([0.5]);
});
