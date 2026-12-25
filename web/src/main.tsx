import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { getRace, getSetup, HOSTED, type RaceStart, type SetupInfo } from "./api";
import { Race } from "./Race";
import { Results } from "./Results";
import { Setup } from "./Setup";
import "./styles.css";

/** The race is named in the address, so that a reload carries on with it. */
const saved = () => new URLSearchParams(window.location.hash.slice(1)).get("race");

function App() {
  const [setup, setSetup] = useState<SetupInfo | null>(null);
  const [race, setRace] = useState<RaceStart | null>(null);
  const [finished, setFinished] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    void (async () => {
      try {
        const id = saved();
        const info = await getSetup();
        if (id) {
          try {
            const found = await getRace(id);
            setRace(found);
            setFinished(found.view.over);
          } catch (error) {
            window.location.hash = "";
            setProblem((error as Error).message);
          }
        }
        setSetup(info);
      } catch {
        setProblem(
          HOSTED
            ? "The game could not be loaded. Check your connection and reload the page."
            : "The game server is not answering. Is it still running?",
        );
      }
    })();
  }, []);

  if (!setup) return <p className="problem">{problem}</p>;
  if (!race)
    return (
      <>
        {problem && <p className="problem">{problem}</p>}
        <Setup
          setup={setup}
          onStart={(started) => {
            window.location.hash = `race=${started.id}`;
            setProblem("");
            setRace(started);
          }}
        />
      </>
    );
  if (finished)
    return (
      <Results
        id={race.id}
        setup={setup}
        track={setup.tracks.find((t) => t.id === race.track)!.name}
        laps={setup.tracks.find((t) => t.id === race.track)!.laps}
        mine={race.view.mine.map((m) => m.car)}
        onAgain={() => {
          window.location.hash = "";
          setRace(null);
          setFinished(false);
        }}
      />
    );
  return <Race key={race.id} setup={setup} race={race} onFinish={() => setFinished(true)} />;
}

createRoot(document.getElementById("root")!).render(<App />);
