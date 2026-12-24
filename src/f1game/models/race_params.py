"""Build the engine's parameters from the fitted parameter file and the race rules."""

import json
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from f1game.engine.params import (
    COMPOUNDS,
    CarParams,
    CautionParams,
    FollowingParams,
    ModeParams,
    PitParams,
    RaceParams,
    StartParams,
    Table,
    TyreParams,
    VariationParams,
)
from f1game.models.config import ROOT, load_model_config
from f1game.models.fit import VERSION

Entry = tuple[str, str]
"""Driver code and team."""


def load_parameters(version: int = VERSION) -> dict[str, Any]:
    values: dict[str, Any] = json.loads((ROOT / "params" / f"v{version}.json").read_text())
    return values


def regular_entries(parameters: dict[str, Any], year: int) -> list[Entry]:
    """The two drivers with most races in each team, fastest first."""
    entries = parameters["pace"][str(year)]["entries"]
    kept: list[Entry] = []
    for team in dict.fromkeys(e["team"] for e in entries):
        mine = sorted((e for e in entries if e["team"] == team), key=lambda e: -e["gap_pct"]["n"])
        kept += [(e["driver"], team) for e in mine[:2]]
    order = {(e["driver"], e["team"]): i for i, e in enumerate(entries)}
    return sorted(kept, key=order.__getitem__)


def _table(observed: dict[str, Any]) -> Table:
    pairs = sorted((float(q), v) for q, v in observed["values"].items())
    return Table(np.array([q for q, _ in pairs]), np.array([v for _, v in pairs], float))


def _gained_tables(zones: dict[str, Any], cars: int) -> tuple[Table, ...]:
    """Places gained on lap 1 for each grid slot, as evenly spread draws from what was observed."""
    tables = []
    for slot in range(1, cars + 1):
        zone = list(zones)[-1]
        for name in zones:
            low, high = (int(part) for part in name.split("-"))
            if low <= slot <= high:
                zone = name
        seen = zones[zone]["values"]
        gained = np.repeat([float(g) for g in seen], list(seen.values()))
        gained = np.sort(np.clip(gained, slot - cars, slot - 1))
        tables.append(Table((np.arange(len(gained)) + 0.5) / len(gained), gained))
    return tuple(tables)


def race_params(
    track: str,
    year: int,
    entries: Sequence[Entry] | None = None,
    parameters: dict[str, Any] | None = None,
    rules_path: Path = ROOT / "config" / "race.toml",
) -> RaceParams:
    fitted = parameters or load_parameters()
    rules, config = tomllib.loads(rules_path.read_text()), load_model_config()
    entries = entries or regular_entries(fitted, year)
    here, season = fitted["tracks"][track], fitted["pace"][str(year)]
    pace = {(e["driver"], e["team"]): e["gap_pct"]["value"] for e in season["entries"]}
    for driver, team in entries:  # a stand-in with no fitted pace gets the team's average
        if (driver, team) not in pace:
            pace[driver, team] = float(np.mean([v for (_, t), v in pace.items() if t == team]))
    variation, pit = fitted["variation"], fitted["pit_stops"]
    typical = variation["typical_spread_pct"]["value"]
    spread = variation["driver_spread_pct"]
    teams = list(dict.fromkeys(t for _, t in entries))
    cautions = [fitted["cautions"][s] for s in ("safety_car", "vsc")]
    multiplier = [here["caution_multiplier"][s]["value"] for s in ("safety_car", "vsc")]

    def tyres(name: str) -> Any:  # noqa: ANN401
        return np.array([here["tyres"][c][name]["value"] for c in COMPOUNDS])

    follow, modes = rules["following"], rules["modes"]
    return RaceParams(
        laps=rules["tracks"][track]["laps"],
        step_s=rules["step_s"],
        base_lap_s=here["base_lap_s"]["value"],
        fuel_s=fitted["fuel"]["s_per_kg"]["value"] * fitted["fuel"]["start_kg"]["value"],
        tyres=TyreParams(
            tyres("offset_s"),
            tyres("wear_s_per_lap"),
            tyres("cliff_age"),
            tyres("cliff_s_per_lap"),
            fitted["race_wear_spread"]["value"],
        ),
        cars=CarParams(
            name=tuple(d for d, _ in entries),
            team=np.array([teams.index(t) for _, t in entries]),
            pace_pct=np.array([pace[e] for e in entries]),
            spread_pct=np.array(
                [spread[d]["value"] if d in spread else typical for d, _ in entries]
            ),
        ),
        pit=PitParams(
            entry_fraction=here["pit_entry_fraction"]["value"],
            exit_fraction=rules["pit"]["exit_fraction"],
            loss_s=here["pit_loss_s"]["value"] - rules["pit"]["rejoin_traffic_s"],
            caution_ratio=np.array(
                [
                    1.0,
                    *(
                        c["pit_loss_ratio"]["value"] * scale
                        for c, scale in zip(
                            cautions, rules["pit"]["caution_loss_scale"], strict=True
                        )
                    ),
                ]
            ),
            typical_stop_s=pit["stationary_s"]["value"],
            stop_s=_table(pit["stationary_quantiles_s"]),
            slow_chance=pit["slow_stop_chance"]["value"],
            slow_stop_s=_table(pit["slow_stop_quantiles_s"]),
        ),
        cautions=CautionParams(
            lap_1_chance=np.array([c["lap_1_chance"]["value"] for c in cautions]),
            chance_per_lap=np.array(
                [
                    c["chance_per_lap"]["value"] * m
                    for c, m in zip(cautions, multiplier, strict=True)
                ]
            ),
            seconds=(
                _table(cautions[0]["seconds_quantiles"]),
                _table(cautions[1]["seconds_quantiles"]),
            ),
            lap_time_ratio=np.array([c["lap_time_ratio"]["value"] for c in cautions]),
        ),
        variation=VariationParams(
            race_day_sd_pct=season["race_day_sd_pct"]["value"],
            shape=_table(variation["shape_quantiles"]),
            slow_chance=variation["slow_lap_chance"]["value"],
            slow_least_pct=variation["slow_lap_least_pct"]["value"],
            slow_mean_pct=variation["slow_lap_extra_pct"]["value"],
        ),
        following=FollowingParams(
            min_gap_s=follow["min_gap_s"],
            settle_gap_s=(follow["settle_gap_s"][0], follow["settle_gap_s"][1]),
            settle_laps=follow["settle_laps"],
            press_s=follow["press_s"],
            settle_rate=follow["settle_rate"],
            queue_gap_s=follow["queue_gap_s"],
            pass_gap_s=config.overtake_max_gap_s,
            pass_intercept=here["overtaking_intercept"]["value"],
            pass_slope=fitted["overtaking_slope_per_s"]["value"],
            pass_gap_slope=fitted["overtaking_gap_slope_per_s"]["value"],
            pass_s=follow["pass_s"],
        ),
        start=StartParams(
            extra_s=fitted["start"]["lap_1_extra_s"]["value"],
            spacing_s=fitted["start"]["spacing_after_lap_1_s"]["value"],
            grid_gap_s=rules["start"]["grid_gap_s"],
            gained=_gained_tables(fitted["lap_1_places_gained"], len(entries)),
        ),
        modes=ModeParams(
            np.array(modes["lap_time_s"]),
            np.array(modes["tyre_wear"]),
            np.array(modes["slow_lap_chance"]),
        ),
        retire_lap_1=fitted["retirements"]["lap_1_chance"]["value"],
        retire_per_lap=fitted["retirements"]["chance_per_lap"]["value"],
    )
