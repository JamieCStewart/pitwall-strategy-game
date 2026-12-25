import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { advance, type Advanced, type Order, type RaceStart, type SetupInfo, type View } from "./api";
import { CarPanel } from "./CarPanel";
import { addLaps } from "./chart";
import { GapChart } from "./GapChart";
import { KEYS, orderFor, VIEW_KEYS } from "./keys";
import { PitWindow } from "./PitWindow";
import { chunk, Playback } from "./playback";
import { Tabs } from "./Tabs";
import { Tower } from "./Tower";
import { type MapHandle, TrackMap } from "./TrackMap";

const SPEEDS = [1, 2, 4];
const TITLES = { green: "Track clear", safety_car: "SAFETY CAR", vsc: "VIRTUAL SAFETY CAR" };
const PAUSES = {
  safety_car: "Safety car. Paused so that you can react: stops cost less now.",
  vsc: "Virtual safety car. Paused so that you can react: stops cost less now.",
  compound: "Paused: a car still needs a second compound.",
};

interface Props {
  setup: SetupInfo;
  race: RaceStart;
  onFinish: () => void;
}

export function Race({ setup, race, onFinish }: Props) {
  const track = setup.tracks.find((t) => t.id === race.track)!;
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [main, setMain] = useState<"window" | "track">("window");
  const [strip, setStrip] = useState<"gaps" | "log">("gaps");
  const [autoPause, setAutoPause] = useState(true);
  const [notice, setNotice] = useState(
    race.view.step === 0 ? "Ready. Press Start, or give orders first." : "",
  );
  const [problem, setProblem] = useState("");
  // What is on screen lags the server's last word by up to a fifth of a second. The tower and log
  // follow the screen; the car panels show the last word, since that is what an order would meet.
  const [shown, setShown] = useState<View>(race.view);
  const [gaps, setGaps] = useState(race.gaps);
  const [latest, setLatest] = useState<View>(race.view);

  const map = useRef<MapHandle>(null);
  const cars = useRef(latest.mine);
  cars.current = latest.mine;
  const mine = useMemo(() => race.view.mine.map((m) => m.car), [race]);
  const live = useRef({
    playback: new Playback(race.view.step, race.progress),
    waiting: [] as Advanced[],
    orders: [] as Order[],
    asking: false,
    playing: false,
    speed: 1,
    autoPause: true,
    over: race.view.over,
  });

  const play = useCallback((on: boolean) => {
    live.current.playing = on;
    setPlaying(on);
    if (on) {
      setNotice("");
      setProblem("");
    }
  }, []);
  const changeSpeed = useCallback((to: number) => {
    live.current.speed = to;
    setSpeed(to);
  }, []);

  const ask = useCallback(
    async (steps: number) => {
      const now = live.current;
      if (now.asking) return;
      now.asking = true;
      const orders = now.orders;
      now.orders = [];
      try {
        const answer = await advance(race.id, {
          expected_step: now.playback.last,
          steps,
          orders,
          pause_on_caution: now.autoPause,
        });
        now.playback.add(answer.from_step, answer.frames);
        now.waiting.push(answer);
        if (answer.stopped) now.playing = false; // ask for nothing beyond this moment
        setLatest(answer.view);
      } catch (error) {
        now.orders = [...orders, ...now.orders];
        play(false);
        setProblem(`${(error as Error).message} Press Start to try again, or reload the page.`);
      } finally {
        now.asking = false;
      }
    },
    [race.id, play],
  );

  // The clock. The browser sets the pace, but only shows what the server has already decided.
  useEffect(() => {
    let frame = 0;
    let before = performance.now();
    let status = race.view.status;
    const tick = (time: number) => {
      const now = live.current;
      const { playback } = now;
      const rate = track.steps_per_second * now.speed;
      playback.move((Math.min(time - before, 250) / 1000) * rate);
      before = time;
      map.current?.draw(playback.progress());

      while (now.waiting[0] && now.waiting[0].view.step <= playback.at) {
        const { view, stopped, gaps: laps } = now.waiting.shift()!;
        setShown(view);
        if (laps.length > 0) setGaps((old) => addLaps(old, laps));
        if (stopped) {
          setPlaying(false);
          if (stopped === "finished") {
            now.over = true;
            setNotice("The race is over.");
          } else setNotice(PAUSES[stopped]);
        } else if (view.status !== status && view.status !== "green") changeSpeed(1);
        status = view.status;
      }
      const size = chunk(track.steps_per_second, now.speed);
      const buffered = playback.last - playback.at;
      if (!now.over && now.playing && buffered <= size) void ask(size);
      else if (!now.over && !now.playing && now.orders.length > 0) void ask(0);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [ask, changeSpeed, race.view.status, track.steps_per_second]);

  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === " " && !target.closest("button, input")) {
        event.preventDefault();
        if (!live.current.over) play(!live.current.playing);
      } else if (["1", "2", "4"].includes(event.key)) changeSpeed(Number(event.key));
      else if (event.repeat) return;
      else if (event.key.toUpperCase() === VIEW_KEYS.map) setMain((v) => (v === "window" ? "track" : "window"));
      else if (event.key.toUpperCase() === VIEW_KEYS.strip) setStrip((v) => (v === "gaps" ? "log" : "gaps"));
      else if (!live.current.over) {
        const wanted = orderFor(event.key, cars.current);
        if (wanted) live.current.orders.push(wanted);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [changeSpeed, play]);

  const order = (o: Order) => live.current.orders.push(o);
  const log = shown.events.slice(-30).reverse();

  return (
    <main
      className="race"
      // A clicked button keeps the focus, and Space would then press it again instead of pausing.
      onClick={(e) => e.detail > 0 && (e.target as HTMLElement).closest("button")?.blur()}
    >
      <header className={`top ${shown.status}`}>
        <b className="lap">
          Lap {shown.lap}
          <span>/{track.laps}</span>
        </b>
        <span className="where">{track.name}</span>
        <b className="status" role="status">
          {TITLES[shown.status]}
        </b>
        <p className={problem ? "notice problem" : "notice"} aria-live="polite">
          {problem || notice || (playing ? "" : "Paused. Orders you give now take effect at once.")}
        </p>
        <div className="row">
          {shown.over ? (
            <button key="result" className="go" autoFocus onClick={onFinish}>
              See the result
            </button>
          ) : (
            <button className="go" onClick={() => play(!playing)}>
              {playing ? "Pause" : shown.step === 0 ? "Start" : "Resume"} <kbd>Space</kbd>
            </button>
          )}
          {SPEEDS.map((s) => (
            <button key={s} aria-pressed={speed === s} onClick={() => changeSpeed(s)}>
              {s}x
            </button>
          ))}
          <label>
            <input
              type="checkbox"
              checked={autoPause}
              onChange={(e) => {
                live.current.autoPause = e.target.checked;
                setAutoPause(e.target.checked);
              }}
            />
            Pause for safety cars
          </label>
        </div>
      </header>
      <Tower setup={setup} view={shown} />
      <div className="middle">
        <section className="panel stage">
          <div className="panel-head">
            <Tabs
              label="Main view"
              tabs={[
                ["window", "Pit window"],
                ["track", "Track"],
              ]}
              chosen={main}
              onChoose={setMain}
              hint={VIEW_KEYS.map}
            />
            <span className="quiet">
              Hollow rings: your cars after a stop
            </span>
          </div>
          {main === "window" ? (
            <PitWindow ref={map} setup={setup} view={shown} />
          ) : (
            <TrackMap ref={map} track={track} setup={setup} view={shown} status={shown.status} />
          )}
        </section>
        <section className="panel strip">
          <div className="panel-head">
            <Tabs
              label="Race history"
              tabs={[
                ["gaps", "Gaps"],
                ["log", "Race log"],
              ]}
              chosen={strip}
              onChoose={setStrip}
              hint={VIEW_KEYS.strip}
            />
            {strip === "gaps" && log[0] && (
              <span className="quiet latest">
                Lap {log[0].lap}: {log[0].text}
              </span>
            )}
          </div>
          {strip === "gaps" ? (
            <GapChart setup={setup} gaps={gaps} laps={track.laps} cautions={shown.cautions} mine={mine} height={148} />
          ) : (
            <ol className="log" aria-label="Event log" tabIndex={0}>
              {log.length === 0 && <li className="quiet">Stops, retirements and safety cars will appear here.</li>}
              {log.map((e, i) => (
                <li key={`${e.step}-${e.text}-${i}`} className={e.kind}>
                  <span>Lap {e.lap}</span> {e.text}
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
      <div className="panels">
        {latest.mine.map((m, i) => (
          <CarPanel
            key={m.car}
            setup={setup}
            mine={m}
            index={i}
            keys={KEYS[i]!}
            tower={latest.cars.find((c) => c.car === m.car)!}
            onOrder={order}
          />
        ))}
      </div>
    </main>
  );
}
