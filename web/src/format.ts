import type { TowerCar } from "./api";

export const LETTERS = ["S", "M", "H"];
export const MODES = ["Push", "Normal", "Conserve"];
/** The player's two cars, everywhere they appear. Team colours would not do, as both have the same one.
 * Checked for colour-blind separation and contrast on the panel. */
export const CAR_COLOURS = ["#2f9fe0", "#e0569f"];

export function lapTime(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${(seconds - 60 * minutes).toFixed(1).padStart(4, "0")}`;
}

/** A pace difference with its sign, always the same width. */
export function signed(seconds: number): string {
  const shown = Math.abs(seconds).toFixed(1);
  return shown === "0.0" ? "0.0" : `${seconds < 0 ? "−" : "+"}${shown}`;
}

export function gap(car: TowerCar): string {
  if (car.out) return "OUT";
  if (car.position === 1) return "Leader";
  if (car.laps_down > 0) return `+${car.laps_down} lap${car.laps_down > 1 ? "s" : ""}`;
  return `+${car.gap_s.toFixed(1)}`;
}
