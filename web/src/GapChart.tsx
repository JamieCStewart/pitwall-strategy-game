import { memo, type KeyboardEvent, type PointerEvent, useEffect, useId, useRef, useState } from "react";
import type { Caution, SetupInfo } from "./api";
import { scale } from "./chart";

// Checked for colour-blind separation and contrast on the panel. Team colours would not do: both cars
// have the same one.
const COLOURS = ["#3987e5", "#d95926"];
const LEFT = 34;
const RIGHT = 44;
const TOP = 8;
const BOTTOM = 18;

interface Props {
  setup: SetupInfo;
  gaps: number[][];
  laps: number;
  cautions: Caution[];
  mine: number[];
  height?: number;
}

/** Seconds behind the leader at the end of each lap: the player's two cars against the rest. */
export const GapChart = memo(function GapChart({ setup, gaps, laps, cautions, mine, height = 170 }: Props) {
  const box = useRef<HTMLElement>(null);
  const clip = useId();
  const [width, setWidth] = useState(560);
  const [lap, setLap] = useState<number | null>(null);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(entry!.contentRect.width));
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, []);

  const done = Math.max(0, ...gaps.map((g) => g.length));
  const { top, ticks } = scale(gaps, mine);
  const x = (l: number) => LEFT + ((width - LEFT - RIGHT) * (l - 1)) / (laps - 1);
  const y = (gap: number) => TOP + ((height - TOP - BOTTOM) * gap) / top;
  const line = (car: number) => gaps[car]!.map((g, i) => `${i ? "L" : "M"}${x(i + 1)} ${y(g)}`).join("");
  const name = (car: number) => setup.cars[car]!.name;

  const ends = mine
    .filter((car) => gaps[car]!.length > 0)
    .map((car) => ({ car, l: gaps[car]!.length, at: y(gaps[car]!.at(-1)!) }));
  // Keep the two names apart when the cars run together.
  const [a, b] = ends;
  const close = a && b && Math.abs(a.at - b.at) < 13 && Math.abs(x(a.l) - x(b.l)) < 40;
  const nudge = (car: number) => {
    if (!close) return 0;
    const upper = a.at <= b.at ? a.car : b.car;
    const apart = (13 - Math.abs(a.at - b.at)) / 2;
    return car === upper ? -apart : apart;
  };

  const point = (e: PointerEvent<SVGSVGElement>) => {
    const at = e.clientX - e.currentTarget.getBoundingClientRect().left;
    const l = Math.round(1 + ((at - LEFT) / (width - LEFT - RIGHT)) * (laps - 1));
    setLap(done ? Math.min(done, Math.max(1, l)) : null);
  };
  const press = (e: KeyboardEvent) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (e.key === "Escape") setLap(null);
    if (!move || !done) return;
    e.preventDefault();
    setLap(Math.min(done, Math.max(1, (lap ?? done + (move < 0 ? 1 : 0)) + move)));
  };

  // At the chosen lap: the leader, the player's cars, and the cars either side of them.
  const order = lap
    ? gaps
        .map((g, car) => ({ car, gap: g[lap - 1] }))
        .filter((c): c is { car: number; gap: number } => c.gap !== undefined)
        .sort((p, q) => p.gap - q.gap)
    : [];
  const near = order
    .map((c, i) => ({ ...c, place: i + 1 }))
    .filter((_, i) => i === 0 || [i - 1, i, i + 1].some((j) => order[j] && mine.includes(order[j].car)));

  return (
    <figure className="gaps" ref={box}>
      <figcaption>
        <b>Seconds behind the leader</b>
        {mine.map((car, i) => (
          <span key={car}>
            <i style={{ background: COLOURS[i] }} />
            {name(car)}
          </span>
        ))}
        <span>
          <i style={{ background: "#56626e" }} />
          Others
        </span>
      </figcaption>
      <svg
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        tabIndex={0}
        role="img"
        aria-label={`Seconds behind the leader by lap. ${ends
          .map((e) => `${name(e.car)} ${gaps[e.car]!.at(-1)!.toFixed(1)} after lap ${e.l}`)
          .join(", ")}. Use the left and right arrows to read each lap.`}
        onPointerMove={point}
        onPointerLeave={() => setLap(null)}
        onKeyDown={press}
        onBlur={() => setLap(null)}
      >
        <clipPath id={clip}>
          <rect x={LEFT} y={0} width={Math.max(0, width - LEFT)} height={height - BOTTOM} />
        </clipPath>
        {cautions.map((c) => (
          <rect
            key={c.from_lap}
            className="caution"
            x={x(Math.max(1, c.from_lap - 0.5))}
            width={Math.max(2, x(Math.max(c.to_lap ?? done, c.from_lap) + 0.5) - x(c.from_lap))}
            y={TOP}
            height={height - TOP - BOTTOM}
          />
        ))}
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid" x1={LEFT} x2={width - RIGHT} y1={y(t)} y2={y(t)} />
            <text x={LEFT - 6} y={y(t) + 4} textAnchor="end">
              {t}
            </text>
          </g>
        ))}
        {[1, ...Array.from({ length: Math.floor(laps / 10) }, (_, i) => 10 * (i + 1))].map((l) => (
          <text key={l} x={x(l)} y={height - 4} textAnchor="middle">
            {l === 1 ? "Lap 1" : l}
          </text>
        ))}
        <g clipPath={`url(#${clip})`}>
          {gaps.map((_, car) => !mine.includes(car) && <path key={car} className="other" d={line(car)} />)}
          {mine.map((car, i) => (
            <path key={car} d={line(car)} stroke={COLOURS[i]} />
          ))}
        </g>
        {lap && <line className="cross" x1={x(lap)} x2={x(lap)} y1={TOP} y2={height - BOTTOM} />}
        {ends.map((e) => (
          <g key={e.car}>
            <circle className="end" cx={x(e.l)} cy={e.at} r={4} fill={COLOURS[mine.indexOf(e.car)]} />
            <text className="name" x={x(e.l) + 8} y={e.at + 4 + nudge(e.car)}>
              {name(e.car)}
            </text>
          </g>
        ))}
      </svg>
      {lap && (
        <div
          className="tip"
          style={x(lap) > width / 2 ? { right: width - x(lap) + 22 } : { left: x(lap) + 22 }}
        >
          <span>End of lap {lap}</span>
          {near.map((c) => (
            <div key={c.car}>
              <i style={{ background: COLOURS[mine.indexOf(c.car)] ?? "#56626e" }} />
              <b>{c.place === 1 ? "Leader" : `+${c.gap.toFixed(1)}`}</b>{" "}
              <span>
                P{c.place} {name(c.car)}
              </span>
            </div>
          ))}
        </div>
      )}
    </figure>
  );
});
