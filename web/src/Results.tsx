import { useEffect, useState } from "react";
import { getResults, type ResultRow, type Results as ResultsData, type SetupInfo } from "./api";
import { CAR_COLOURS, lapTime, LETTERS } from "./format";
import { GapChart } from "./GapChart";
import { PlacesChart } from "./PlacesChart";
import { Tabs } from "./Tabs";

interface Props {
  id: string;
  setup: SetupInfo;
  track: string;
  laps: number;
  mine: number[];
  onAgain: () => void;
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

function outcome(r: ResultRow, laps: number): string {
  if (r.retired) return `Out, lap ${r.laps + 1}`;
  if (r.disqualified) return "Disqualified";
  if (r.position === 1) return "Winner";
  return r.laps < laps ? `+${plural(laps - r.laps, "lap")}` : `+${r.gap_s!.toFixed(1)}`;
}

function Change({ row }: { row: ResultRow }) {
  if (row.position === null) return <></>;
  const gained = row.grid - row.position;
  if (gained === 0) return <span className="quiet">=</span>;
  return (
    <span className={gained > 0 ? "up" : "down"} aria-label={`${plural(Math.abs(gained), "place")} ${gained > 0 ? "gained" : "lost"}`}>
      {gained > 0 ? "▲" : "▼"} {Math.abs(gained)}
    </span>
  );
}

function MyResult({ row, name, colour, laps, lead }: { row: ResultRow; name: string; colour: string; laps: number; lead: number | null }) {
  const moved = row.position === null ? 0 : row.grid - row.position;
  let how = `${row.gap_s?.toFixed(1)} s behind the winner`;
  if (row.retired) how = `Retired on lap ${row.laps + 1}`;
  else if (row.disqualified) how = "Disqualified for using only one compound";
  else if (row.position === 1) how = lead === null ? "Won" : `Won by ${lead.toFixed(1)} s`;
  else if (row.laps < laps) how = `${plural(laps - row.laps, "lap")} down`;
  return (
    <section className="mine" style={{ borderTopColor: colour }} aria-label={`${name} result`}>
      <b className="big">{row.position ? `P${row.position}` : row.retired ? "OUT" : "DSQ"}</b>
      <div>
        <h2>
          <i style={{ background: colour }} />
          {name}
        </h2>
        <p>{how}</p>
        <p className="quiet">
          Started P{row.grid}
          {row.position !== null &&
            (moved === 0 ? ", same place" : `, ${plural(Math.abs(moved), "place")} ${moved > 0 ? "gained" : "lost"}`)}
          . {plural(row.stops, "stop")}.
        </p>
      </div>
    </section>
  );
}

export function Results({ id, setup, track, laps, mine, onAgain }: Props) {
  const [results, setResults] = useState<ResultsData | null>(null);
  const [problem, setProblem] = useState("");
  const [chart, setChart] = useState<"places" | "gaps">("places");
  const [picked, setPicked] = useState<number | null>(null);
  useEffect(() => {
    getResults(id).then(setResults, (error: Error) => setProblem(error.message));
  }, [id]);
  if (!results) return <p className="problem">{problem}</p>;

  const { rows } = results;
  const name = (car: number) => setup.cars[car]!.name;
  const colour = (car: number) =>
    CAR_COLOURS[mine.indexOf(car)] ?? setup.teams.find((t) => t.id === setup.cars[car]!.team)!.colour;
  const second = rows.find((r) => r.position === 2);
  const best = Math.min(...rows.map((r) => r.best_lap_s ?? Infinity));
  return (
    <main className="results">
      <header>
        <h1>
          {track} <span className="quiet">{laps} laps</span>
        </h1>
        <button className="go" autoFocus onClick={onAgain}>
          New race
        </button>
      </header>
      <div className="outcome">
        {mine.map((car, i) => (
          <MyResult
            key={car}
            row={rows.find((r) => r.car === car)!}
            name={name(car)}
            colour={CAR_COLOURS[i]!}
            laps={laps}
            lead={second && second.laps === laps ? second.gap_s : null}
          />
        ))}
        <section className="podium" aria-label="Podium">
          {[2, 1, 3].map((place) => {
            const row = rows.find((r) => r.position === place);
            return (
              row && (
                <div key={place} className={`step-${place}`}>
                  <b>{name(row.car)}</b>
                  <span style={{ borderTopColor: colour(row.car) }}>{place}</span>
                </div>
              )
            );
          })}
        </section>
      </div>
      <div className="story">
        <section className="panel">
          <Tabs
            label="Chart"
            tabs={[
              ["places", "Places by lap"],
              ["gaps", "Gaps by lap"],
            ]}
            chosen={chart}
            onChoose={setChart}
          />
          {chart === "places" ? (
            <PlacesChart
              setup={setup}
              places={results.places}
              rows={rows}
              laps={laps}
              cautions={results.cautions}
              mine={mine}
              picked={picked}
              onPick={setPicked}
              height={376}
            />
          ) : (
            <GapChart setup={setup} gaps={results.gaps} laps={laps} cautions={results.cautions} mine={mine} height={382} />
          )}
        </section>
        <section className="panel">
          <h2>What decided it</h2>
          <ol className="moments">
            {results.moments.map((m, i) => (
              <li key={i} className={m.kind}>
                <span>Lap {m.lap}</span>
                <p>{m.text}</p>
              </li>
            ))}
          </ol>
        </section>
      </div>
      <section className="panel">
        <h2>Classification</h2>
        <table onPointerLeave={() => setPicked(null)}>
          <thead>
            <tr>
              <th className="num">P</th>
              <th>Car</th>
              <th className="num">Grid</th>
              <th>Change</th>
              <th className="num">Gap</th>
              <th className="num">Best lap</th>
              <th>Laps on each tyre</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={r.car}
                className={`${mine.includes(r.car) ? "own" : ""} ${r.position ? "" : "out"}`}
                onPointerEnter={() => setPicked(r.car)}
              >
                <td className="num">{r.position ?? "–"}</td>
                <td className="who">
                  <i style={{ background: colour(r.car) }} />
                  {name(r.car)}
                </td>
                <td className="num quiet">{r.grid}</td>
                <td>
                  <Change row={r} />
                </td>
                <td className="num" title={r.disqualified ? "Used only one compound" : undefined}>
                  {outcome(r, laps)}
                </td>
                <td className={r.best_lap_s === best ? "num fastest" : "num"} title={r.best_lap_s === best ? "Fastest lap of the race" : undefined}>
                  {r.best_lap_s === null ? "–" : lapTime(r.best_lap_s)}
                </td>
                <td>
                  <div className="stints">
                    {r.stints.map((s) => (
                      <span
                        key={s.from_lap}
                        className={`stint tyre-${LETTERS[s.compound]}`}
                        style={{ width: `${(100 * Math.max(0, s.to_lap - s.from_lap + 1)) / laps}%` }}
                        title={`${setup.compounds[s.compound]}, laps ${s.from_lap} to ${s.to_lap}`}
                      >
                        {LETTERS[s.compound]} {s.to_lap - s.from_lap + 1}
                      </span>
                    ))}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </main>
  );
}
