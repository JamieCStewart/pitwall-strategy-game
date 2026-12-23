"""Command line: `uv run python -m f1game.models` fits everything from the clean data."""

import json

from f1game.models.charts import draw_all
from f1game.models.config import ROOT, load_model_config
from f1game.models.data import load_dry_races
from f1game.models.fit import VERSION, fit_all, parameters
from f1game.models.report import model_report


def main() -> None:
    config = load_model_config()
    models = fit_all(load_dry_races(), config)
    values = parameters(models, config)
    path = ROOT / "params" / f"v{VERSION}.json"
    path.write_text(json.dumps(values, indent=1) + "\n")
    draw_all(models, config, ROOT / "reports" / "m2")
    report = ROOT / "reports" / "m2-models.md"
    report.write_text(model_report(models, config))
    print(f"{len(values['flags'])} values flagged. Parameters: {path}. Report: {report}")


if __name__ == "__main__":
    main()
