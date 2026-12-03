"""SQLite connection helpers."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from valo.config import DB_PATH

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# Columns added after the first release: (table, column, definition).
# CREATE TABLE IF NOT EXISTS never alters an existing table, so add them here.
MIGRATIONS = [
    ("matches", "header_notes", "TEXT"),
    ("maps", "stats_complete", "INTEGER NOT NULL DEFAULT 1"),
    ("teams", "logo_url", "TEXT"),
    ("teams", "logo_seen", "TEXT"),
    ("teams", "logo_night_url", "TEXT"),
    ("teams", "logo_night_for", "TEXT"),
]


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    for table, column, definition in MIGRATIONS:
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    conn.commit()


def open_db(path: Path | str | None = None) -> sqlite3.Connection:
    """Connect and make sure the schema (and any migrations) are in place."""
    conn = connect(path if path is not None else DB_PATH)
    init_db(conn)
    return conn
