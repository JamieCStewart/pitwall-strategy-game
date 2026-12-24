/** Add newly finished laps to each car's gaps. */
export function addLaps(gaps: number[][], laps: [number, number, number][]): number[][] {
  const out = [...gaps];
  for (const [car, lap, gap] of laps) {
    // A repeated answer brings laps that are already there.
    if (out[car]!.length < lap) out[car] = [...out[car]!, gap];
  }
  return out;
}

const STEPS = [5, 10, 20, 30, 60, 120];

/** The largest gap to draw, and the gridlines. It fits the player's cars, not the last car. */
export function scale(gaps: number[][], mine: number[]): { top: number; ticks: number[] } {
  const most = Math.max(20, ...mine.flatMap((car) => gaps[car]!));
  const step = STEPS.find((s) => (most * 1.1) / s <= 5) ?? 240;
  const top = Math.ceil((most * 1.1) / step) * step;
  return { top, ticks: Array.from({ length: top / step + 1 }, (_, i) => i * step) };
}
