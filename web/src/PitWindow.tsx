import { forwardRef, useImperativeHandle, useRef } from "react";
import type { MyCar, SetupInfo, View } from "./api";
import { CAR_COLOURS } from "./format";
import { arc, at, CENTRE, RADIUS, spread } from "./ring";
import type { MapHandle } from "./TrackMap";

const TRAILS = [RADIUS - 64, RADIUS - 44];
const NAMES = RADIUS + 21;

/** Names need more room at the top and bottom, where they sit side by side, than at the sides. */
const room = (turn: number) =>
  (13 + 17 * Math.cos(2 * Math.PI * turn) ** 2) / (2 * Math.PI * NAMES);

type Seen = Pick<View, "cars" | "status" | "lap_s"> & {
  mine: Pick<MyCar, "car" | "rejoin" | "order" | "pit">[];
};

function Call({ setup, mine, index, y }: { setup: SetupInfo; mine: Seen["mine"][number]; index: number; y: number }) {
  const { rejoin } = mine;
  const name = (car: number) => setup.cars[car]!.name;
  const parts = [];
  if (rejoin?.ahead != null) parts.push(`${rejoin.gap_ahead_s!.toFixed(1)} s behind ${name(rejoin.ahead)}`);
  if (rejoin?.behind != null) parts.push(`${rejoin.gap_behind_s!.toFixed(1)} s clear of ${name(rejoin.behind)}`);
  return (
    <g>
      <text className="call" x={CENTRE.x} y={y} fill={CAR_COLOURS[index]}>
        {name(mine.car)}{" "}
        {rejoin ? `rejoins P${rejoin.position}` : mine.pit.state === "in_pit" ? "in the pits" : "stays out"}
      </text>
      {parts.map((part, i) => (
        <text key={i} className={i === 0 && rejoin?.traffic ? "near traffic" : "near"} x={CENTRE.x} y={y + 15 + 14 * i}>
          {part}
        </text>
      ))}
    </g>
  );
}

/**
 * Every car on one lap, as a circle of time, with a ghost where each of the player's cars would come
 * out. The leader stays at the top, so that nothing moves unless a gap changes.
 */
