"""The fits must recover parameters we choose, from laps we generate."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import cache

import numpy as np
import polars as pl
import pytest

from f1game.ingest.client import Row
from f1game.ingest.schema import build
from f1game.models.config import ModelConfig, load_model_config
from f1game.models.data import RaceData, forced_visits, is_test, prepare
from f1game.models.estimate import Estimate, least_squares, pool
from f1game.models.events import fit_overtaking, logistic
from f1game.models.fit import Models, fit_all, parameters, plausibility_flags
from f1game.models.laptime import cliff_age, thin_soft_wear
from f1game.models.race_wear import race_factors, spread

OFFSET = {"SOFT": -0.6, "MEDIUM": 0.0, "HARD": 0.5}
WEAR = {"SOFT": 0.12, "MEDIUM": 0.08, "HARD": 0.04}
BASE = {
    "Hungaroring": 80.0,
    "Monza": 82.0,
    "Catalunya": 77.0,
    "Jeddah": 68.0,
    "Austin": 98.0,
    "Baku": 105.0,
}
PIT_LOSS, LAPS, SPREAD = 22.0, 60, 0.2
TEAM_GAP = [0.0, 0.4, 0.8, 1.2, 1.6]
START = datetime(2023, 1, 1, tzinfo=UTC)
# Three playable tracks keep this quick. Austin is held out but not playable, like the reserve.
CONFIG = replace(load_model_config(), tracks=["Hungaroring", "Monza", "Catalunya"])


def true_gap(driver: int) -> float:
    return TEAM_GAP[driver // 2] + 0.1 * (driver % 2)


@cache
def generated() -> RaceData:
    """Ten cars, three years at six tracks, two stops each, and one safety car per race."""
    rng = np.random.default_rng(1)
    races: list[Row] = []
    laps: list[Row] = []
    stops: list[Row] = []
    results: list[Row] = []
    status: list[Row] = []
    key = 0
    for year in (2023, 2024, 2025):
        for circuit, base in BASE.items():
            key += 1
            begin = START + timedelta(days=key)
            caution = begin + timedelta(seconds=20 * base)
            races.append(
                {
                    "session_key": key,
                    "meeting_key": key,
                    "year": year,
                    "meeting_name": circuit,
                    "circuit": circuit,
                    "circuit_key": 1,
                    "started_at": begin,
                    "finished_at": begin + timedelta(hours=2),
                    "laps": LAPS,
                    "wet_race": False,
                    "rain_reported": False,
                    "track_temp_c": 40.0,
                    "air_temp_c": 20.0,
                }
            )
            for name in ("safety_car", "vsc"):
                at = caution + timedelta(seconds=(name == "vsc") * 20 * base)
                status.append(
                    {
                        "session_key": key,
                        "status": name,
                        "sector": None,
                        "started_at": at,
                        "ended_at": at + timedelta(seconds=6 * base),
                    }
                )
            for car in range(10):
                clock = begin
                order = [["SOFT", "MEDIUM", "HARD"], ["HARD", "SOFT", "MEDIUM"]][car % 2]
                # Some stop under each caution so its pit loss can be measured.
                change = (
                    {21 + car % 2: 1, 42 + car % 2: 2} if car < 4 else {12 + car: 1, 34 + car: 2}
                )
                stint, fitted_at = 0, 1
                for lap in range(1, LAPS + 1):
                    compound, age = order[stint], lap - fitted_at
                    slow = [
                        s["status"]
                        for s in status
                        if s["session_key"] == key
                        and s["started_at"] < clock + timedelta(seconds=base)
                        and s["ended_at"] > clock
                    ]
                    time = (
                        base * (1 + true_gap(car) / 100)
                        + 3.3 * (1 - (lap - 1) / LAPS)
                        + OFFSET[compound]
                        + WEAR[compound] * age
                        + rng.normal(0, SPREAD)
                    )
                    if slow:
                        time = base * 1.5
                    reasons = list(slow) + (["lap_1"] if lap == 1 else [])
                    if lap in change:
                        reasons.append("in_lap")
                        time += PIT_LOSS * (0.5 if slow else 1)
                        stops.append(
                            {
                                "session_key": key,
                                "driver_number": car,
                                "lap": lap,
                                "exited_at": clock,
                                "lane_s": 20.0,
                                "stationary_s": 12.0 if car == 9 else 2.5 + 0.1 * (car % 3),
                                "track_status": slow,
                                "pending_penalty_s": 5.0 if car == 8 else 0.0,
                            }
                        )
                    if lap - 1 in change:
                        reasons.append("out_lap")
                    laps.append(
                        {
                            "session_key": key,
                            "driver_number": car,
                            "lap": lap,
                            "started_at": clock,
                            "lap_time_s": time,
                            "sector_1_s": None,
                            "sector_2_s": None,
                            "sector_3_s": None,
                            "stint": stint + 1,
                            "compound": compound,
                            "tyre_age": age,
                            "position": car + 1,
                            "track_status": slow,
                            "gap_ahead_s": 5.0,
                            "line_gap_s": 5.0,
                            "clean_air": True,
                            "exclusions": reasons,
                            "usable": not reasons,
                        }
                    )
                    clock += timedelta(seconds=time)
                    if lap in change:
                        stint, fitted_at = change[lap], lap + 1
                results.append(
                    {
                        "session_key": key,
                        "driver_number": car,
                        "driver": f"D{car}",
                        "team": f"T{car // 2}",
                        "grid": car + 1,
                        "start_position": car + 1,
                        "finish": car + 1,
                        "laps": LAPS,
                        "dnf": False,
                        "dns": False,
                        "dsq": False,
                        "total_time_s": None,
                    }
                )
    # Cars never run close together here, so give the traffic and passing fits something to use.
    laps_frame = build("laps", laps).with_columns(
        line_gap_s=pl.when(pl.col("lap") % 7 == 0)
        .then(0.5)
        .when(pl.col("lap") % 7 == 1)
        .then(1.5)
        .otherwise(5.0),
    )
    laps_frame = laps_frame.with_columns(
        clean_air=pl.col("line_gap_s") > 2,
        lap_time_s=pl.col("lap_time_s")
        + pl.when(~pl.col("usable"))
        .then(0.0)
        .when(pl.col("line_gap_s") == 0.5)
        .then(0.6)
        .when(pl.col("line_gap_s") == 1.5)
        .then(0.3)
        .otherwise(0.0),
    )
    return prepare(
        build("races", races),
        laps_frame,
        build("pit_stops", stops),
        build("results", results),
        build("track_status", status),
    )


@pytest.fixture(scope="module")
def models() -> Models:
    return fit_all(generated(), CONFIG)


def near(estimate: Estimate, truth: float, slack: float) -> bool:
    return abs(estimate.value - truth) <= slack


def test_tyre_offset_and_wear_are_recovered(models: Models) -> None:
    for compounds in models.tyres.values():
        for c, tyre in compounds.items():
            assert near(tyre.offset_s, OFFSET[c], 0.15), c
            assert near(tyre.wear_s_per_lap, WEAR[c], 0.012), c
            assert tyre.wear_s_per_lap.source == "fitted"
            assert tyre.cliff_age.source == tyre.cliff_s_per_lap.source == "assumed"


def test_driver_pace_and_base_lap_are_recovered(models: Models) -> None:
    assert models.pace.keys() == {2023, 2024, 2025}
    for (driver, _), gap in models.pace[2024].gap_pct.items():
        assert near(gap, true_gap(int(driver[1:])), 0.08)
    for track in CONFIG.tracks:
        assert near(models.base_s[track], BASE[track], 0.2)


def test_traffic_variation_and_pit_loss_are_recovered(models: Models) -> None:
    average_lap = float(np.mean(list(BASE.values()))) + 3
    assert near(models.traffic["close"], 0.6, 0.05)
    assert near(models.traffic["near"], 0.3, 0.05)
    assert near(models.variation.typical_spread_pct, 100 * SPREAD / average_lap, 0.015)
    for loss in models.pit.green_loss_s.values():
        assert near(loss, PIT_LOSS, 0.4)
    for ratio in models.pit.caution_ratio.values():
        assert near(ratio, 0.5, 0.05)


def test_stops_serving_a_penalty_do_not_count_as_slow(models: Models) -> None:
    # Car 9 always stops for 12 s; car 8 has a penalty pending and is left out.
    assert near(models.pit.slow_stop_chance, 1 / 9, 0.001)


def test_cautions_and_retirements(models: Models) -> None:
    caution = models.cautions["safety_car"]
    assert near(caution.lap_1_chance, 0, 0)
    assert near(caution.chance_per_lap, 1 / (LAPS - 1), 1e-9)
    assert near(caution.lap_time_ratio, 1.5, 0.08)
    assert near(models.retirements.chance_per_lap, 0, 0)


def test_the_test_races_change_nothing(models: Models) -> None:
    """SPEC 7: wreck every 2025 race at the chosen tracks and the parameters stay the same."""
    data = generated()
    wrecked = replace(
        data,
        laps=data.laps.with_columns(
            lap_time_s=pl.when(is_test(CONFIG)).then(500.0).otherwise(pl.col("lap_time_s"))
        ),
        stops=data.stops.with_columns(
            stationary_s=pl.when(is_test(CONFIG)).then(40.0).otherwise(pl.col("stationary_s"))
        ),
    )
    assert parameters(fit_all(wrecked, CONFIG), CONFIG) == parameters(models, CONFIG)


def test_wear_spread_between_races_is_recovered(models: Models) -> None:
    """Identical races show almost no spread; races that differ show how much."""
    assert models.race_wear_spread.value < 0.06
    data = generated()
    factor = {
        (t, y): 1 + (0.3 if i % 2 else -0.3) * (1 if y == 2023 else -1)
        for i, t in enumerate(BASE)
        for y in (2023, 2024)
    }
    extra = [
        (factor.get((t, y), 1) - 1) * WEAR[c] * a
        for t, y, c, a in data.laps.select("circuit", "year", "compound", "tyre_age").iter_rows()
    ]
    laps = data.laps.with_columns(lap_time_s=pl.col("lap_time_s") + pl.Series(extra))
    found = spread(race_factors(laps, CONFIG))
    # Factors of 0.7 and 1.3 are 0.6 apart, as races with a deviation of 0.6 / sqrt(2) would be.
    assert near(found, 0.6 / 2**0.5, 0.06)


def test_thin_compounds_are_pooled() -> None:
    data = generated()
    scarce = (pl.col("circuit") == "Monza") & (pl.col("compound") == "SOFT")
    laps = data.laps.with_columns(usable=pl.col("usable") & ~(scarce & (pl.col("lap") > 5)))
    tyre = fit_all(replace(data, laps=laps), CONFIG).tyres["Monza"]["SOFT"]
    assert tyre.offset_s.source == "pooled"
    assert near(tyre.offset_s, OFFSET["SOFT"], 0.15)
    assert tyre.wear_s_per_lap.source == "assumed"
    ratio = CONFIG.tyres.thin_soft_wear_ratio
    assert near(tyre.wear_s_per_lap, ratio * WEAR["SOFT"], ratio * 0.02)


def test_every_parameter_records_its_origin(models: Models) -> None:
    values = parameters(models, CONFIG)
    json.dumps(values, allow_nan=False)
    loose = []

    def walk(node: object, path: str) -> None:
        if isinstance(node, dict):
            if "source" in node and ("value" in node or "values" in node):
                assert node["source"] in ("fitted", "pooled", "assumed")
                assert {"n", "uncertainty"} <= node.keys()
                return
            for k, v in node.items():
                walk(v, f"{path}/{k}")
        elif isinstance(node, list) and path != "/flags":
            for item in node:
                walk(item, path)
        elif isinstance(node, int | float) and path not in ("/version", "/training_races"):
            loose.append(path)

    walk(values, "")
    assert set(loose) == {"/training_years"}


def test_implausible_values_are_flagged_and_kept(models: Models) -> None:
    assert not any("wear is" in f for f in plausibility_flags(models, CONFIG))
    monza = models.tyres["Monza"]
    bad = replace(monza["HARD"], wear_s_per_lap=Estimate(-0.05, 0.01, 200, "fitted"))
    changed = replace(models, tyres={**models.tyres, "Monza": {**monza, "HARD": bad}})
    flags = plausibility_flags(changed, CONFIG)
    assert any("Monza HARD wear is -0.05" in f and "beyond" in f for f in flags)
    saved = parameters(changed, CONFIG)["tracks"]["Monza"]["tyres"]["HARD"]
    assert saved["wear_s_per_lap"]["value"] == -0.05


def test_overtaking_fit_recovers_the_curve() -> None:
    rng = np.random.default_rng(2)
    config: ModelConfig = replace(CONFIG, tracks=["a", "b"])
    truth = {"a": -3.0, "b": -1.5, "c": -2.0}
    circuit = rng.choice(list(truth), 20_000)
    advantage = rng.normal(0.3, 0.7, len(circuit))
    gap = rng.uniform(0, 1.5, len(circuit))
    score = np.array([truth[c] for c in circuit]) + 2 * advantage - 3 * (gap - 1)
    chance = 1 / (1 + np.exp(-score))
    pairs = pl.DataFrame(
        {
            "circuit": circuit,
            "advantage_s": advantage,
            "gap_s": gap,
            "passed": rng.random(len(circuit)) < chance,
        }
    )
    model = fit_overtaking(pairs, config)
    assert near(model.slope_per_s, 2.0, 0.1)
    assert near(model.gap_slope_per_s, -3.0, 0.2)
    assert near(model.track_intercept["a"], -3.0, 0.15)
    assert near(model.track_intercept["b"], -1.5, 0.15)


def test_logistic_survives_a_track_with_no_passes() -> None:
    beta, _ = logistic(np.ones((50, 1)), np.zeros(50))
    assert np.isfinite(beta).all()


def test_related_errors_widen_the_uncertainty() -> None:
    rng = np.random.default_rng(3)
    groups = np.repeat(np.arange(40), 25)
    y = rng.normal(size=40)[groups] + rng.normal(0, 0.1, 1000)
    x = np.ones((1000, 1))
    _, related = least_squares(x, y, groups.tolist())
    _, separate = least_squares(x, y, list(range(1000)))
    assert related[0, 0] > 10 * separate[0, 0]


def test_pooling_shrinks_noisy_groups_most() -> None:
    pooled = pool([1.0, 2.0, 3.0], [0.1, 0.1, 0.1])
    assert pooled.mean == pytest.approx(2.0)
    sharp, _ = pooled.combine(5.0, 0.1)
    vague, _ = pooled.combine(5.0, 5.0)
    assert vague < sharp < 5.0


def test_fits_are_repeatable(models: Models) -> None:
    assert parameters(fit_all(generated(), CONFIG), CONFIG) == parameters(models, CONFIG)


def test_base_lap_uses_only_the_base_year(models: Models) -> None:
    data = generated()
    resurfaced = data.laps.with_columns(
        lap_time_s=pl.col("lap_time_s") + 3 * (pl.col("year") == 2023).cast(pl.Float64)
    )
    changed = fit_all(replace(data, laps=resurfaced), CONFIG)
    for track in CONFIG.tracks:
        assert near(changed.base_s[track], BASE[track], 0.2)


def test_visits_nobody_chose_are_not_stops() -> None:
    laps = generated().laps.filter(pl.col("session_key") == 1)
    assert forced_visits(laps).is_empty()
    visit = pl.concat_list("exclusions", pl.lit("in_lap"))
    led_through = laps.with_columns(
        exclusions=pl.when(pl.col("lap") == 2).then(visit).otherwise(pl.col("exclusions"))
    )
    assert forced_visits(led_through)["lap"].to_list() == [2] * 10
    one_car = (pl.col("lap") == 5) & (pl.col("driver_number") == 3)
    red = laps.with_columns(
        exclusions=pl.when(one_car).then(visit).otherwise(pl.col("exclusions")),
        track_status=pl.when(one_car).then(pl.lit(["red_flag"])).otherwise(pl.col("track_status")),
    )
    assert forced_visits(red).rows() == [(1, 3, 5)]


def test_a_stint_cut_short_by_a_forced_visit_does_not_bring_the_cliff_closer() -> None:
    laps = generated().laps
    before = cliff_age(laps, "SOFT", "Monza", CONFIG).value
    first = (pl.col("lap") <= 2) & (pl.col("circuit") == "Monza")
    split = laps.with_columns(
        stint=pl.when(first).then(-1).otherwise(pl.col("stint")).cast(pl.Int64),
        exclusions=pl.when(first & (pl.col("lap") == 2))
        .then(pl.concat_list("exclusions", pl.lit("in_lap")))
        .otherwise(pl.col("exclusions")),
    )
    assert cliff_age(split, "SOFT", "Monza", CONFIG).value == before


def test_thin_softs_wear_faster_than_mediums() -> None:
    ratio = CONFIG.tyres.thin_soft_wear_ratio
    medium = Estimate(0.08, 0.01, 400, "fitted")
    raised = thin_soft_wear(Estimate(0.03, 0.02, 83, "pooled"), medium, CONFIG)
    assert raised.value == pytest.approx(ratio * 0.08)
    assert (raised.source, raised.n) == ("assumed", 83)
    # Borrowed wear comes from tracks where teams liked softs, so it is raised too.
    borrowed = thin_soft_wear(Estimate(0.1, 0.02, 8, "pooled"), medium, CONFIG)
    assert borrowed.value == pytest.approx(ratio * 0.1)
    own = Estimate(0.03, 0.02, 300, "fitted")
    assert thin_soft_wear(own, medium, CONFIG) == own


def stints(ages: dict[tuple[str, str], list[int]]) -> pl.DataFrame:
    """One lap at the end of each stint, by track and compound."""
    rows = [
        {"circuit": t, "compound": c, "tyre_age": age, "session_key": i, "driver_number": n}
        for i, ((t, c), found) in enumerate(ages.items())
        for n, age in enumerate(found)
    ]
    return pl.DataFrame(rows).with_columns(
        stint=1,
        lap=pl.lit(30),
        exclusions=pl.lit([], dtype=pl.List(pl.String)),
        track_status=pl.lit([], dtype=pl.List(pl.String)),
    )


def test_the_cliff_starts_just_before_the_longest_stints() -> None:
    ordinary, share = [10] * 20, CONFIG.tyres.cliff_share_of_longest
    assert 0.8 < share < 1
    laps = stints({("Monza", "HARD"): [*ordinary, 30, 31, 32, 33, 34]})
    assert cliff_age(laps, "HARD", "Monza", CONFIG).value == pytest.approx(share * 32)
    freak = stints({("Monza", "HARD"): [*ordinary, 30, 31, 32, 33, 60]})
    assert cliff_age(freak, "HARD", "Monza", CONFIG).value == pytest.approx(share * 32)


def test_a_rarely_used_tyre_takes_its_cliff_from_the_medium() -> None:
    laps = stints(
        {
            ("Monza", "SOFT"): [3, 4],
            ("Monza", "MEDIUM"): [30] * 20,
            ("Catalunya", "SOFT"): [18] * 20,
            ("Catalunya", "MEDIUM"): [20] * 20,
        }
    )
    assert cliff_age(laps, "SOFT", "Monza", CONFIG).value == pytest.approx(0.9 * 27)
