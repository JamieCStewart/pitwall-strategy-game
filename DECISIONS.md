# Decisions

Notable technical decisions, newest last. Scope and targets live in `SPEC.md`.

## M0

- **`make check` is the single check command.** It wraps `uv run`, so only `uv` and `make` are needed.
- **mypy runs in strict mode on all Python**, not only `engine/` as the spec requires.
- **Later-milestone tooling is not installed yet.** `web/`, FastAPI and the modelling libraries arrive
  with the milestone that first uses them.
- **The engine boundary is an allow-list test**: standard library (minus network, process and
  database modules), `numpy`, and `f1game.engine` itself.

## M1

- **`httpx` is the download client** (approved with the M1 plan).
- **Requests are evenly spaced, 2.4 s apart.** This keeps to 25 a minute even when a run is stopped and
  restarted, which a counter held in memory would not.
- **"No results" (HTTP 404) is saved as no data.** OpenF1 answers 404 for an empty result. Any other 404
  or client error stops the run and is not saved.
- **The grid comes from the main qualifying session.** `/starting_grid` has nothing under race sessions,
  and asking by meeting also returns the sprint grid.
- **Safety cars and VSCs last until "TRACK CLEAR"**, not "IN THIS LAP" or "ENDING", because cars are held
  up until then.
- **A yellow in any sector excludes that lap for every car.** Cautious: OpenF1 does not say which cars
  passed the yellow. The report shows how many laps this costs.
- **Clean air needs two gaps over 2 s:** the median interval to the car one place ahead, and the time since
  any car last crossed the line. The first alone misses lapped cars; the second alone misses the rest of
  the lap.
- **An extreme outlier is at least 2 s, and 5 robust standard deviations, from its stint's trend.** A
  tighter limit removed ordinary slow laps, which M2 needs for the random variation in lap times.
- **Test fixtures are trimmed OpenF1 data** and carry its CC BY-NC-SA licence, not MIT.
- **"Enough" clean laps is defined in `config/ingest.toml`** (`[report]`). The spec gives no number, so
  the thresholds are assumptions, fixed before the full download. They can be changed.
- **One race failing does not stop the full run.** It is listed in the report and the command exits
  non-zero.
- **A missing chequered flag message falls back to `SESSION FINISHED`** (Monza 2023).
- **The lap before a pit-out lap counts as an in-lap**, as well as laps in `/pit`. OpenF1 has no pit data
  for the first six races of 2023. Nothing is added to the `pit_stops` table.
- **Any lap over 1.2 times the race's median clean lap is an outlier.** The trend test skips short
  stints, which let a few incident laps through. Added after seeing the full data.

## M2

- **`matplotlib` draws the report charts** (approved with the M2 plan).
- **Only the three 2025 test races are held out of everything.** Other 2025 races set 2025 driver pace,
  driver variation and stationary times. All other fits use 2023 and 2024 only.
- **One regression does most of the work:** fuel-corrected lap time against a level for each car in each
  race, plus compound offset and wear. Comparing a car with itself keeps slow cars from looking like worn
  tyres. Uncertainties treat laps in a stint as related.
- **Wear is a straight line** up to the assumed cliff. The binned laps in the tyre chart show no clear bend.
- **Compounds with under 150 clean-air laps borrow from other tracks**, as a share of lap time. This
  compares labels across tracks, which SPEC 4.2 warns about, so those values are marked pooled.
- **When a track's two races disagree by more than the fit's own error, the larger uncertainty is kept.**
- **A pass is a pair of cars within 1.5 s crossing the line in the opposite order one lap later.** Neither
  may pit. Mistakes and team orders cannot be told apart from real passes.
- **Safety car pit loss compares cars that stopped with cars that stayed out on the same laps**, since
  there is no normal lap time under a safety car.
- **Stops with a pending time penalty are left out of stationary times.** All 33 lasted over 7.5 s.
- **Base lap times come from 2024 only** (user decision, made before looking at 2025 lap times). Monza was
  about 2 s a lap quicker in 2024 than in 2023. Tyre wear still uses both years.

## M3

- **The race advances in steps of 0.5 s, not laps** (user decision). Each car has a position around the
  lap, so a safety car can appear anywhere and a pit call counts only if the car has not passed the pit
  entry. SPEC sections 6 and 8.3 were updated to match. Lap-based odds are drawn once per car per lap and
  given a random point around it, so the step size does not change them.
- **Safety cars start by the race clock**, from the seed alone. No car's stop can move one.
- **Rivals pick from the six quickest plans** within 15 s of the best on an empty track, quicker ones more
  often, and team-mates never share one (user decision: varied now, optimised later). They bring a stop
  forward by 5 to 12 laps under a caution.
