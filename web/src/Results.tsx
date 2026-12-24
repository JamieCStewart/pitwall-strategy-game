import { useEffect, useState } from "react";
import { getResults, type Results as ResultsData, type SetupInfo } from "./api";
import { GapChart } from "./GapChart";
import { LETTERS } from "./format";

interface Props {
  id: string;
  setup: SetupInfo;
  laps: number;
  mine: number[];
  onAgain: () => void;
}

export function Results({ id, setup, laps, mine, onAgain }: Props) {
  const [results, setResults] = useState<ResultsData | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    getResults(id).then(setResults, (error: Error) => setProblem(error.message));
  }, [id]);
  if (!results) return <p className="problem">{problem}</p>;
  return (
    <main className="results">
      <header>
        <h1>Result</h1>
        <button className="go" autoFocus onClick={onAgain}>
          New race
        </button>
      </header>
      <section>
        <h2>What decided it</h2>
        <ol className="moments">
          {results.moments.map((m, i) => (
            <li key={i} className={m.kind}>
              <span>Lap {m.lap}</span> {m.text}
            </li>
          ))}
        </ol>
      </section>
      <GapChart
        setup={setup}
        gaps={results.gaps}
        laps={laps}
        cautions={results.cautions}
        mine={mine}
        height={320}
      />
      <table>
        <thead>
          <tr>
            <th>P</th>
            <th>Car</th>
            <th className="num">Grid</th>
            <th className="num">Gap</th>
            <th>Tyres by lap</th>
          </tr>
        </thead>
        <tbody>
          {results.rows.map((r) => (
            <tr key={r.car} className={mine.includes(r.car) ? "own" : ""}>
              <td className="num">{r.position ?? "–"}</td>
              <td>{setup.cars[r.car]!.name}</td>
              <td className="num">{r.grid}</td>
              <td className="num">
                {r.retired
                  ? `Out, lap ${r.laps + 1}`
                  : r.disqualified
                    ? "Disqualified: one compound"
                    : r.laps < laps
                      ? `+${laps - r.laps} lap${laps - r.laps > 1 ? "s" : ""}`
                      : r.position === 1
                        ? "Winner"
                        : `+${r.gap_s!.toFixed(1)}`}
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
    </main>
  );
}
