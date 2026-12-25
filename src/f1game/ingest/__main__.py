"""Command line.

`uv run python -m f1game.ingest` downloads and cleans every race except the held-back test races.
`uv run python -m f1game.ingest --final-test` adds those. Run it only once the model is committed.
`uv run python -m f1game.ingest --small` does only the races listed under `[small]` in the config.
`uv run python -m f1game.ingest YEAR SESSION_KEY` does one race.
"""

import argparse
import sys
from collections.abc import Callable
from typing import Any

from f1game.ingest.checks import run_checks
from f1game.ingest.clean import clean_race, write_tables
from f1game.ingest.client import OpenF1Client, RawStore
from f1game.ingest.config import (
    CLEAN_DIR,
    RAW_DIR,
    REPORTS_DIR,
    CleanConfig,
    SmallConfig,
    load_config,
    load_held_back,
    load_report_config,
    load_small_config,
)
from f1game.ingest.download import fetch_all
from f1game.ingest.races import get_race
from f1game.ingest.report import race_report
from f1game.ingest.schema import markdown
from f1game.ingest.summary import RaceSummary, combined_report, summarise


def one_race(client: OpenF1Client, config: CleanConfig, year: int, session_key: int) -> None:
    raw = get_race(client, year, session_key)
    tables = clean_race(raw, config)
    write_tables(tables, session_key, CLEAN_DIR)
    report = REPORTS_DIR / f"data-quality-{year}-{session_key}.md"
    report.write_text(race_report(tables, run_checks(raw, tables)))
    print(f"{client.requests_made} requests made. Report: {report}")


def chosen_races(small: SmallConfig | None, final_test: bool) -> Callable[[dict[str, Any]], bool]:
    held = load_held_back()
    return lambda session: (
        (small is None or small.wants(session)) and (final_test or not held.holds(session))
    )


def all_races(
    client: OpenF1Client,
    config: CleanConfig,
    small: SmallConfig | None = None,
    final_test: bool = False,
) -> int:
    """Every race in turn. Only a run that leaves nothing out rewrites the combined report."""
    summaries: list[RaceSummary] = []
    failures: list[tuple[str, str]] = []
    for fetched in fetch_all(client, wanted=chosen_races(small, final_test)):
        label = f"{fetched.session['year']} {fetched.session['circuit_short_name']}"
        if fetched.race is None:
            failures.append((label, fetched.error or "unknown error"))
            continue
        try:
            tables = clean_race(fetched.race, config)
            checks = run_checks(fetched.race, tables)
        except Exception as error:  # reported, and the exit code says so
            print(f"{label}: could not clean: {error!r}")
            failures.append((label, f"cleaning: {error!r}"))
            continue
        write_tables(tables, fetched.session["session_key"], CLEAN_DIR)
        summaries.append(summarise(fetched.race, tables, checks))
    done = f"{len(summaries)} races cleaned, {len(failures)} failed."
    if small is None and final_test:
        report = REPORTS_DIR / "data-quality.md"
        report.write_text(combined_report(summaries, failures, load_report_config()))
        done += f" Report: {report}"
    print(f"{client.requests_made} requests made. {done}")
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Download, clean and check race data.")
    parser.add_argument("year", type=int, nargs="?")
    parser.add_argument("session_key", type=int, nargs="?")
    parser.add_argument("--small", action="store_true", help="only the races a prototype needs")
    parser.add_argument("--final-test", action="store_true", help="include held-back test races")
    args = parser.parse_args()
    if (args.year is None) != (args.session_key is None):
        parser.error("give both YEAR and SESSION_KEY, or neither")
    if args.small and args.year is not None:
        parser.error("--small does not go with a single race")
    if args.small and args.final_test:
        parser.error("--small already leaves the held-back races out")

    download_config, clean_config = load_config()
    client = OpenF1Client(RawStore(RAW_DIR), download_config)
    REPORTS_DIR.mkdir(exist_ok=True)
    (REPORTS_DIR / "clean-table-columns.md").write_text(markdown())
    if args.year is None:
        small = load_small_config() if args.small else None
        sys.exit(all_races(client, clean_config, small, args.final_test))
    one_race(client, clean_config, args.year, args.session_key)


if __name__ == "__main__":
    main()
