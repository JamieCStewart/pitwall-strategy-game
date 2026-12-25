import { type CSSProperties, forwardRef, useImperativeHandle, useMemo, useRef } from "react";
import type { SetupInfo, Status, Track, View } from "./api";
import { CAR_COLOURS } from "./format";

export interface MapHandle {
  draw(progress: number[]): void;
}

const MARGIN = 22;
const LANE = 10; // how far the drawn pit lane sits inside the track
const units = new WeakMap<Track, number>();

/** Metres to a pixel when the panel is at its usual size, so that marks look alike on every track. */
function unit(track: Track): number {
  let u = units.get(track);
  if (u === undefined) {
    const [w, h] = [0, 1].map((i) => {
      const along = track.points.map((p) => p[i]!);
      return Math.max(...along) - Math.min(...along);
    });
    u = Math.max(w! / (540 - 2 * MARGIN), h! / (360 - 2 * MARGIN));
    units.set(track, u);
  }
  return u;
}

/** A place on the outline. Points are equal times apart, so cars slow down where they bunch up. */
export function place(track: Track, progress: number, inPit: boolean): [number, number] {
  const n = track.points.length;
  const lap = ((progress % 1) + 1) % 1;
  const i = Math.floor(lap * n);
  const part = lap * n - i;
  const a = track.points[i % n]!;
  const b = track.points[(i + 1) % n]!;
  const x = a[0] + (b[0] - a[0]) * part;
  const y = a[1] + (b[1] - a[1]) * part;
  if (!inPit) return [x, y];
  // Ease into the lane and out again.
  const since = lap >= track.pit_entry ? lap - track.pit_entry : lap + 1 - track.pit_entry;
  const left = 1 + track.pit_exit - track.pit_entry - since;
  const aside = LANE * unit(track) * Math.min(1, Math.max(0, Math.min(since, left) / 0.012));
  const length = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
  return [x - ((b[1] - a[1]) / length) * aside, y + ((b[0] - a[0]) / length) * aside];
}

interface Props {
  track: Track;
  setup: SetupInfo;
  view: View;
  status: Status;
}

export const TrackMap = forwardRef<MapHandle, Props>(function TrackMap(
  { track, setup, view, status },
  ref,
) {
  const dots = useRef<(SVGGElement | null)[]>([]);
  const ghosts = useRef<(SVGGElement | null)[]>([]);
  const safetyCar = useRef<SVGGElement | null>(null);
  const now = useRef(view);
  now.current = view;

  const { outline, lane, box, entry, line } = useMemo(() => {
    const xs = track.points.map((p) => p[0]);
    const ys = track.points.map((p) => p[1]);
    const margin = MARGIN * unit(track);
    const [left, top] = [Math.min(...xs) - margin, Math.min(...ys) - margin];
    const length = 1 + track.pit_exit - track.pit_entry;
    const lanePoints = Array.from({ length: 41 }, (_, i) =>
      place(track, track.pit_entry + (length * i) / 40, true),
    );
    return {
      outline: track.points.map((p) => p.join(",")).join(" "),
      lane: lanePoints.map((p) => p.join(",")).join(" "),
      box: `${left} ${top} ${Math.max(...xs) + margin - left} ${Math.max(...ys) + margin - top}`,
      entry: place(track, track.pit_entry, false),
      line: place(track, 0, false),
    };
  }, [track]);

  useImperativeHandle(ref, () => ({
    draw(progress) {
      const cars = now.current.cars;
      let front = -Infinity;
      for (const c of cars) {
        const p = progress[c.car]!;
        const [x, y] = place(track, p, c.in_pit);
        dots.current[c.car]?.setAttribute("transform", `translate(${x} ${y})`);
        if (!c.out && !c.in_pit) front = Math.max(front, p);
      }
      // The higher car has its name above and the other below, so that they never overlap.
      const heights = now.current.mine.map((m) => place(track, progress[m.car]!, m.pit.state === "in_pit")[1]);
      now.current.mine.forEach((m, i) => {
        const upper = heights[i]! < heights[1 - i]! || (heights[i] === heights[1 - i] && i === 0);
        dots.current[m.car]?.querySelector("text")?.setAttribute("y", String((upper ? -11 : 20) * unit(track)));
        if (!m.rejoin) return;
        const [gx, gy] = place(track, progress[m.car]! - m.rejoin.loss_laps, false);
        ghosts.current[i]?.setAttribute("transform", `translate(${gx} ${gy})`);
      });
      const [x, y] = place(track, front + 0.012, false);
      safetyCar.current?.setAttribute("transform", `translate(${x} ${y})`);
    },
  }));

  const index = new Map(view.mine.map((m, i) => [m.car, i]));
  const mine = new Set(index.keys());
  const leader = view.cars[0]?.car;
  const u = unit(track);
  // My cars are drawn last, so that nothing hides them.
  const order = setup.cars.map((_, car) => car).sort((a, b) => +mine.has(a) - +mine.has(b));
  const out = new Set(view.cars.filter((c) => c.out).map((c) => c.car));

  return (
    <svg className={`map ${status}`} viewBox={box} style={{ "--u": u } as CSSProperties} role="img" aria-label={`Track map of ${track.name}`}>
      <polygon className="kerb" points={outline} />
      <polygon className="road" points={outline} />
      <polyline className="lane" points={lane} />
      <circle className="line" cx={line[0]} cy={line[1]} r={3 * u} />
      <text className="mark" x={line[0] - 8 * u} y={line[1] + 12 * u} textAnchor="end">
        Finish
      </text>
      <circle className="entry" cx={entry[0]} cy={entry[1]} r={3.5 * u} />
      <text className="mark entry-text" x={entry[0] - 8 * u} y={entry[1] - 7 * u} textAnchor="end">
        Pit entry
      </text>
      {order.map((car) => {
        const info = setup.cars[car]!;
        const team = setup.teams.find((t) => t.id === info.team);
        const own = mine.has(car);
        return (
          <g
            key={car}
            ref={(g) => {
              dots.current[car] = g;
            }}
            className={own ? "dot own" : "dot"}
            visibility={out.has(car) ? "hidden" : "visible"}
          >
            <title>{info.name}</title>
            <circle r={(own ? 7 : 4.5) * u} fill={CAR_COLOURS[index.get(car) ?? -1] ?? team?.colour} />
            {(own || car === leader) && (
              <text y={-10 * u} textAnchor="middle">
                {info.name}
              </text>
            )}
          </g>
        );
      })}
      {view.mine.map((m, i) => (
        <g
          key={m.car}
          ref={(g) => {
            ghosts.current[i] = g;
          }}
          className="ghost"
          stroke={CAR_COLOURS[i]}
          visibility={m.rejoin ? "visible" : "hidden"}
        >
          <title>{`Where ${setup.cars[m.car]!.name} would be after a stop`}</title>
          <circle r={9 * u} />
          <text y={3.5 * u} textAnchor="middle">
            {m.rejoin && `P${m.rejoin.position}`}
          </text>
        </g>
      ))}
      <g ref={safetyCar} className="sc" visibility={status === "safety_car" ? "visible" : "hidden"}>
        <rect x={-9 * u} y={-6 * u} width={18 * u} height={12 * u} rx={3 * u} />
        <text y={3.5 * u} textAnchor="middle">
          SC
        </text>
      </g>
    </svg>
  );
});
