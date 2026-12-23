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
