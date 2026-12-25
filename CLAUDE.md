# CLAUDE.md

Unofficial F1 strategy game. **Read `SPEC.md` at the start of each session**: it is the source of
truth for scope, data, models, targets and milestones.

## Commands

| Command | Purpose |
|---|---|
| `uv sync` | Install Python and dependencies |
| `make check` | Run every check: format, lint, types, tests, browser code (needs Node.js) |
| `uv run python -m f1game.play` | Build the screen if needed, start the server and open the game |
| `cd web && npm run check` | Type-check and test the browser code alone |
| `make race-test` | Play a full race in a real browser (Playwright), on the server and in the hosted build |
| `uv run python -m f1game.export` | Update the hosted game's data and recorded races. Run after changing the engine, rivals, rules or parameters |
| `cd web && npm run build:static` | Build the hosted game into `web/dist-static/` |
| `make fix` | Apply formatting and lint fixes |
| `uv run python -m f1game.ingest` | Download (once) and clean every race except the fresh test races, in about 26 minutes |
| `uv run python -m f1game.ingest 2024 9617` | Download, clean and report on one race |
| `uv run python -m f1game.ingest --small` | Only the 19 races a prototype needs, in about 8 minutes |
| `uv run python -m f1game.models --small` | Refit only race-to-race wear and cliff ages; keeps all other parameters |
| `uv run python -m f1game.models` | Fit all parameters (needs every race), and write charts and the model report |
| `uv run python -m f1game.race Monza --car NOR --pit SC:HARD` | Run one race and print it lap by lap |
| `uv run python -m f1game.validation` | Compare simulated with 2024 races, for tuning |
| `uv run python -m f1game.track_evidence` | Show what sets each track apart, from 2023-2024 |
| `uv run python -m f1game.validation --test` | Compare with 2025 at the first three tracks; never tune on this |
| `uv run python -m f1game.validation --final-test` | The fresh 2025 test. **Runs once**: only when the user says the model is final |
| `uv run python -m f1game.balance` | Check that strategies are balanced, with equal cars; about 25 minutes |
| `uv run pytest tests/test_x.py -k name` | Run one test |

## Layout

- `src/f1game/`: `ingest/` (download, clean), `models/` (fit), `engine/` (simulate), `ai/`, `api/`
- `config/`: thresholds and race rules; `params/`: fitted parameters, committed
- `data/`: git-ignored; `raw/` holds untouched API responses, `clean/` holds Parquet
- `reports/`: data quality, model fit and validation reports
- `web/`: React app. It paces and draws the race; the server decides everything
- `web/src/game/`: the hosted game's engine (SPEC 8.4), a TypeScript copy of `engine/`, `ai/` and `api/`

`engine/` imports nothing from the rest of `f1game`, nor any I/O, web or database library.
`tests/test_engine_boundary.py` enforces this.

**Python is the reference.** After changing `engine/`, `ai/`, `api/game.py`, `api/moments.py`, `api/pitwall.py`,
`params/` or `config/`, run the export and change `web/src/game/` until `npm run check` passes. Never edit
`data.json` or `recorded/` by hand.

## Working rules (SPEC section 10)

- Plan the milestone before writing code. One milestone at a time, then stop for the user.
- Write tests from the acceptance criteria first. Run `make check` before calling anything done.
- Make routine technical decisions yourself and log notable ones in `DECISIONS.md`.
- Stop and ask before changing scope, validation targets, the data split or the tech stack.
- If the same problem survives three genuine attempts, record it in `NOTES.md` and stop.
- Never fake data, weaken a test or hard-code a result to get a pass.
- Report results honestly, including failures and assumptions.
- Print summaries, not large tables or raw API responses.
- Commit small working steps.

## Race data

Only refitting, validation and track evidence need `data/`. Do not download it again: attach the private
repository `JamieCStewart/pitwall-data` (`add_repo`), clone it beside this one, then run
`mkdir -p data && cp -r ../pitwall-data/clean data/`. It has every race except the held-back 2025 tests.
Raw responses are not in it, so changing the cleaning code needs a full download, then an update there.
This repository is public: never commit race data here.

Tests use saved fixtures, never the live API. OpenF1 access in a cloud session needs an environment
that allows `api.openf1.org`.
