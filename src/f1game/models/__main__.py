"""Command line.

`uv run python -m f1game.models` fits everything from the clean data of every race.
`uv run python -m f1game.models --small` refits only what a small download is enough for: how wear
varies between races, and the cliff ages. It keeps every other value from the previous file.
"""

import argparse
import json
from typing import Any

from f1game.models.charts import draw_all
from f1game.models.config import ROOT, ModelConfig, load_model_config
from f1game.models.data import RaceData, is_training, load_dry_races
from f1game.models.fit import VERSION, fit_all, parameters, to_json
from f1game.models.laptime import COMPOUNDS, cliff_age
from f1game.models.race_params import load_parameters
from f1game.models.race_wear import race_factors, spread
from f1game.models.report import model_report


def save(values: dict[str, Any]) -> None:
    path = ROOT / "params" / f"v{VERSION}.json"
    path.write_text(json.dumps(values, indent=1) + "\n")
    print(f"Parameters: {path}")


def everything(data: RaceData, config: ModelConfig) -> None:
    races, needed = (
        data.where(is_training(config)).races.height,
        load_parameters(VERSION - 1)["training_races"],
    )
    if races < needed:
        raise SystemExit(
            f"Only {races} training races are downloaded; the current values used {needed}."
            " Run `uv run python -m f1game.ingest` first."
        )
    models = fit_all(data, config)
    values = parameters(models, config)
    save(values)
    draw_all(models, config, ROOT / "reports" / "m5a")
    report = ROOT / "reports" / "m5a-models.md"
    report.write_text(model_report(models, config))
    print(f"{len(values['flags'])} values flagged. Report: {report}")


def small(data: RaceData, config: ModelConfig) -> None:
    factors = race_factors(data.laps, config)
    for f in factors:
        print(f"{f.track:<20} {f.year}  {f.value:5.2f} ± {f.error:.2f} of the track's usual wear")
    estimate = spread(factors)
    print(f"Spread between races: {estimate.value:.2f} ± {estimate.uncertainty:.2f}")
    values = load_parameters(VERSION - 1)
    training = data.where(is_training(config)).laps
    for track in config.tracks:
        ages = {c: cliff_age(training, c, track, config) for c in COMPOUNDS}
        for c, age in ages.items():
            values["tracks"][track]["tyres"][c]["cliff_age"] = to_json(age)
        print(f"{track:<20} cliff from lap", {c: round(a.value) for c, a in ages.items()})
    save({**values, "version": VERSION, "race_wear_spread": to_json(estimate)})


def main() -> None:
    parser = argparse.ArgumentParser(description="Fit the model parameters.")
    parser.add_argument("--small", action="store_true", help="refit only what few races allow")
    args = parser.parse_args()
    fit = small if args.small else everything
    fit(load_dry_races(), load_model_config())


if __name__ == "__main__":
    main()
