"""Write what the hosted game needs from Python: `uv run python -m f1game.export`.

The hosted game (SPEC 8.4) has no server, so `web/src/game/` runs the race in TypeScript. This
module gives it two things, both committed:

- `data.json`: every parameter, track outline and rival plan, already worked out here.
- `recorded/`: whole races played by the Python game, which the TypeScript must reproduce.
"""

import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

from f1game.ai.strategies import candidate_plans, stint_orders
from f1game.api.app import TRACKS, setup_info
from f1game.api.game import SEASON, Game, Setup, fingerprint, team_names
from f1game.engine.params import RaceParams
from f1game.models.config import ROOT
from f1game.models.race_params import race_params

GAME = ROOT / "web" / "src" / "game"
CHUNK = 20
"""Steps between looks at a recorded race."""
VIEW_EVERY = 1000
SPREAD_S = 6.0
"""As in `choose_rivals`: how quickly slower plans become rarer."""


def _plain(value: Any) -> Any:  # noqa: ANN401
    if isinstance(value, np.ndarray | np.generic):
        return value.tolist()
    raise TypeError(f"cannot write {type(value)}")


def to_text(value: Any) -> str:  # noqa: ANN401
    return json.dumps(value, default=_plain, allow_nan=False, separators=(",", ":")) + "\n"


def rival_plans(params: RaceParams) -> list[dict[str, Any]]:
    """The plans rivals choose from: how much each is favoured, and its tyres in every order."""
    plans = candidate_plans(params)
    out = []
    for plan in plans:
        orders, share = stint_orders(plan, params)
        out.append(
            {
                "weight": float(np.exp(-(plan.cost_s - plans[0].cost_s) / SPREAD_S)),
                "up_to": share.cumsum(),
                "orders": [{"compounds": o.compounds, "stop_laps": o.stop_laps} for o in orders],
            }
        )
    return out


def game_data() -> dict[str, Any]:
    tracks = {}
    for track in TRACKS:
        params = race_params(track, SEASON)
        tracks[track] = {"params": asdict(params), "plans": rival_plans(params)}
    return {"setup": setup_info(), "teams": team_names(), "tracks": tracks}


def source_hash() -> str:
    """Changes whenever the recorded races may no longer be what the Python game does."""
    digest = hashlib.sha256(fingerprint().encode())
    for name in ("game", "moments", "pitwall"):
        source = Path(__file__).parent / "api" / f"{name}.py"
        digest.update(source.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def recorded_race(number: int) -> dict[str, Any]:
    """A race at one track, with orders of every kind given to both of the player's cars."""
    track = list(TRACKS)[number % len(TRACKS)]
    team = team_names()[number % len(team_names())]
    setup = Setup(track, team, (number % 3, (number + 1) % 3), 1000 + number)
    game = Game(setup)
    first, second = game.mine
    laps = game.params.laps
    # By the lap the leader is on: stops, a cancelled stop and pace modes.
    script = {
        2: [(first, -1, 0), (second, -1, 2)],
        6: [(first, -1, 1), (second, (number + 2) % 3, 1)],
        7: [(second, -2, -1)],
        laps // 3: [(first, (number + 2) % 3, -1)],
        laps // 3 + 2: [(second, (number + number % 2) % 3, 0)],
        2 * laps // 3: [(first, (number + 1) % 3, 2)],
    }
    orders, positions, views, stopped = [], [], [], []
    while not game.over:
        step = game.state.step
        if step % VIEW_EVERY == 0:
            # A copy, since a view shares its cautions with the race, which goes on changing them.
            views.append(json.loads(to_text(game.view())))
        now = script.pop(int(game.state.lap[0].max()), [])
        orders += [(step, *o) for o in now]
        # Never pausing for cautions keeps the looks evenly spaced; compound warnings still stop it.
        done = game.advance(CHUNK - step % CHUNK, now, False)
        if done.stopped:
            stopped.append((game.state.step, done.stopped))
        if game.state.step % (10 * CHUNK) == 0:
            positions.append([round(p, 6) for p in game.state.progress[0].tolist()])
    return {
        "source": source_hash(),
        "setup": asdict(setup),
        "orders": orders,
        "positions": positions,
        "stopped": stopped,
        "views": views,
        "end": game.view(),
        "results": game.results(),
    }


def main() -> None:
    (GAME / "recorded").mkdir(parents=True, exist_ok=True)
    (GAME / "data.json").write_text(to_text(game_data()))
    with ProcessPoolExecutor() as pool:
        races = list(pool.map(recorded_race, range(len(TRACKS))))
    for track, race in zip(TRACKS, races, strict=True):
        (GAME / "recorded" / f"{track}.json").write_text(to_text(race))
        found = {e["kind"] for e in race["results"]["events"]}
        print(f"{track}: {race['end']['step']} steps, with {', '.join(sorted(found))}")


if __name__ == "__main__":
    main()
