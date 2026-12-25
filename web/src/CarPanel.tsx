import type { MyCar, Order, SetupInfo, TowerCar } from "./api";
import { CAR_COLOURS, lapTime, LETTERS, MODES } from "./format";
import type { CarKeys } from "./keys";
import { Tyre } from "./Tyre";

interface Props {
  setup: SetupInfo;
  mine: MyCar;
  tower: TowerCar;
  index: number;
  keys: CarKeys;
  onOrder: (order: Order) => void;
}

/** Whether the car can still stop this lap, in words and as a bar that empties towards the entry. */
function PitStatus({ mine }: { mine: MyCar }) {
  const { state, lap, laps_to_entry, seconds_to_entry } = mine.pit;
  const ordered = mine.order >= 0;
  const left = `${Math.max(0, seconds_to_entry).toFixed(0)} s`;
  const share = Math.min(1, Math.max(0, laps_to_entry));
  if (state === "over") return <p className="pit-status closed">No more stops possible</p>;
  if (state === "in_pit") return <p className="pit-status busy">In the pits</p>;
  const tyre = ordered ? <Tyre compound={mine.order} /> : null;
  let text = <>Can pit this lap: {left} to the entry</>;
  if (ordered && state === "open") text = <>Pitting this lap for {tyre} in {left}</>;
  else if (ordered) text = <>Pitting next lap (lap {lap}) for {tyre}</>;
  else if (state === "missed") text = <>Missed the entry. Next chance: lap {lap}</>;
  return (
    <div className={`pit-status ${ordered ? "busy" : state}`} role="status">
      <p>{text}</p>
      <span className="bar">
        <span style={{ width: `${share * 100}%` }} />
      </span>
    </div>
  );
}

function RuleWarning({ mine }: { mine: MyCar }) {
  const n = mine.pit.chances;
  const chances = `${n} lap${n === 1 ? "" : "s"} left to stop`;
  switch (mine.compound_rule) {
    case "met":
      return <p className="rule met">✓ Two compounds used</p>;
    case "planned":
      return <p className="rule met">Second compound on the way</p>;
    case "note":
      return <p className="rule">Needs a second compound</p>;
    case "warn":
      return <p className="rule warn">Needs a second compound: {chances}</p>;
    case "urgent":
      return <p className="rule urgent">Needs a second compound: {chances}</p>;
    case "last":
      return <p className="rule urgent">LAST CHANCE for a second compound, or disqualified</p>;
    case "broken":
      return <p className="rule urgent">Only one compound used: will be disqualified</p>;
  }
}

export function CarPanel({ setup, mine, tower, index, keys, onOrder }: Props) {
  const name = (car: number | null) => (car === null ? "" : setup.cars[car]!.name);
  const active = mine.pit.state === "open" || mine.pit.state === "missed";
  const { rejoin } = mine;
  const single = mine.used.length < 2;
  const sameAgain = single && mine.order >= 0 && mine.used.includes(mine.order);
  return (
    <section className="car" aria-label={name(mine.car)} style={{ borderTopColor: CAR_COLOURS[index] }}>
      <header>
        <h2>{name(mine.car)}</h2>
        <b className="place">{tower.out ? "OUT" : `P${tower.position}`}</b>
        <span className="fitted">
          <Tyre compound={tower.compound} /> {tower.tyre_age} {tower.tyre_age === 1 ? "lap" : "laps"} old
        </span>
      </header>
      {!tower.out && (
        <>
          <PitStatus mine={mine} />
          <div className="row" role="group" aria-label="Pit for">
            {LETTERS.map((letter, compound) => (
              <button
                key={letter}
                className={mine.order === compound ? "tyre-button chosen" : "tyre-button"}
                aria-pressed={mine.order === compound}
                aria-label={`Pit ${name(mine.car)} for ${setup.compounds[compound]}`}
                disabled={!active}
                onClick={() => onOrder({ car: mine.car, pit: compound })}
              >
                <Tyre compound={compound} /> <kbd>{keys.pit[compound]}</kbd>
              </button>
            ))}
            <button
              disabled={!active || mine.order < 0}
              onClick={() => onOrder({ car: mine.car, pit: "cancel" })}
            >
              Cancel <kbd>{keys.cancel}</kbd>
            </button>
          </div>
          {sameAgain && <p className="rule urgent">That tyre won't satisfy the two-compound rule</p>}
          <RuleWarning mine={mine} />
          <dl>
            <dt>If pitting now</dt>
            <dd>
              {rejoin ? (
                <>
                  <b className={rejoin.traffic ? "amber" : "clear"}>
                    P{rejoin.position}, {rejoin.traffic ? "in traffic" : "clear air"}
                  </b>
                  <br />
                  {rejoin.ahead !== null && `${rejoin.gap_ahead_s!.toFixed(1)} s behind ${name(rejoin.ahead)}`}
                  {rejoin.ahead !== null && rejoin.behind !== null && ", "}
                  {rejoin.behind !== null && `${rejoin.gap_behind_s!.toFixed(1)} s clear of ${name(rejoin.behind)}`}
                </>
              ) : (
                "–"
              )}
            </dd>
            {mine.queue_s > 0 && (
              <>
                <dt>Double stop</dt>
                <dd className="amber">would wait {mine.queue_s.toFixed(1)} s for the other car</dd>
              </>
            )}
            <dt>Tyre wear</dt>
            <dd>
              +{mine.wear_s.toFixed(1)} s a lap <small>expected, give or take {mine.wear_error_s.toFixed(1)}</small>
            </dd>
            <dt>Last laps</dt>
            <dd className="laps">{mine.lap_times.slice(-4).map(lapTime).join("  ") || "–"}</dd>
          </dl>
          <div className="row modes" role="group" aria-label="Pace">
            {MODES.map((mode, i) => (
              <button
                key={mode}
                className={mine.mode === i ? "chosen" : ""}
                aria-pressed={mine.mode === i}
                onClick={() => onOrder({ car: mine.car, mode: i })}
              >
                {mode} <kbd>{keys.mode[i]}</kbd>
              </button>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