- **Tyres, dirty air, overtaking and pit loss are validated directly** (user decision), with the same
  measuring code run on real and simulated races. The limits in SPEC 7 were set before looking at 2025.
- **Passing depends on distance as well as pace.** At the same pace advantage, cars 0.5 s behind pass far
  more often than cars 1 s behind. Adding distance greatly improved the fit on training races.
- **The time lost in dirty air is not added in the engine.** It comes out of cars being held up. Adding the
  fitted loss as well gave 1.07 s a lap where real races show 0.43 s.
- **DRS is not modelled separately.** All the data has it, so its effect is inside the passing chance. The
  model describes 2023-2025 cars, not the 2026 rules.
- **Following distances, and three small corrections to pit loss, are tuned** on 2023-2024 so that
  simulated races reproduce the fitted values. They are in `config/race.toml`.
- **The pit lane exit is assumed** to be 3% into the lap. The entry comes from pit lane times.
- **How the section 7 checks are measured** was fixed before the 2025 run: real starting order; winning
  times against simulated races without a safety car; rank correlation averaged over simulated races, not
  taken from the average position; finishing positions of classified cars only; rates against all dry
  2023-2025 races.
- **Stop counts of the 2025 test races were seen earlier**, while planning (1, 1 and 3), as were their
  approximate pit losses. Nothing was tuned towards them.

## M4

- **The prototype downloads 19 races, not 70** (user decision: use as little data as possible). They are
  listed under `[small]` in `config/ingest.toml`: eight tracks in 2023 and 2024, plus the 2025 test races.
  A full refit refuses to run on fewer races than the current parameters used. Caution and retirement
  rates are still checked against all 62 dry races, as recorded in M3.
- **Tyre wear varies between races by one factor shared by all cars and compounds.** Its spread comes from
  2023-2024 pairs at the same track, less measurement noise. It averages 1, so fitted wear still holds.
- **The wear factor does not move the cliff.** The cliff is assumed, so there is no evidence for it moving.
- **Rivals keep the best plan for each number of stops within 15 s**, on top of the six quickest.
- **Pace modes stay a minor decision** (user decision): push is for a few critical laps. Tyre choice and
  timing should dominate, and no strategy should be an obvious best.
- **The track map shows approximate corner and straight speeds** (user decision). This is for display: the
  engine still works in time, so gaps and order are unaffected.
- **The browser asks for about a tenth of a second of race at a time** and draws between the server's steps.
  An order therefore takes effect within about 0.2 s on screen. The car panels use the server's latest step,
  not the one on screen, so they never offer a pit entry that has already been missed.
- **The race stops on the exact step a caution appears**, so nothing later has been decided when the player
  reacts. Orders given while paused run one step (0.5 s of race time) so that they show as accepted.
- **A saved race replays only on the same parameters, race rules, engine and rivals.** Otherwise it is refused
  rather than turning into a different race.
- **The two-compound countdown allows for being lapped**, as a lapped car stops racing when the winner
  finishes. The race pauses once with five chances left and once at the last.
- **Track outlines are typed in as straights and corner radii** (`config/maps.toml`) from general knowledge.
  Speeds follow from rough grip, braking and acceleration figures.
- **ESLint and Prettier are not used.** TypeScript's strict checks and the tests cover the browser code.
- **Push is 0.5 s a lap quicker at 3x wear; conserve is 0.6 s slower at 0.7x.** Pushing then pays for about
  four laps before a stop. The best mix of modes is worth 1-3.5 s a race on paper, down from 5-8 s.
- **Rivals order their stints as real cars did** in the 16 downloaded 2023-2024 races, usually but not always
  softer first. Order costs nothing on an empty track, and the old tie-break put nearly everyone on hards last.
- **Balance is measured on paired races** (`f1game.balance`): one car changes strategy and every seed stays the
  same. Always-push and always-conserve are also tested with stops chosen to suit them.
- **The assumed cliff starts where 80% of 2023-2024 stints had ended, not 95%** (user decision, on 2023-2024
  evidence). At 95%, one stop was the best plan at Barcelona, which no classified car used in those two years.
  The cost: rivals no longer try one stop at Hungaroring, though it was the most common choice there in 2025.
- **Key moments come from lap times, stops and cautions after the race** (`api/moments.py`), for the winner and
  the player's cars only. They name what happened and do not guess at what might have been.
- **The gap chart highlights the player's two cars and greys the rest.** Team-mates share a team colour, so the
  chart uses two colours checked for colour blindness, and its scale fits the player's cars.
