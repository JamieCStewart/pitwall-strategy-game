import { useState } from "react";
import { createRace, type RaceStart, type SetupInfo } from "./api";
import { Tyre } from "./Tyre";

export function Setup({ setup, onStart }: { setup: SetupInfo; onStart: (race: RaceStart) => void }) {
  const [track, setTrack] = useState(setup.tracks[0]!.id);
  const [team, setTeam] = useState(setup.teams[0]!.id);
  const [tyres, setTyres] = useState([1, 1]);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const drivers = setup.teams.find((t) => t.id === team)!.drivers;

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
      <h1>Pit wall</h1>
      <p>Run the strategy for two cars. Pick a team, choose the starting tyres, and call the stops.</p>
      <fieldset>
        <legend>Track</legend>
        {setup.tracks.map((t) => (
          <button key={t.id} aria-pressed={t.id === track} onClick={() => setTrack(t.id)}>
            {t.name} <small>{t.laps} laps</small>
          </button>
        ))}
      </fieldset>
      <fieldset>
        <legend>Team</legend>
        {setup.teams.map((t) => (
          <button key={t.id} aria-pressed={t.id === team} onClick={() => setTeam(t.id)}>
            <i style={{ background: t.colour }} />
            {t.name} <small>{t.drivers.join(", ")}</small>
          </button>
        ))}
      </fieldset>
      {drivers.map((driver, i) => (
        <fieldset key={driver}>
          <legend>{driver} starts on</legend>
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
      <button className="go" disabled={busy} onClick={start}>
        Start race
      </button>
      {problem && <p className="problem">{problem}</p>}
      <footer>
        Unofficial and not associated with Formula 1. Race data from{" "}
        <a href="https://openf1.org">OpenF1</a>.
      </footer>
    </main>
  );
}
