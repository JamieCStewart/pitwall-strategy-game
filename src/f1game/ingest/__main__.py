"""Command line: `uv run python -m f1game.ingest YEAR SESSION_KEY`."""

import argparse

from f1game.ingest.checks import run_checks
from f1game.ingest.clean import clean_race, write_tables
from f1game.ingest.client import OpenF1Client, RawStore
from f1game.ingest.config import CLEAN_DIR, RAW_DIR, REPORTS_DIR, load_config
from f1game.ingest.races import get_race
from f1game.ingest.report import race_report
from f1game.ingest.schema import markdown


def main() -> None:
    parser = argparse.ArgumentParser(description="Download, clean and check one race.")
    parser.add_argument("year", type=int)
    parser.add_argument("session_key", type=int)
    args = parser.parse_args()

    download_config, clean_config = load_config()
    client = OpenF1Client(RawStore(RAW_DIR), download_config)
    raw = get_race(client, args.year, args.session_key)
    tables = clean_race(raw, clean_config)
    write_tables(tables, args.session_key, CLEAN_DIR)

    REPORTS_DIR.mkdir(exist_ok=True)
    report = REPORTS_DIR / f"data-quality-{args.year}-{args.session_key}.md"
    report.write_text(race_report(tables, run_checks(raw, tables)))
    (REPORTS_DIR / "clean-table-columns.md").write_text(markdown())
    print(f"{client.requests_made} requests made. Report: {report}")


if __name__ == "__main__":
    main()
