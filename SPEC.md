# F1 Strategy Game: Specification

## 1. What we are building

A single-player browser game in which the player runs race strategy for one F1 team (two cars) against AI-run rivals. Race behaviour comes from models fitted to real race data.

**Purpose:** personal interest, learning, and possibly a public portfolio project. Not a commercial product.

**Success means:**

1. Simulated races look like real ones, measured against the targets in section 7.
2. Strategy decisions matter: good calls gain places and bad calls lose them, but luck still plays a part.
3. The player wants to play again.

When realism and fun conflict, keep the fitted baseline realistic and tune the game mechanics (pace modes, information shown, race speed).

### In scope (version 1)

- One player, one race at a time, two cars, all other cars run by AI
- Dry races at seven tracks: Hungaroring, Monza, Barcelona, Spielberg, Singapore, Suzuka, Austin
- Decisions: when to pit, which compound to fit, pace mode
- Safety cars, virtual safety cars, retirements, variable pit stops
- Runs locally, and as a static web page with no server (section 8.4)

### Out of scope (version 1)

Do not build these, or add abstractions for them, unless this spec changes:

- Multiplayer, accounts, matchmaking, hosting that needs a server
- Rain, intermediate and wet tyres
- Red flags, sprints, qualifying, practice, car setup, seasons, budgets
- Car telemetry (`/car_data`, `/location`), team radio, 3D graphics
- 2026 data (different technical regulations)
- Machine learning models, unless a simple model has failed its target and the user agrees

## 2. Tech stack

| Area | Choice |
|---|---|
| Python | Managed with `uv`; type hints throughout |
| Quality | `pytest`, `ruff`, `mypy` on `engine/` |
| Race data | Raw JSON on disk, then Parquet, queried with DuckDB |
| Modelling | `numpy`, `scipy`, `polars`; `statsmodels` if needed |
| API | FastAPI |
| Saved races | SQLite |
| Front end | React, TypeScript, Vite; `vitest` and Playwright |
| Hosted game | The same front end, with the race engine in TypeScript; Cloudflare Pages |

Ask before adding any other significant dependency or service.

## 3. Repository layout

```text
data/            # git-ignored
  raw/           # untouched API responses
  clean/         # Parquet tables
params/          # fitted model parameters, versioned JSON, committed
config/          # team and driver names, colours, race rules
src/f1game/
  ingest/        # download and clean
  models/        # fit parameters from clean data
  engine/        # race simulation, no I/O
  ai/            # rival strategy
  api/           # FastAPI
web/             # React app
  src/game/      # the hosted game's engine, in TypeScript, and its data from Python
  public/        # response headers for the hosted game
tests/
reports/         # data quality, model fit and validation reports
```

**Dependency rule:** `engine/` imports nothing from `ingest/`, `models/`, `api/` or any web or database library. It receives parameters as plain typed objects.

**One source of truth:** the Python is the reference, and models are fitted and validated on it alone. `web/src/game/`
is a copy of what a race needs, and must give the same race (section 8.4).

## 4. Data

### 4.1 Source

OpenF1, base URL `https://api.openf1.org/v1/`. Historical data from 2023 onwards is free and needs no login. Do not use FastF1's timing data: since October 2026 it needs a paid F1 TV subscription.

Scope: every **Race** session (not Sprint) from 2023, 2024 and 2025. Exclude cancelled sessions.

| Endpoint | Used for |
|---|---|
| `/meetings`, `/sessions` | Finding races and circuits |
| `/drivers` | Driver and team for each race |
| `/laps` | Lap times, pit-out laps |
| `/stints` | Compound, stint length, tyre age at start |
| `/pit` | Pit lane time, stationary time |
| `/position`, `/intervals` | Running order and gaps |
| `/race_control` | Safety cars, VSCs, flags |
| `/weather` | Excluding wet races, track temperature |
| `/starting_grid`, `/session_result` | Grid, result, retirements |

### 4.2 Known data problems

- `/pit`: `stop_duration` only exists from the 2024 US Grand Prix. Use `lane_duration` for pit loss. `pit_duration` is deprecated.
- `/laps`: `date_start` is approximate. There is no track status per lap, so derive it from `/race_control` messages.
- `/intervals`: values can be `null` or text such as `+1 LAP`.
- `/overtakes`: may be incomplete and includes changes from pit stops and penalties. Do not treat it as a clean count of on-track passes.
- Compounds are only labelled SOFT, MEDIUM and HARD. The actual tyre behind each label varies by race. Fit per track and do not compare labels across tracks.

### 4.3 Download rules

