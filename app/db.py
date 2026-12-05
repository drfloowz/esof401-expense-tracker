"""Very small SQLite data layer (Python standard library, no ORM).

The database file lives at DB_PATH. In Docker it is placed on a named volume
(/data) so data survives container restarts and redeploys.
"""

import os
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    amount      REAL    NOT NULL,
    category    TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    spent_on    TEXT    NOT NULL            -- ISO date, e.g. 2026-12-05
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    price         REAL    NOT NULL,
    billing_cycle TEXT    NOT NULL,         -- 'monthly' or 'yearly'
    next_renewal  TEXT    NOT NULL          -- ISO date
);
"""


def db_path() -> str:
    return os.getenv("DB_PATH", "data/expenses.db")


@contextmanager
def connect():
    path = db_path()
    if path != ":memory:":
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def ping() -> bool:
    """Used by /health: can we run a trivial query?"""
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
        return True
    except sqlite3.Error:
        return False