- **Keys:** Q W E pit the first car for soft, medium and hard, R cancels, A S D set its pace; U I O, P and J K L do
  the same for the second. Every button shows its key.

## M5a

- **New tracks: Spielberg, Singapore, Suzuka and Austin** (user decision). Mexico City is the reserve.
- **Their 2025 races are held back twice:** ordinary downloads skip them, and the fit ignores them if present.
  `--final-test` writes its report once and refuses to run again, or on an uncommitted model.
- **The first full refit since M2 changed nothing measured only on 2023-2024 at the first three tracks.** What
  moved: 2025 pace and driver consistency (five fewer races), stationary times, wear between races (0.17 to
  0.19, now from 17 tracks), and the borrowed soft cliff at Hungaroring and Monza (21 to 20 laps). One of
  about 60 values moved by over two standard errors (ANT's consistency, 2.2). The new values were kept.
- **Pit lane visits nobody chose are not stops:** those under a red flag, or made by at least 80% of cars on
  one lap. Everyone was led through the pit lane at Spielberg in 2023. Stints cut short that way are also
  left out of cliff ages.
- **Suzuka's outline may turn through nothing** rather than a full circle, because the track crosses itself.
- **The command-line race test uses another seed.** After the refit, NOR retires early with the old one.
- **The assumed cliff starts just before the longest stints anyone did** (user decision, replacing the M4 rule of
  where 80% of stints had ended). It is the median age of the five longest at that track, because single
  stints mislead: one 42-lap medium at Hungaroring, and a Barcelona hard listed as 49 laps old after a 25-lap
  stint. Tyres with under 20 stints take a share of the medium's cliff.
- **The cliff begins at 90% of that age** (user decision). At 100%, a medium-hard one-stop was best in 38% of races
  at Barcelona and 42% at Suzuka, where at most 12% of classified cars stopped once in 2023-2024.
- **Push wears tyres at 3.2x, not 3.0x** (user decision). With the later cliff, pushing paid for 7 laps before a
  stop at Austin, against a limit of 6.
- **Softs with too few laps to fit wear 1.3 times as fast as the medium or the wear borrowed from other tracks,
  whichever is higher** (user decision: slightly quicker where evidence is lacking). Barcelona, the only track here
  with enough soft laps, measures 1.28 times the medium. Raising only softs below 1.3 times the medium was tried
  first and changed little at Hungaroring, Monza and Austin.

## Screen redesign

- **The pit window is the main view of the race screen, with the track map on a tab beside it** (user decision).
  It is a circle of time in which one turn is one lap. The leader stays at the top, so cars move only when gaps
  change; turning with the cars would mean a full turn every two seconds at 4x.
- **Ghosts show where each car would be after a normal stop**, in the pit window and on the map. The server sends how
  much of a lap a stop costs, and the browser only draws it. "In traffic" means within the same 2 s as dirty air.
- **Pace is seconds a lap against the middle of the field on the same laps**, averaged over up to four laps since a
  car's last stop. Laps with a start, stop or caution are left out, and a lap counts once half the field has
  finished it. It uses only lap times, which every real team can see.
- **The player's two cars have their own colours everywhere**, since team-mates share a team colour.
- **No font is bundled.** The screen uses IBM Plex Sans or Inter if installed, and otherwise the system font.
- **The background is a neutral graphite, lighter than near-black** (user decision, from four rendered options after
  rejecting petrol blue). With no tint, tyre, team and warning colours stand out.

## Hosted game

- **The race engine is rewritten in TypeScript for the hosted game** (user decision), over running the Python in the
  browser with Pyodide (a download of about 10 MB) or hosting a server. The cost is a second copy to keep in step.
- **Python stays the reference and the local game still uses it.** Fitting, validation and balance all run on it.
- **Only what happens during a race is copied.** Parameters, outlines and rival plans are exported from Python, and
  are committed so that Cloudflare needs only Node.js to build.
- **Recorded races keep the copies the same:** one per track, replayed by the browser tests. They compare numbers
  to 0.0001, because the last digits of logarithms and cosines differ. A Python test compares a hash of the source,
  so even a changed comment there means running the export again. When first written, 60 further races with
  random orders also matched (`reports/m5d.md`).
- **One race at a time, and cars as objects.** The Python runs thousands of races at once in arrays, which the page
  does not need. A step takes about 0.03 ms, so there is no web worker.
- **The two builds have separate folders** (`dist/`, `dist-static/`), so one is never served in place of the other.
- **The hosted game saves after every request**, not every 50 steps, since writing to the browser's storage is cheap.
- **`@types/node` was added** for type-checking `vite.config.ts` only.