- Save every raw response before processing it. Never download the same thing twice.
- Make downloads resumable after interruption.
- Limit to 25 requests a minute. The official docs do not state a limit; third-party sources report 30. On HTTP 429, honour `Retry-After` if present, otherwise back off exponentially.
- Prove the pipeline on one race before downloading the rest.
- Never invent or silently fill missing data. Record it in the report.
- Tests use small saved fixtures, never the live API.

### 4.4 Clean laps

A lap used for pace and tyre fitting must be: green flag throughout, not lap 1, not an in-lap or out-lap, on a dry compound, in a dry race, and not an extreme outlier for that driver and stint. Also flag laps as **clean air** when the gap to the car ahead is more than 2 seconds. Keep excluded laps in the table with the reason.

## 5. Models

Prefer simple, explainable models. Every parameter in `params/` records its value, uncertainty, sample size, and whether it was **fitted**, **pooled** or **assumed**.

### 5.1 Lap time

```text
lap time = track base
         + car and driver pace
         + fuel effect
         + tyre effect (compound, age)
         + pace mode
         + traffic effect
         + random variation
```

| Component | Approach |
|---|---|
| Track base | Per track, from clean-air laps |
| Car and driver pace | Percentage gap to the fastest car, per season, using dry races at all tracks. Shrink small samples towards the team average |
| Fuel | **Assumed**, not fitted: it cannot be reliably separated from tyre wear. Start at 0.03 s per kg and 110 kg at the start, burned evenly |
| Tyre | Per track and compound: initial offset plus wear that increases with age. Pool across tracks where data is thin. Each race draws one hidden factor that scales wear for every car, with its spread taken from how 2023 and 2024 races at the same track differ |
| Pace mode | **Designed**, see 5.3 |
| Traffic | Time lost when close behind another car |
| Variation | Per driver, with occasional slow laps. Do not assume it is normally distributed |

**Known bias:** teams pit before tyres collapse, so the data understates wear on old tyres. Add an assumed steep loss of pace (the "cliff") from just before (at 90% of) the longest stints anyone did on that tyre at that track, and mark it as assumed. Teams also avoid softs that wear badly, so where there are too few soft laps to fit, softs are assumed to wear somewhat faster than both mediums and the wear borrowed from other tracks.

### 5.2 Race events

| Event | Approach |
|---|---|
| Pit loss | Per track, from in-laps and out-laps against normal laps; separate values for green flag, safety car and VSC |
| Pit stop variation | Skewed distribution with rare slow stops |
| Overtaking | Probability per lap from pace difference and track difficulty |
| Safety car and VSC | Chance per lap and duration, pooled across tracks with a track adjustment |
| Retirement | Chance per lap, pooled |
| Lap 1 | Position changes from the grid, drawn from history |

Under a safety car, lap times rise, gaps close up, and overtaking stops. Under a VSC, lap times rise and gaps hold.

### 5.3 Pace modes (game mechanic)

There is no public data for this, so the numbers are design choices held in config:

| Mode | Lap time | Tyre wear | Risk |
|---|---|---|---|
| Push | 0.5 s faster | 3.2x | Slightly more errors |
| Normal | Baseline | 1.0x | Baseline |
| Conserve | 0.6 s slower | 0.7x | Slightly fewer errors |

Tuned in milestone 4 so that no single mode is best all race. Modes are a minor decision: push is for
a few critical laps, such as defending against an undercut. Which tyre to fit, and when, should matter most,
and no strategy should be an obvious best.

## 6. Simulation engine

### 6.1 Design

A pure function that advances the race by one small time step (0.5 seconds of race time), so the race
looks continuous to the player and events can happen anywhere around the lap:

```python
def advance(state: RaceState, decisions: Decisions, params: RaceParams) -> RaceState: ...
```

- **Deterministic:** the same seed, parameters and decisions give an identical race.
- **Stable randomness:** derive each random draw from seed, lap, car and purpose, never from the step count. A player's pit stop must not change when the safety car appears or how other cars' random draws fall.
- **Fast:** 1,000 full races without AI search in under 60 seconds on a laptop.
- **The engine decides everything:** the screen never calculates results. Locally the engine is on the server; in
  the hosted game it is a separate module in the page, which answers the screen in the same form.

### 6.2 Order of a step

1. Apply decisions
2. Update track status and retirements
3. Move each car by its current pace (tyres, fuel, mode, traffic, track status)
4. Move cars through the pit lane
5. Resolve passing and following
6. Update laps, tyres, fuel and finishes

Events are found by comparing the race before and after a step.

### 6.3 Rules

- A decision applies from the next step. A car can pit on this lap if the order arrives before it reaches
  the pit entry, so a player can react to a safety car depending on where it catches each car.
