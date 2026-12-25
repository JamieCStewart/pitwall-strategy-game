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

function Example({ setup, team }: { setup: SetupInfo; team: string }) {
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
  return (
    <figure className="example">
      <PitWindow ref={ring} setup={setup} view={view} label="Example of the pit window" />
      <figcaption>
        <b>The pit window.</b> The circle is one lap. The hollow ring is where your car would come out if it
        stopped now. (Example)
      </figcaption>
    </figure>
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
  const { drivers, name: teamName } = setup.teams.find((t) => t.id === team)!;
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
      <div className="intro">
        <div>
          <h1>
            You make the calls. They drive the cars.
          </h1>
          <p className="lede">
            Run race strategy for one team: two cars against 18 rivals. Tyres, overtaking and safety cars are
            modelled on real races from 2023 to 2025.
          </p>
          <dl className="brief">
            <div>
              <dt>Choose when to stop</dt>
              <dd>Tyres get slower every lap, but a stop costs about 20 seconds. Decide when fresh tyres are worth it.</dd>
            </div>
            <div>
              <dt>Come out in clear air</dt>
              <dd>Rejoin just behind a slower car and you lose the time you hoped to gain. Look for a gap.</dd>
            </div>
            <div>
              <dt>Use two compounds</dt>
              <dd>Each car must race on at least two of soft, medium and hard. Use only one and it is disqualified.</dd>
            </div>
            <div>
              <dt>Pounce on a safety car</dt>
              <dd>Everyone slows down, so a stop costs far less. The race pauses so that you can react.</dd>
            </div>
            <div>
              <dt>Watch the pace</dt>
              <dd>The running order shows who is quick now. A rival fading on old tyres is about to stop.</dd>
            </div>
            <div>
              <dt>Push only when it counts</dt>
              <dd>Pushing is quicker but wears tyres much faster. Save it for a few laps around a stop.</dd>
            </div>
          </dl>
        </div>
        <Example setup={setup} team={team} />
      </div>

      <fieldset className="tracks">
        <legend>Track</legend>
        {setup.tracks.map((t) => (
          <button key={t.id} aria-pressed={t.id === track} onClick={() => setTrack(t.id)}>
            <Outline track={t} />
            <b>{t.name}</b>
            <small>
              {t.laps} laps, {t.pit_loss_s.toFixed(0)} s to stop
            </small>
          </button>
        ))}
      </fieldset>
      <div className="choices">
        <fieldset className="teams">
          <legend>Team</legend>
          {setup.teams.map((t) => (
            <button key={t.id} aria-pressed={t.id === team} onClick={() => setTeam(t.id)}>
              <i style={{ background: t.colour }} />
              <span>
                <b>{t.name}</b> <small>{t.drivers.join(", ")}</small>
              </span>
            </button>
          ))}
        </fieldset>
        <div>
          {drivers.map((driver, i) => (
            <fieldset key={driver} className="start-tyres">
              <legend>
                <i style={{ background: CAR_COLOURS[i] }} />
                {driver} starts on
              </legend>
              {setup.compounds.map((compound, c) => (
                <button
                  key={compound}
                  aria-pressed={tyres[i] === c}
                  onClick={() => setTyres(tyres.map((old, j) => (j === i ? c : old)))}
                >
                  <Tyre compound={c} /> {compound}
                </button>
              ))}
            </fieldset>
          ))}
          <p className="quiet">Softer is usually quicker, but wears out sooner.</p>
        </div>
      </div>
      <div className="launch">
        <button className="go" disabled={busy} onClick={start}>
          Start race
        </button>
        <p>
          <b>
            {teamName} at {chosen.name}
          </b>{" "}
          <span className="quiet">
            {chosen.laps} laps, about {Math.round((chosen.laps * 8) / 60)} minutes at normal speed
          </span>
        </p>
        {problem ? (
          <p className="problem">{problem}</p>
        ) : (
          <p className="quiet hint">
            <kbd>Space</kbd> pauses. Every button in the race shows its key.
            <br />
            Unofficial and not associated with Formula 1. Race data from <a href="https://openf1.org">OpenF1</a>.
          </p>
        )}
      </div>
    </main>
  );
}
