import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { createRace, type RaceStart, type SetupInfo, type Track } from "./api";
import { CAR_COLOURS } from "./format";
import { PitWindow } from "./PitWindow";
import type { MapHandle } from "./TrackMap";
import { Tyre } from "./Tyre";

// A made-up moment for the explanation: seconds behind the leader, on an 80 second lap. The player's
// cars are third and seventh, and the third would drop 22 seconds, to between the cars at 24.6 and 30.
const GAPS = [0, 2, 5, 7, 8.5, 12, 14, 18, 22.5, 24.6, 30, 31.5, 33, 34.2, 36, 38, 40, 42, 44, 47];
const LAP_S = 80;

function Example({ setup, team, track }: { setup: SetupInfo; team: string; track: Track }) {
  const ring = useRef<MapHandle>(null);
  const { view, progress } = useMemo(() => {
    const all = setup.cars.map((_, car) => car);
    const mine = all.filter((car) => setup.cars[car]!.team === team);
    const order = all.filter((car) => !mine.includes(car));
    order.splice(2, 0, mine[0]!);
    order.splice(6, 0, mine[1]!);
    const at: number[] = [];
    order.forEach((car, i) => (at[car] = 10 - GAPS[i]! / LAP_S));
    const pit = { state: "open" as const, lap: 10, laps_to_entry: 0.5, seconds_to_entry: 40, chances: 40 };
    return {
      progress: at,
      view: {
        status: "green" as const,
        lap_s: LAP_S,
        cars: order.map((car, i) => ({
          car, position: i + 1, gap_s: GAPS[i]!, laps_down: 0, interval_s: null, compound: 1, tyre_age: 10,
          stops: 0, in_pit: false, out: false, dirty_air: false, pace_s: null, last_lap_s: null,
        })),
        mine: [
          {
            car: mine[0]!, order: -1, pit,
            rejoin: {
              position: 10, ahead: order[9]!, gap_ahead_s: 2.4, behind: order[10]!, gap_behind_s: 3,
              loss_s: 22, loss_laps: 22 / LAP_S, traffic: false,
            },
          },
        ],
      },
    };
  }, [setup, team]);
  useLayoutEffect(() => ring.current?.draw(progress), [progress]);
  const name = (car: number) => setup.cars[car]!.name;
  const { car, rejoin } = view.mine[0]!;
  return (
    <section className="how">
      <h2>How it works</h2>
      <p>
        A stop costs about {track.pit_loss_s.toFixed(0)} seconds at {track.name}. You want to win that back on
        fresher tyres, and you won’t if you come out stuck behind someone slower.
      </p>
      <p>
        That’s what the circle is for. It’s one lap, with the leader at the top. Dots are cars, and the ring is
        where {name(car)} would come out after stopping now. In this example that’s a gap between{" "}
        {name(rejoin.ahead)} and {name(rejoin.behind)}, so it isn’t a bad time to stop.
      </p>
      <PitWindow ref={ring} setup={setup} view={view} label="Example of the pit window" caption={false} />
      <p>
        Each car has to use two different compounds or it’s disqualified. Stops are much cheaper under a safety
        car, so be ready to change your plan. You can also tell a driver to push, but it wrecks the tyres if you
        leave it on.
      </p>
      <p className="quiet">
        Space pauses, and 1, 2 and 4 set the speed. The other keys are on the buttons.
      </p>
    </section>
  );
}

function Outline({ track }: { track: Track }) {
  const xs = track.points.map((p) => p[0]);
  const ys = track.points.map((p) => p[1]);
  const [left, top] = [Math.min(...xs), Math.min(...ys)];
  const [w, h] = [Math.max(...xs) - left, Math.max(...ys) - top];
  const pad = Math.max(w / 100, h / 56) * 4;
  return (
    <svg className="outline" viewBox={`${left - pad} ${top - pad} ${w + 2 * pad} ${h + 2 * pad}`} aria-hidden="true">
      <polygon points={track.points.map((p) => p.join(",")).join(" ")} />
    </svg>
  );
}

export function Setup({ setup, onStart }: { setup: SetupInfo; onStart: (race: RaceStart) => void }) {
  const [track, setTrack] = useState(setup.tracks[0]!.id);
  const [team, setTeam] = useState(setup.teams[0]!.id);
  const [tyres, setTyres] = useState([1, 1]);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const { drivers } = setup.teams.find((t) => t.id === team)!;
  const chosen = setup.tracks.find((t) => t.id === track)!;

  async function start() {
    setBusy(true);
    try {
      onStart(await createRace({ track, team, tyres }));
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="setup">
      <header>
        <h1>Pit wall</h1>
        <p>
          You’re running strategy for both cars at one team. Decide when they stop and what tyres they get. The
          other 18 cars have plans of their own.
        </p>
      </header>
      <fieldset className="tracks">
        <legend>Track</legend>
        <p className="columns" aria-hidden="true">
          <span>Laps</span>
          <span>Pit loss</span>
        </p>
        {setup.tracks.map((t) => (
          <button key={t.id} aria-pressed={t.id === track} onClick={() => setTrack(t.id)}>
            <b>{t.name}</b>
            <span>{t.laps}</span>
            <span>{t.pit_loss_s.toFixed(0)} s</span>
          </button>
        ))}
        <Outline track={chosen} />
      </fieldset>
      <div>
        <fieldset className="teams">
          <legend>Team</legend>
          {setup.teams.map((t) => (
            <button key={t.id} aria-pressed={t.id === team} onClick={() => setTeam(t.id)}>
              <i style={{ background: t.colour }} />
              <b>{t.name}</b>
              <span>{t.drivers.join(", ")}</span>
            </button>
          ))}
        </fieldset>
        <h2>Starting tyres</h2>
        {drivers.map((driver, i) => (
          <div key={driver} className="start-tyres" role="group" aria-label={`${driver} starts on`}>
            <b>
              <i style={{ background: CAR_COLOURS[i] }} />
              {driver}
            </b>
            {setup.compounds.map((compound, c) => (
              <button
                key={compound}
                aria-pressed={tyres[i] === c}
                onClick={() => setTyres(tyres.map((old, j) => (j === i ? c : old)))}
              >
                <Tyre compound={c} /> {compound}
              </button>
            ))}
          </div>
        ))}
        <button className="go" disabled={busy} onClick={start}>
          Start race
        </button>
        {problem && <p className="problem">{problem}</p>}
      </div>
      <Example setup={setup} team={team} track={chosen} />
      <footer>
        Tyre wear, pit stops and overtaking are based on real races from 2023 to 2025, using data from{" "}
        <a href="https://openf1.org">OpenF1</a>. Unofficial, and nothing to do with Formula 1.
      </footer>
    </main>
  );
}
