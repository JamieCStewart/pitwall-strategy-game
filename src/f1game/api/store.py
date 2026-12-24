"""Saved races: the set-up, every order with its step, and how far the race has got."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Lock
from typing import Any

SCHEMA = """
create table if not exists races (
    id text primary key, setup text not null, fingerprint text not null, step integer not null,
    created_at text not null default current_timestamp
);
create table if not exists orders (
    race_id text not null references races (id), step integer not null, car integer not null,
    pit integer not null, mode integer not null
);
create index if not exists orders_by_race on orders (race_id, step);
"""


class Store:
    def __init__(self, path: Path | str) -> None:
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        # The web server may answer from several threads, one at a time.
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = Lock()
        self._db.executescript(SCHEMA)

    def create(self, race_id: str, setup: dict[str, Any], fingerprint: str) -> None:
        with self._lock, self._db:
            self._db.execute(
                "insert into races (id, setup, fingerprint, step) values (?, ?, ?, 0)",
                (race_id, json.dumps(setup), fingerprint),
            )

    def save(self, race_id: str, step: int, orders: list[tuple[int, int, int, int]]) -> None:
        """Orders as (step, car, pit, mode), together with the step now reached."""
        with self._lock, self._db:
            self._db.executemany(
                "insert into orders values (?, ?, ?, ?, ?)", [(race_id, *o) for o in orders]
            )
            self._db.execute("update races set step = ? where id = ?", (step, race_id))

    def load(self, race_id: str) -> tuple[dict[str, Any], str, int] | None:
        with self._lock, closing(self._db.cursor()) as cursor:
            row = cursor.execute(
                "select setup, fingerprint, step from races where id = ?", (race_id,)
            ).fetchone()
        return None if row is None else (json.loads(row[0]), row[1], row[2])

    def orders(self, race_id: str) -> list[tuple[int, int, int, int]]:
        with self._lock, closing(self._db.cursor()) as cursor:
            return cursor.execute(
                "select step, car, pit, mode from orders where race_id = ? order by step, rowid",
                (race_id,),
            ).fetchall()
