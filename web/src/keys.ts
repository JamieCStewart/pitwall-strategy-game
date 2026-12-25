import type { MyCar, Order } from "./api";

export interface CarKeys {
  pit: string[];
  cancel: string;
  mode: string[];
}

/** One hand for each car: the top row for tyres, the middle row for pace. */
export const KEYS: CarKeys[] = [
  { pit: ["Q", "W", "E"], cancel: "R", mode: ["A", "S", "D"] },
  { pit: ["U", "I", "O"], cancel: "P", mode: ["J", "K", "L"] },
];

/** Keys that change what is on screen, and never the race. */
export const VIEW_KEYS = { map: "T", strip: "G" };

/** The order a key gives, or null if it means nothing now. It allows only what the buttons do. */
export function orderFor(key: string, cars: MyCar[]): Order | null {
  const pressed = key.toUpperCase();
  for (const [i, mine] of cars.entries()) {
    const keys = KEYS[i]!;
    const { state } = mine.pit;
    if (state === "over") continue;
    const canStop = state === "open" || state === "missed";
    const pit = keys.pit.indexOf(pressed);
    if (pit >= 0) return canStop ? { car: mine.car, pit } : null;
    if (pressed === keys.cancel) return canStop && mine.order >= 0 ? { car: mine.car, pit: "cancel" } : null;
    const mode = keys.mode.indexOf(pressed);
    if (mode >= 0) return { car: mine.car, mode };
  }
  return null;
}