- Every finisher must use at least two different dry compounds. Breaking this means disqualification; the interface must warn the player in good time.
- Tyre sets are unlimited in version 1.
- A team serves one car at a time. A second car waits until the first leaves the box.
- Lapped cars finish on the lap in which the winner finishes.

### 6.4 AI rivals

- For version 1, each picks from a small set of varied, sensible strategies for that track. Cars must not
  all do the same thing, and team-mates start on different plans.
- Every number of stops whose best plan is within 15 s of the quickest is tried by some cars.
- Each may bring a stop forward under a safety car or VSC.
- AI sees only what the player could see. It must never read future random events.
- Later: react to undercuts, traffic and unusually worn tyres.

## 7. Validation

**Data split:** fit track, tyre and overtaking parameters on 2023 and 2024. Test on the 2025 races at the seven tracks. Take 2025 car and driver pace from *other* 2025 races only.

**Fresh test:** the 2025 races at Spielberg, Singapore, Suzuka and Austin are not downloaded until the model is committed, and are run once. Mexico City 2025 is also held out of fitting, as the reserve track. The original three tracks' 2025 races are no longer independent, so they are reported separately.

| Check | Starting target |
|---|---|
| Green-flag lap time error on test races | Mean absolute error within 0.7% |
| Winning time, for test races without a safety car | Median within 1% |
| Stop count | Most common simulated count matches the real one at two thirds or more of the tracks in each group (2 of the original 3, 3 of the 4 new ones) |
| Finishing order | Average rank correlation with the real result of 0.6 or more |
| Spread of results | 80-97% of real finishes fall inside the simulated 5th-95th percentile range |
| Retirements and safety cars | Simulated rate within 25% of the 2023-2025 rate |

**Strategy checks.** These matter most: a constant added to every lap time changes no decision. Each is
measured the same way in 2025 races and in simulated ones, and compared with the fitted value.

| Check | Measured on | Agrees within |
|---|---|---|
| Tyre wear, by compound and track | Test races | 0.02 s per lap, per lap of age |
| Difference between new tyres | Test races | 0.3 s |
| Time lost in dirty air (within 1 s, and 1-2 s) | All dry 2025 races | 0.15 s per lap |
| Overtaking: passes predicted against seen | Test races | 25% |
| Pit loss under green | Test races | 1.5 s |
| Pit loss under a safety car and VSC, as a share of green | All dry 2025 races | 0.1 |

One race can be too noisy to tell. A difference beyond the limit but within two standard errors is
reported as unclear, not as a pass.

The 2025 results prompted two changes in milestone 4 (wear varying between races, and rivals trying every
close number of stops), so later runs are no longer fully independent and must say so.

Use 1,000 simulated races per track. With so few test races this is a sanity check, not proof, and the report must say so.

**These targets are starting estimates. Claude must not loosen a target, drop a race or change the data split to get a pass.** If a target looks wrong, stop, explain why, and ask.

## 8. The game

### 8.1 Flow

1. Choose track, team and starting tyres for both cars. Grid is generated from car and driver pace with some variation.
2. Race runs at about 8 seconds a lap, with pause, 2x and 4x speeds.
3. The player gives orders at any time, including while paused.
4. The race pauses automatically for a safety car or VSC (can be turned off).
5. Results show finishing order, a strategy timeline for every car, and the key moments that decided the race.

### 8.2 Race screen

- **Timing tower:** position, driver, gap, interval, compound, tyre age, stops made
- **Two car panels:** tyre condition, recent lap times, pace mode, pit order with compound choice and cancel
- **Pit prediction:** where each car would rejoin if it pitted now
- **Track map:** a simplified outline, drawn without location data, on which cars visibly slow for corners
  and speed up on straights. Approximate speeds are fine; gaps and order stay exact
- **Track status and event log**
- **Gap chart** over the race
- Works from 1280 px wide; usable by keyboard; tyre compounds identified by letter as well as colour

Show the player estimates, as a real pit wall would have. Never show exact hidden wear values or future events.

### 8.3 API

| Method and path | Purpose |
|---|---|
| `GET /api/setup` | Tracks, teams, compounds |
| `POST /api/races` | Create a race (optional seed) |
| `GET /api/races/{id}` | Current visible state |
| `POST /api/races/{id}/advance` | Send decisions, simulate a number of steps |
| `GET /api/races/{id}/results` | Results and analysis |

`advance` includes the expected step number, so a repeated request cannot simulate a step twice. SQLite stores the seed, parameter version and decision log (with step numbers), which is enough to replay any race.

### 8.4 Hosted game

A static build of the same game for Cloudflare Pages, with no server, account, database or tracking.

