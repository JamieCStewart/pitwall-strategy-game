"""The fresh test counts once, on a committed model, and never mixes with the old test races."""

from pathlib import Path

import polars as pl
import pytest

from f1game.models.config import load_model_config
from f1game.track_evidence import report
from f1game.validation import KINDS, refuse_a_second_run, tracks_for
from tests.test_models import CONFIG as THREE_TRACKS
from tests.test_models import generated


def test_old_and_new_test_races_are_kept_apart() -> None:
    config = load_model_config()
    assert tracks_for(KINDS["training"], config) == config.tracks
    assert tracks_for(KINDS["test"], config) == ["Hungaroring", "Monza", "Catalunya"]
    assert set(tracks_for(KINDS["final"], config)) == {"Spielberg", "Singapore", "Suzuka", "Austin"}


def test_the_fresh_test_runs_once_and_only_on_a_committed_model(tmp_path: Path) -> None:
    path = tmp_path / "result.md"
    refuse_a_second_run(path, "")
    with pytest.raises(SystemExit, match="Commit the model"):
        refuse_a_second_run(path, " M params/v5.json\n")
    path.write_text("done")
    with pytest.raises(SystemExit, match="only once"):
        refuse_a_second_run(path, "")


def test_track_evidence_describes_training_races_only() -> None:
    data = generated()
    text = report(data, THREE_TRACKS)
    assert text == report(data.where(pl.col("year") < 2025), THREE_TRACKS)
    monza = next(line for line in text.splitlines() if line.startswith("| Monza"))
    assert monza.count("2: 100%") == 2
