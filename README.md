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

A longer check plays a whole race in a real browser, in about two minutes. It needs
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

## Run a race in the terminal

```bash
uv run python -m f1game.race Monza --seed 7 --car NOR --pit SC:HARD
```

This prints one race lap by lap. `--pit SC:HARD` calls your car in for hard tyres the moment a safety car
appears; `--pit 20.5:HARD` calls it in halfway round lap 21.

## Data and trademarks

This project is unofficial and is not associated with, endorsed by or sponsored by Formula 1 or any
of its companies or teams. Race data comes from [OpenF1](https://openf1.org), which is licensed
CC BY-NC-SA 4.0 and intended for non-commercial use. Downloaded data is not included in this repository.
