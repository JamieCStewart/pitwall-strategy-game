"""SPEC 8.4: the hosted game plays the same race as this one, so its files must be up to date."""

import json

import pytest

from f1game.api.app import TRACKS
from f1game.export import GAME, game_data, recorded_race, source_hash, to_text

STALE = "run `uv run python -m f1game.export`, then change web/src/game/ until its tests pass"


def test_the_hosted_game_has_the_current_parameters() -> None:
    assert (GAME / "data.json").read_text() == to_text(game_data()), STALE


@pytest.mark.parametrize("track", TRACKS)
def test_recorded_races_come_from_the_current_code(track: str) -> None:
    saved = json.loads((GAME / "recorded" / f"{track}.json").read_text())
    assert saved["source"] == source_hash(), STALE


def test_a_recorded_race_is_what_this_game_does() -> None:
    track = list(TRACKS)[2]
    saved = json.loads((GAME / "recorded" / f"{track}.json").read_text())
    assert json.loads(to_text(recorded_race(2))) == saved, STALE
