import type { TowerCar } from "./api";

export const LETTERS = ["S", "M", "H"];
export const MODES = ["Push", "Normal", "Conserve"];

export function lapTime(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${(seconds - 60 * minutes).toFixed(1).padStart(4, "0")}`;
}

export function gap(car: TowerCar): string {
  if (car.out) return "OUT";
  if (car.position === 1) return "Leader";
  if (car.laps_down > 0) return `+${car.laps_down} lap${car.laps_down > 1 ? "s" : ""}`;
  return `+${car.gap_s.toFixed(1)}`;
}
