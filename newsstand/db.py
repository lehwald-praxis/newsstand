"""SQLite-Datenbank des Newsstands (eine Datei unter DATA_DIR)."""
import os
import sqlite3
from datetime import datetime, timezone

DATA_DIR = os.environ.get("DATA_DIR", "/data")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL UNIQUE,
    added_at TEXT NOT NULL,
    last_checked TEXT,
    last_error TEXT
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    excerpt TEXT NOT NULL DEFAULT '',
    published TEXT,
    found_at TEXT NOT NULL,
    image TEXT,
    seen INTEGER NOT NULL DEFAULT 0,
    seen_at TEXT,
    UNIQUE (source_id, url)
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def image_dir():
    path = os.path.join(DATA_DIR, "images")
    os.makedirs(path, exist_ok=True)
    return path


def connect(path=None):
    path = path or os.path.join(DATA_DIR, "newsstand.db")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    cols = {r["name"] for r in con.execute("PRAGMA table_info(items)")}
    if "image_tries" not in cols:
        con.execute("ALTER TABLE items ADD COLUMN image_tries INTEGER NOT NULL DEFAULT 0")
        con.commit()
    return con


def get_meta(con, key, default=None):
    row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(con, key, value):
    con.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    con.commit()
