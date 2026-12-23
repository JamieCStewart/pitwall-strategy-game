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

## Run a race

```bash
uv run python -m f1game.race Monza --seed 7 --car NOR --pit SC:HARD
```

This prints one race lap by lap. `--pit SC:HARD` calls your car in for hard tyres the moment a safety car
appears; `--pit 20.5:HARD` calls it in halfway round lap 21.

## Data and trademarks

This project is unofficial and is not associated with, endorsed by or sponsored by Formula 1 or any
of its companies or teams. Race data comes from [OpenF1](https://openf1.org), which is licensed
CC BY-NC-SA 4.0 and intended for non-commercial use. Downloaded data is not included in this repository.
