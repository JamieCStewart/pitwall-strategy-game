import { memo } from "react";
import type { SetupInfo, View } from "./api";
import { gap } from "./format";
import { Tyre } from "./Tyre";

export const Tower = memo(function Tower({ setup, view }: { setup: SetupInfo; view: View }) {
  const mine = new Set(view.mine.map((m) => m.car));
  return (
    <table className="tower">
      <caption className="hidden">Running order</caption>
      <thead>
        <tr>
          <th>P</th>
          <th>Car</th>
          <th className="num">Gap</th>
          <th className="num">Interval</th>
          <th>Tyre</th>
          <th className="num">Age</th>
          <th className="num">Stops</th>
        </tr>
      </thead>
      <tbody>
        {view.cars.map((c) => {
          const info = setup.cars[c.car]!;
          const colour = setup.teams.find((t) => t.id === info.team)?.colour;
          return (
            <tr key={c.car} className={`${mine.has(c.car) ? "own" : ""} ${c.out ? "out" : ""}`}>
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
                    className={c.dirty_air ? "dirty" : ""}
                    title={c.dirty_air ? "In dirty air: losing time behind the car ahead" : undefined}
                  >
                    {c.dirty_air && "≈ "}
                    {c.interval_s.toFixed(1)}
                  </span>
                )}
              </td>
              <td>{!c.out && <Tyre compound={c.compound} />}</td>
              <td className="num">{c.out ? "" : c.tyre_age}</td>
              <td className="num">{c.stops}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
});
