/** The pit window's geometry. Places are in turns behind the leader: one turn is one lap. */

export const CENTRE = { x: 240, y: 212 };
export const RADIUS = 164;

/** A point some turns behind the leader, who is at the top. Cars race clockwise. */
export function at(turns: number, radius: number): [number, number] {
  const angle = -Math.PI / 2 - 2 * Math.PI * turns;
  return [CENTRE.x + radius * Math.cos(angle), CENTRE.y + radius * Math.sin(angle)];
}

/** An arc running back from one place to another. */
export function arc(from: number, to: number, radius: number): string {
  const [x1, y1] = at(from, radius);
  const [x2, y2] = at(to, radius);
  const length = (((to - from) % 1) + 1) % 1;
  return `M${x1} ${y1}A${radius} ${radius} 0 ${length > 0.5 ? 1 : 0} 0 ${x2} ${y2}`;
}

/**
 * Where to write each name so that none overlap: as near as possible to its car, in the same order.
 * `room` is the space a name needs at a given place. Takes and gives turns, in any order.
 */
export function spread(turns: number[], room: (turn: number) => number): number[] {
  if (turns.length < 2) return [...turns];
  const wrapped = turns.map((t) => ((t % 1) + 1) % 1);
  const order = wrapped.map((_, i) => i).sort((a, b) => wrapped[a]! - wrapped[b]!);
  // Open the circle at its widest gap, so that names never need to pass the opening.
  let first = 0;
  let widest = -1;
  order.forEach((car, i) => {
    const before = i ? wrapped[order[i - 1]!]! : wrapped[order.at(-1)!]! - 1;
    if (wrapped[car]! - before > widest) [widest, first] = [wrapped[car]! - before, i];
  });
  const line = [...order.slice(first), ...order.slice(0, first)];
  const start = wrapped[line[0]!]!;
  const want = line.map((car) => (wrapped[car]! - start + 1) % 1);
  // Neighbours that are too close become a group, centred on where its cars are.
  const offset: number[] = [];
  want.forEach((w, i) => offset.push(i ? offset[i - 1]! + room(start + (want[i - 1]! + w) / 2) : 0));
  const groups: { sum: number; n: number }[] = [];
  want.forEach((w, i) => {
    let group = { sum: w - offset[i]!, n: 1 };
    while (groups.length && groups.at(-1)!.sum / groups.at(-1)!.n > group.sum / group.n) {
      const last = groups.pop()!;
      group = { sum: last.sum + group.sum, n: last.n + group.n };
    }
    groups.push(group);
  });
  const out = new Array<number>(turns.length);
  let i = 0;
  for (const { sum, n } of groups)
    for (let k = 0; k < n; k++, i++) out[line[i]!] = start + sum / n + offset[i]!;
  return out;
}