- `web/src/game/` runs the race in the player's browser, in place of the API. The screen is the same code.
- **It must play the same race as the Python** for the same track, team, tyres, seed and orders: the same
  events, results and moments, and the same numbers to within 0.0001.
- Whatever Python can work out beforehand is not written twice. `python -m f1game.export` writes the fitted
  parameters, track outlines and rival plans to `data.json`.
- The same command records a whole race at each track, and `web/` tests replay them. Python tests fail if the
  data or recordings are older than the code. So a change to the engine, rivals, rules or parameters is not
  finished until the export has been run and the TypeScript changed to match.
- The latest five races are saved in the player's browser, as their set-up and orders. A new version of the
  game refuses to continue an older race, as the server does.
- The page loads nothing from other sites, and its headers (`web/public/_headers`) enforce that.
- Hidden values stay out of what the screen is given, but a determined player could find them in their own
  browser. That is acceptable for one player, and not for multiplayer.

## 9. Milestones

Work on one at a time, in order. Each ends with passing tests, a short report in `reports/`, a commit, and a stop for the user.

### M0: Project setup
- [ ] Layout, tooling, and a single command that runs all checks
- [ ] Short `CLAUDE.md` with commands, layout and the rules in section 10

### M1: Data
- [ ] One race downloaded, cleaned and checked end to end
- [ ] All 2023-2025 races downloaded; a second run makes no unnecessary requests
- [ ] Clean Parquet tables with documented columns
- [ ] Report lists missing data, wet races, and usable laps per track, season and compound
- [ ] Report confirms whether the three chosen tracks have enough clean dry laps, and suggests replacements if not

### M2: Models
- [ ] All section 5 parameters saved with uncertainty and source
- [ ] Charts of tyre curves, pace and residuals for each track
- [ ] Any parameter with an implausible sign or size is flagged, not hidden
- [ ] **User reviews the curves before M3**

### M3: Simulator
- [ ] Engine and AI rivals meet sections 6.1-6.4
- [ ] Tests cover determinism, stable randomness, rules and pit stops
- [ ] Validation report against every section 7 target
- [ ] A command-line race that prints a lap-by-lap summary

### M4: Playable game
- [ ] Section 8 complete at all three tracks
- [ ] Playwright test completes a full race
- [ ] Balance report: always-push, always-conserve and random strategies all lose to the AI plan on average with equal cars
- [ ] **User plays at least five races and decides what to tune**

### M5a: More dry tracks
- [ ] Evidence for each new track reviewed by the user before it is built
- [ ] Old and new parameters compared, and the choice recorded
- [ ] Section 8 complete at all seven tracks, with maps checked by the user
- [ ] Always-push, always-conserve and random strategies lose to the AI plan at each new track
- [ ] Report says whether any new track has an obvious best plan
- [ ] Fresh 2025 test run once and reported, including misses
- [ ] **User plays each new track**

### M5b: Rain (later)
Write a spec update before starting.

### M5c: Red flags (later)
Write a spec update before starting.

### M5d: Hosted game
- [ ] The TypeScript engine reproduces a recorded Python race at every track
- [ ] `make check` fails if the two versions could differ
- [ ] Playwright test completes a full race in the static build, with its real headers
- [ ] README says how to deploy it
- [ ] **User deploys it and plays a race**

### M6: Multiplayer (later)
Private rooms, with the server running the clock instead of the browser. The hosted game cannot be used for this. Write a spec update before starting.

## 10. Working rules for Claude

- Read this file at the start of each session. Plan the milestone before writing code.
- Write tests from the acceptance criteria first. Run all checks before calling anything done.
- Make routine technical decisions yourself and log notable ones in `DECISIONS.md`.
- Stop and ask before changing scope, validation targets, the data split or the tech stack.
- If the same problem survives three genuine attempts, record it in `NOTES.md` and stop.
- Never fake data, weaken a test or hard-code a result to get a pass.
- Report results honestly, including failures and assumptions.
- Print summaries, not large tables or raw API responses.
- Commit small working steps.

## 11. If the repository becomes public

- Keep downloaded data out of git. Check OpenF1's terms before publishing any derived data.
- Do not use F1 or team logos, driver photos or official branding, including in the project name.
- Keep names and colours in `config/` so fictional ones can replace them.
- State in the README that the project is unofficial, not associated with Formula 1, and credits OpenF1.
- Check the licence of any outside code before reusing it.
- The hosted game publishes derived data (fitted parameters) and real driver codes and team names. It must stay
  non-commercial and credit OpenF1 on its first screen, as OpenF1's CC BY-NC-SA 4.0 licence requires.