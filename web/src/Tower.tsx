import { memo, useLayoutEffect, useRef } from "react";
import type { SetupInfo, View } from "./api";
import { CAR_COLOURS, gap, signed } from "./format";
import { Tyre } from "./Tyre";

/** The pace, in seconds a lap, that fills a bar. */
const FULL = 1.5;

function Pace({ pace }: { pace: number | null }) {
  if (pace === null) return <span className="pace none">–</span>;
  const share = Math.min(1, Math.abs(pace) / FULL) * 50;
  return (
    <span className="pace">
      <span className="meter" aria-hidden="true">
        <i className={pace < 0 ? "quick" : "slow"} style={pace < 0 ? { left: "50%", width: `${share}%` } : { right: "50%", width: `${share}%` }} />
      </span>
      {signed(pace)}
    </span>
  );
}

export const Tower = memo(function Tower({ setup, view }: { setup: SetupInfo; view: View }) {
  const mine = view.mine.map((m) => m.car);
  const rows = useRef(new Map<number, HTMLTableRowElement>());
  const places = useRef(new Map<number, number>());
  // Slide a row to its new place, so that the eye can follow an overtake.
  useLayoutEffect(() => {
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    view.cars.forEach((c, i) => {
      const row = rows.current.get(c.car);
      const was = places.current.get(c.car);
      places.current.set(c.car, i);
      if (!row || was === undefined || was === i || still) return;
      row.animate([{ transform: `translateY(${(was - i) * row.offsetHeight}px)` }, { transform: "none" }], {
        duration: 260,
        easing: "ease-out",
      });
    });
  }, [view]);
  return (
    <table className="tower">
      <caption className="hidden">Running order</caption>
      <thead>
        <tr>
          <th className="num">P</th>
          <th>Car</th>
          <th className="num">Gap</th>
          <th className="num" title="Seconds to the car ahead. Amber means in dirty air, losing time.">
            Int
          </th>
          <th className="mid">Tyre</th>
          <th className="num" title="Laps on these tyres">
            Age
          </th>
          <th className="num" title="Stops made">
            Stop
          </th>
          <th className="num" title="Seconds a lap against the middle of the field, over up to 4 recent laps on these tyres">
            Pace
          </th>
        </tr>
      </thead>
      <tbody>
        {view.cars.map((c) => {
          const info = setup.cars[c.car]!;
          const own = mine.indexOf(c.car);
          const colour = own >= 0 ? CAR_COLOURS[own] : setup.teams.find((t) => t.id === info.team)?.colour;
          return (
            <tr
              key={c.car}
              ref={(e) => {
                if (e) rows.current.set(c.car, e);
              }}
              className={`${own >= 0 ? "own" : ""} ${c.out ? "out" : ""}`}
            >
              <td className="num">{c.position}</td>
              <td className="who">
                <i style={{ background: colour }} />
                {info.name}
              </td>
              <td className="num">{gap(c)}</td>
              <td className="num">
                {c.in_pit ? (
                  <b className="pit-tag">PIT</b>
                ) : c.out || c.interval_s === null ? (
                  ""
                ) : (
                  <span
                    className={c.dirty_air ? "dirty" : "quiet"}
                    title={c.dirty_air ? "In dirty air: losing time behind the car ahead" : undefined}
                  >
                    {c.dirty_air && "≈"}
                    {c.interval_s.toFixed(1)}
                  </span>
                )}
              </td>
              <td className="mid">{!c.out && <Tyre compound={c.compound} />}</td>
              <td className="num">{c.out ? "" : c.tyre_age}</td>
              <td className="num quiet">{c.stops}</td>
              <td className="num">{!c.out && <Pace pace={c.pace_s} />}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
});
