import { useEffect, useRef, useState } from "react";
import type { Caution, ResultRow, SetupInfo } from "./api";
import { CAR_COLOURS, LETTERS } from "./format";

const LEFT = 30;
const RIGHT = 46;
const TOP = 12;
const BOTTOM = 22;

interface Props {
  setup: SetupInfo;
  places: number[][];
  rows: ResultRow[];
  laps: number;
  cautions: Caution[];
  mine: number[];
  /** A car picked out elsewhere on the page. */
  picked: number | null;
  onPick: (car: number | null) => void;
  height?: number;
}

/** Every car's place at the end of every lap, with the player's stops marked. */
export function PlacesChart({ setup, places, rows, laps, cautions, mine, picked, onPick, height = 400 }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(760);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(entry!.contentRect.width));
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, []);
  const x = (lap: number) => LEFT + ((width - LEFT - RIGHT) * lap) / laps;
  const y = (place: number) => TOP + ((height - TOP - BOTTOM) * (place - 1)) / (places.length - 1);
  const line = (car: number) => places[car]!.map((p, lap) => `${lap ? "L" : "M"}${x(lap)} ${y(p)}`).join("");
  const name = (car: number) => setup.cars[car]!.name;
  const colour = (car: number) => CAR_COLOURS[mine.indexOf(car)] ?? (car === picked ? "#eef2f5" : "#56636f");
  const rank = (car: number) => (car === picked ? 2 : mine.includes(car) ? 1 : 0);
  const order = places.map((_, car) => car).sort((a, b) => rank(a) - rank(b));
  const last = (car: number) => places[car]!.length - 1;
  const told = picked === null ? null : rows.find((r) => r.car === picked)!;

  return (
    <div className="places" ref={box}>
      <svg
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`Place at the end of each lap. ${mine
          .map((car) => `${name(car)} started P${places[car]![0]} and was P${places[car]!.at(-1)} after lap ${last(car)}`)
          .join(". ")}.`}
        onPointerLeave={() => onPick(null)}
      >
        {cautions.map((c) => (
          <rect
            key={c.from_lap}
            className="caution"
            x={x(c.from_lap - 1)}
            width={Math.max(3, x(c.to_lap ?? laps) - x(c.from_lap - 1))}
            y={TOP}
            height={height - TOP - BOTTOM}
          >
            <title>{c.kind === "vsc" ? "Virtual safety car" : "Safety car"}</title>
          </rect>
        ))}
        {[1, 5, 10, 15, 20].map((p) => (
          <g key={p}>
            <line className="grid" x1={LEFT} x2={width - RIGHT} y1={y(p)} y2={y(p)} />
            <text x={LEFT - 9} y={y(p) + 4} textAnchor="end">
              {p}
            </text>
          </g>
        ))}
        {Array.from({ length: Math.floor(laps / 10) + 1 }, (_, i) => 10 * i).map((lap) => (
          <text key={lap} x={x(lap)} y={height - 4} textAnchor="middle">
            {lap || "Grid"}
          </text>
        ))}
        {order.map((car) => (
          <g key={car} onPointerEnter={() => onPick(car)}>
            <path className="reach" d={line(car)} />
            <path d={line(car)} stroke={colour(car)} strokeWidth={rank(car) ? 2.5 : 1.2} />
            {(last(car) >= laps - 2 || rank(car) > 0) && (
              <text className={rank(car) ? "end own" : "end"} x={x(last(car)) + 7} y={y(places[car]!.at(-1)!) + 4}>
                {name(car)}
              </text>
            )}
          </g>
        ))}
        {rows
          .filter((r) => rank(r.car) > 0)
          .flatMap((r) =>
            r.stints.slice(1).map((s) => {
              const lap = Math.min(s.from_lap - 1, last(r.car));
              const letter = LETTERS[s.compound]!;
              return (
                <g key={`${r.car}-${s.from_lap}`} className={`stop tyre-${letter}`} transform={`translate(${x(lap)} ${y(places[r.car]![lap]!)})`}>
                  <title>{`${name(r.car)} stops on lap ${lap} for ${setup.compounds[s.compound]!.toLowerCase()}s`}</title>
                  <circle r={8} />
                  <text y={3.5} textAnchor="middle">
                    {letter}
                  </text>
                </g>
              );
            }),
          )}
      </svg>
      <p className="quiet">
        {told
          ? `${name(told.car)}: started P${told.grid}, ${
              told.retired ? `retired on lap ${told.laps + 1}` : told.position ? `finished P${told.position}` : "disqualified"
            }, stops on ${
              told.stints.length > 1
                ? `lap${told.stints.length > 2 ? "s" : ""} ${told.stints.slice(1).map((s) => s.from_lap - 1).join(", ")}`
                : "no lap"
            }`
          : "Circles are your stops. Point at any line, or a row below, to pick out that car."}
      </p>
    </div>
  );
}
