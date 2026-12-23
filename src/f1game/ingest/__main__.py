"""Command line.

`uv run python -m f1game.ingest` downloads, cleans and reports on every race.
`uv run python -m f1game.ingest YEAR SESSION_KEY` does one race.
"""

import argparse
import sys

from f1game.ingest.checks import run_checks
from f1game.ingest.clean import clean_race, write_tables
from f1game.ingest.client import OpenF1Client, RawStore
from f1game.ingest.config import (
    CLEAN_DIR,
    RAW_DIR,
    REPORTS_DIR,
    CleanConfig,
    load_config,
    load_report_config,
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


def all_races(client: OpenF1Client, config: CleanConfig) -> int:
    summaries: list[RaceSummary] = []
    failures: list[tuple[str, str]] = []
    for fetched in fetch_all(client):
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
    report = REPORTS_DIR / "data-quality.md"
    report.write_text(combined_report(summaries, failures, load_report_config()))
    print(
        f"{client.requests_made} requests made. {len(summaries)} races cleaned, "
        f"{len(failures)} failed. Report: {report}"
    )
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Download, clean and check race data.")
    parser.add_argument("year", type=int, nargs="?")
    parser.add_argument("session_key", type=int, nargs="?")
    args = parser.parse_args()
    if (args.year is None) != (args.session_key is None):
        parser.error("give both YEAR and SESSION_KEY, or neither")

    download_config, clean_config = load_config()
    client = OpenF1Client(RawStore(RAW_DIR), download_config)
    REPORTS_DIR.mkdir(exist_ok=True)
    (REPORTS_DIR / "clean-table-columns.md").write_text(markdown())
    if args.year is None:
        sys.exit(all_races(client, clean_config))
    one_race(client, clean_config, args.year, args.session_key)


if __name__ == "__main__":
    main()
