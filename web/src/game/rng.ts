// Random numbers looked up by what they are for, exactly as in src/f1game/engine/rng.py.

export const RACE_DAY = [1, 2] as const;
export const [LAP_1_GAIN, LAP_1_TIE, LAP_SHAPE, SLOW_LAP, SLOW_SIZE] = [3, 4, 5, 6, 7] as const;
export const [RETIRE, RETIRE_AT, PASS, PASS_AT] = [8, 9, 10, 11] as const;
export const [STOP_TIME, SLOW_STOP, SLOW_STOP_TIME] = [12, 13, 14] as const;
/** Each uses two, for safety car and VSC. */
export const [CAUTION, CAUTION_AT, CAUTION_LENGTH] = [15, 17, 19] as const;
export const SETTLE = 21;
export const RACE_WEAR = [22, 23] as const;

const MASK = (1n << 64n) - 1n;

/** The SplitMix64 finaliser. */
function mix(x: bigint): bigint {
  x = (x + 0x9e3779b97f4a7c15n) & MASK;
  x = ((x ^ (x >> 30n)) * 0xbf58476d1ce4e5b9n) & MASK;
  x = ((x ^ (x >> 27n)) * 0x94d049bb133111ebn) & MASK;
  return x ^ (x >> 31n);
}

/** A number from 0 up to 1. */
export function uniform(seed: number, purpose: number, lap: number, car: number): number {
  let x = mix(BigInt(seed));
  for (const part of [purpose, lap, car]) x = mix(x ^ BigInt(part));
  return Number(x >> 11n) * 2 ** -53;
}

export function normal(seed: number, purposes: readonly [number, number], lap: number, car: number): number {
  const [a, b] = [uniform(seed, purposes[0], lap, car), uniform(seed, purposes[1], lap, car)];
  return Math.sqrt(-2 * Math.log1p(-a)) * Math.cos(2 * Math.PI * b);
}
