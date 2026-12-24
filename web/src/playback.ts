/**
 * Plays the server's steps smoothly. The server gives every car's place at each half second of the
 * race; this moves between those places at the screen's own rate, and never past the last one.
 */
export class Playback {
  private frames: number[][];
  private first: number;
  /** The step now on screen, counting part steps. */
  at: number;

  constructor(step: number, progress: number[]) {
    this.frames = [progress];
    this.first = step;
    this.at = step;
  }

  /** The last step the server has decided. */
  get last(): number {
    return this.first + this.frames.length - 1;
  }

  get caughtUp(): boolean {
    return this.at >= this.last;
  }

  /** Add the steps that follow `from`. */
  add(from: number, frames: number[][]): void {
    if (from !== this.last) throw new Error(`steps after ${from} do not follow ${this.last}`);
    this.frames.push(...frames);
    const done = Math.floor(this.at) - this.first;
    if (done > 0) {
      this.frames.splice(0, done);
      this.first += done;
    }
  }

  move(steps: number): void {
    // A frame can be stamped a moment before the clock started, so time may seem to run backwards.
    this.at = Math.min(this.at + Math.max(0, steps), this.last);
  }

  /** Laps covered by each car at this instant. */
  progress(): number[] {
    const i = Math.floor(this.at) - this.first;
    const before = this.frames[i] ?? [];
    const after = this.frames[i + 1] ?? before;
    const part = this.at % 1;
    return before.map((p, car) => p + ((after[car] ?? p) - p) * part);
  }
}

/** Steps to ask for at once: about a tenth of a second on screen, so that orders act quickly. */
export function chunk(stepsPerSecond: number, speed: number): number {
  return Math.max(1, Math.round((stepsPerSecond * speed) / 10));
}
