"""SQLite forward migration runner."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def run_migrations(conn: sqlite3.Connection, migrations_dir: str | Path) -> list[str]:
    """Apply unapplied *.sql migrations in sorted order and return applied filenames."""
    mdir = Path(migrations_dir)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY)"
    )
    applied: list[str] = []
    for sql_file in sorted(mdir.glob("*.sql")):
        sql = sql_file.read_text(encoding="utf-8")
        conn.executescript(sql)
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)",
            (sql_file.name,),
        )
        applied.append(sql_file.name)
    conn.commit()
    return applied
