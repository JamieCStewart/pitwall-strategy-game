# pitwall-strategy-game

A single-player motorsport race strategy game, with race behaviour fitted to real race data.
In development: see `SPEC.md` for the design and milestones.

## Setup

Install [uv](https://docs.astral.sh/uv/), then:

```bash
uv sync
```

```bash
make check
```

A longer check plays a whole race in a real browser, once on the local server and
once as the hosted page, in two to four minutes. It needs
`npx playwright install chromium` run once in `web/`:

```bash
make race-test
```

## Play

You also need [Node.js](https://nodejs.org) 22 or later. Then:

```bash
uv run python -m f1game.play
```

The first start takes a minute to build the screen. The game then opens in your browser at
<http://127.0.0.1:8000>. Press Ctrl+C in the terminal to stop it. No race data needs downloading. Saved
races are in `data/races.sqlite`; reloading the page carries on with the current one.

Space pauses, and 1, 2 and 4 set the speed. T switches between the pit window and the track map, and G between
the gap chart and the race log. Every order has a key too, shown on its button. There are seven tracks.

## Host it on Cloudflare Pages

The game can also be a static page with no server: the race then runs in the player's browser. In the Cloudflare
dashboard, create a Pages project from this repository with these settings:

| Setting | Value |
|---|---|
| Framework preset | None |
| Root directory | `web` |
| Build command | `npm run build:static` |
| Build output directory | `dist-static` |

No environment variables are needed, and Cloudflare installs the packages itself. `web/.node-version` sets the
Node.js version, and `web/public/_headers` the security and caching headers. Every push to the production branch
then publishes a new version, after which races saved by an older version may not be continued.

To try the hosted game first, at <http://localhost:4173>:

```bash
cd web && npm ci && npm run build:static && npm run preview:static
```

Races are saved only in the player's own browser. The screen needs a window at least 1280 px wide, so it does not
suit phones.

## Run a race in the terminal

```bash
uv run python -m f1game.race Monza --seed 7 --car NOR --pit SC:HARD
```

This prints one race lap by lap. `--pit SC:HARD` calls your car in for hard tyres the moment a safety car
appears; `--pit 20.5:HARD` calls it in halfway round lap 21.

## Data and trademarks

This project is unofficial and is not associated with, endorsed by or sponsored by Formula 1 or any
of its companies or teams. Race data comes from [OpenF1](https://openf1.org), which is licensed
CC BY-NC-SA 4.0 and intended for non-commercial use. Downloaded data is not included in this repository. Values derived
from it are, in `params/` and `web/src/game/data.json`, and the hosted game publishes them, so host it only
non-commercially and keep the credit on its first screen.