export const PitWindow = forwardRef<MapHandle, { setup: SetupInfo; view: Seen; label?: string; caption?: boolean }>(
  function PitWindow({ setup, view, label = "Pit window", caption = true }, ref) {
    const dots = useRef<(SVGGElement | null)[]>([]);
    const names = useRef<(SVGTextElement | null)[]>([]);
    const links = useRef<(SVGLineElement | null)[]>([]);
    const ghosts = useRef<(SVGGElement | null)[]>([]);
    const now = useRef(view);
    now.current = view;
    const front = useRef({ place: -Infinity, slip: 0 });

    useImperativeHandle(ref, () => ({
      draw(progress) {
        const { cars, mine } = now.current;
        const running = cars.filter((c) => !c.out);
        const lead = Math.max(...running.map((c) => progress[c.car]!));
        // If the leader retires, turn the circle to the next car smoothly instead of jumping.
        const { place, slip } = front.current;
        const left = (place > lead ? slip + place - lead : slip) * 0.92;
        front.current = { place: lead, slip: left < 1e-4 ? 0 : left };
        const top = lead + front.current.slip;

        const turns = running.map((c) => top - progress[c.car]!);
        const spots = spread(turns, room);
        running.forEach((c, i) => {
          const [x, y] = at(turns[i]!, RADIUS);
          dots.current[c.car]?.setAttribute("transform", `translate(${x} ${y})`);
          const [nx, ny] = at(spots[i]!, NAMES);
          const text = names.current[c.car];
          const side = (nx - CENTRE.x) / NAMES;
          text?.setAttribute("x", String(nx));
          text?.setAttribute("y", String(ny + 4));
          text?.setAttribute("text-anchor", side < -0.25 ? "end" : side > 0.25 ? "start" : "middle");
          const link = links.current[c.car];
          const [x1, y1] = at(turns[i]!, RADIUS + 9);
          const [x2, y2] = at(spots[i]!, NAMES - 5);
          link?.setAttribute("x1", String(x1));
          link?.setAttribute("y1", String(y1));
          link?.setAttribute("x2", String(x2));
          link?.setAttribute("y2", String(y2));
        });
        mine.forEach((m, i) => {
          if (!m.rejoin) return;
          const from = top - progress[m.car]!;
          const to = from + m.rejoin.loss_laps;
          const [trail, inner, outer, ring] = ghosts.current[i]!.children;
          trail!.setAttribute("d", arc(from, to, TRAILS[i]!));
          for (const [line, turn] of [[inner!, from], [outer!, to]] as const) {
            const [x1, y1] = at(turn, TRAILS[i]!);
            const [x2, y2] = at(turn, RADIUS - 9);
            line.setAttribute("d", `M${x1} ${y1}L${x2} ${y2}`);
          }
          const [x, y] = at(to, RADIUS);
          ring!.setAttribute("transform", `translate(${x} ${y})`);
        });
      },
    }));

    const index = new Map(view.mine.map((m, i) => [m.car, i]));
    const step = view.lap_s > 100 ? 20 : 10;
    const marks = Array.from({ length: Math.ceil(view.lap_s / step) - 1 }, (_, i) => step * (i + 1)).filter(
      (s) => s < view.lap_s - step / 2,
    );
    const loss = view.mine.find((m) => m.rejoin)?.rejoin?.loss_s;
    const out = new Set(view.cars.filter((c) => c.out).map((c) => c.car));
    const lapped = new Set(view.cars.filter((c) => c.laps_down > 0 && !index.has(c.car)).map((c) => c.car));
    // The player's cars are drawn last, so that nothing hides them.
    const order = setup.cars.map((_, car) => car).sort((a, b) => +index.has(a) - +index.has(b));
    const lines = view.mine.map((m) => 1 + (m.rejoin ? +(m.rejoin.ahead !== null) + +(m.rejoin.behind !== null) : 0));
    const height = lines.reduce((sum, n) => sum + 15 + 14 * (n - 1), 0) + 12 * (lines.length - 1) + 20;
    let y = CENTRE.y - height / 2 + 12;
    const captionY = y;
    y += 22;

    return (
      <svg className={`window ${view.status}`} viewBox="0 0 480 424" role="img" aria-label={label}>
        <title>One turn is one lap, with the leader at the top. Cars race clockwise.</title>
        <circle className="band" cx={CENTRE.x} cy={CENTRE.y} r={RADIUS} />
        {marks.map((s) => {
          const [x1, y1] = at(s / view.lap_s, RADIUS - 11);
          const [x2, y2] = at(s / view.lap_s, RADIUS - 16);
          const [x, ty] = at(s / view.lap_s, RADIUS - 28);
          return (
            <g key={s} className="scale">
              <line x1={x1} y1={y1} x2={x2} y2={y2} />
              <text x={x} y={ty + 4}>
                {s} s
              </text>
            </g>
          );
        })}
        {view.mine.map((m, i) => (
          <g
            key={m.car}
            ref={(g) => {
              ghosts.current[i] = g;
            }}
            className={m.order >= 0 ? "ghost ordered" : "ghost"}
            stroke={CAR_COLOURS[i]}
            visibility={m.rejoin ? "visible" : "hidden"}
          >
            <path className="trail" />
            <path />
            <path />
            <circle r={10} />
          </g>
        ))}
        {order.map((car) => {
          const own = index.get(car);
          const info = setup.cars[car]!;
          return (
            <g key={car} className={lapped.has(car) ? "lapped" : ""} visibility={out.has(car) ? "hidden" : "visible"}>
              <line
                className="link"
                ref={(e) => {
                  links.current[car] = e;
                }}
              />
              <g
                ref={(e) => {
                  dots.current[car] = e;
                }}
              >
                <circle
                  className={own === undefined ? "car-dot" : "car-dot own"}
                  r={own === undefined ? 5.5 : 8}
                  fill={own === undefined ? setup.teams.find((t) => t.id === info.team)?.colour : CAR_COLOURS[own]}
                />
              </g>
              <text
                className={own === undefined ? "name" : "name own"}
                ref={(e) => {
                  names.current[car] = e;
                }}
              >
                {info.name}
              </text>
            </g>
          );
        })}
        <text className="caption" x={CENTRE.x} y={captionY}>
          {loss === undefined || !caption ? "" : `A stop now costs ${loss.toFixed(0)} s`}
        </text>
        {view.mine.map((m, i) => {
          const from = y;
          y += 15 + 14 * (lines[i]! - 1) + 12;
          return <Call key={m.car} setup={setup} mine={m} index={i} y={from} />;
        })}
      </svg>
    );
  },
);
