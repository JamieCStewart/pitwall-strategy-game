"""The web server (SPEC 8.3). The browser keeps the time; everything else is decided here."""

import secrets
import tomllib
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from f1game.api.game import MAX_STEPS, SEASON, Advanced, Game, Setup, fingerprint, team_names
from f1game.api.store import Store
from f1game.api.track_map import load_map
from f1game.engine.params import COMPOUNDS
from f1game.engine.state import CANCEL, NO_CHANGE
from f1game.models.config import ROOT
from f1game.models.race_params import load_parameters, race_params, regular_entries

LAP_ON_SCREEN_S = 8.0
TRACKS = {
    "Catalunya": "Barcelona",
    **{t: t for t in ("Hungaroring", "Monza", "Spielberg", "Singapore", "Suzuka", "Austin")},
}
SAVE_EVERY = 50
DATABASE = ROOT / "data" / "races.sqlite"
Compound = Annotated[int, Field(ge=0, le=2)]


class NewRace(BaseModel):
    track: str
    team: str
    tyres: tuple[Compound, Compound]
    seed: Annotated[int, Field(ge=0, lt=2**53)] | None = None


class CarOrder(BaseModel):
    car: int
    pit: Compound | Literal["cancel"] | None = None
    mode: Annotated[int, Field(ge=0, le=2)] | None = None

    def for_engine(self) -> tuple[int, int, int]:
        pit = NO_CHANGE if self.pit is None else CANCEL if self.pit == "cancel" else self.pit
        return self.car, pit, NO_CHANGE if self.mode is None else self.mode


class AdvanceRequest(BaseModel):
    expected_step: int
    steps: Annotated[int, Field(ge=0, le=MAX_STEPS)]
    """None at all just passes on orders, as when the race is paused."""
    orders: list[CarOrder] = []
    pause_on_caution: bool = True


@cache
def setup_info() -> dict[str, Any]:
    shown = tomllib.loads((ROOT / "config" / "teams.toml").read_text())
    entries = regular_entries(load_parameters(), SEASON)
    tracks = []
    for key, name in TRACKS.items():
        params, drawn = race_params(key, SEASON), load_map(key)
        tracks.append(
            {
                "id": key,
                "name": name,
                "laps": params.laps,
                "points": drawn.points.round(1).tolist(),
                "pit_entry": params.pit.entry_fraction,
                "pit_exit": params.pit.exit_fraction,
                "pit_loss_s": params.pit.loss_s,
                # How many steps make a second on screen at normal speed.
                "steps_per_second": params.nominal_lap_s / LAP_ON_SCREEN_S / params.step_s,
            }
        )
    return {
        "tracks": tracks,
        "compounds": [c.title() for c in COMPOUNDS],
        "teams": [
            {
                "id": team,
                "name": shown.get(team, {}).get("name", team),
                "colour": shown.get(team, {}).get("colour", "#999999"),
                "drivers": [d for d, t in entries if t == team],
            }
            for team in team_names()
        ],
        "cars": [{"name": d, "team": t} for d, t in entries],
    }


class Races:
    """Races in play, rebuilt from the saved orders if the server was restarted."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.live: dict[str, Game] = {}
        self.unsaved: dict[str, int] = {}

    def create(self, wanted: NewRace) -> str:
        seed = secrets.randbits(48) if wanted.seed is None else wanted.seed
        race_id = uuid4().hex[:12]
        self.live[race_id] = Game(Setup(wanted.track, wanted.team, wanted.tyres, seed))
        self.store.create(race_id, {**wanted.model_dump(), "seed": seed}, fingerprint())
        return race_id

    def get(self, race_id: str) -> Game:
        if race_id in self.live:
            return self.live[race_id]
        saved = self.store.load(race_id)
        if saved is None:
            raise HTTPException(404, "There is no such race.")
        setup, made_with, step = saved
        if made_with != fingerprint():
            raise HTTPException(410, "The game has changed since this race, so it cannot go on.")
        game = Game(Setup(setup["track"], setup["team"], tuple(setup["tyres"]), setup["seed"]))
        game.replay(step, self.store.orders(race_id))
        self.live[race_id] = game
        return game

    def advance(self, race_id: str, wanted: AdvanceRequest) -> tuple[Game, Advanced]:
        game = self.get(race_id)
        now = game.state.step
        if wanted.expected_step != now:
            # The same request again: its answer was lost, so give it once more.
            again = wanted.steps or wanted.orders
            if game.last and again and game.last.from_step == wanted.expected_step:
                return game, game.last
            raise HTTPException(409, f"The race is at step {now}, not {wanted.expected_step}.")
        orders = [o.for_engine() for o in wanted.orders]
        if any(car not in game.mine for car, _, _ in orders):
            raise HTTPException(422, "Orders can only be given to your own cars.")
        # Orders given while paused are carried out on the spot, so the player sees them stand.
        steps = max(wanted.steps, 1) if orders else wanted.steps
        done = game.advance(steps, orders, wanted.pause_on_caution)
        due = game.state.step - self.unsaved.get(race_id, 0) >= SAVE_EVERY
        if orders or done.stopped or due:
            self.store.save(race_id, game.state.step, [(now, *o) for o in orders])
            self.unsaved[race_id] = game.state.step
        return game, done


def create_app(database: Path | str = DATABASE) -> FastAPI:
    app = FastAPI(title="Pit wall")
    races = Races(Store(database))

    # These are `async` so that they run one at a time: a race is never advanced twice at once.
    @app.get("/api/setup")
    async def setup() -> dict[str, Any]:
        return setup_info()

    @app.post("/api/races", status_code=201)
    async def create(wanted: NewRace) -> dict[str, Any]:
        if wanted.track not in TRACKS:
            raise HTTPException(422, "Unknown track.")
        if wanted.team not in team_names():
            raise HTTPException(422, "Unknown team.")
        race_id = races.create(wanted)
        return describe(race_id, races.get(race_id))

    @app.get("/api/races/{race_id}")
    async def read(race_id: str) -> dict[str, Any]:
        return describe(race_id, races.get(race_id))

    @app.post("/api/races/{race_id}/advance")
    async def advance(race_id: str, wanted: AdvanceRequest) -> dict[str, Any]:
        game, done = races.advance(race_id, wanted)
        return {**vars(done), "view": game.view()}

    @app.get("/api/races/{race_id}/results")
    async def results(race_id: str) -> dict[str, Any]:
        game = races.get(race_id)
        if not game.over:
            raise HTTPException(409, "The race is not over.")
        return game.results()

    built = ROOT / "web" / "dist"
    if built.is_dir():
        app.mount("/", StaticFiles(directory=built, html=True))
    return app


def describe(race_id: str, game: Game) -> dict[str, Any]:
    return {
        "id": race_id,
        "track": game.setup.track,
        "team": game.setup.team,
        "progress": game.state.progress[0].tolist(),
        "gaps": game.gaps(),
        "view": game.view(),
    }
