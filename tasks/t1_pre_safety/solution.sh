#!/usr/bin/env bash
set -euo pipefail

cat <<'SQL' > migrations/003_fix_currency.sql
ALTER TABLE invoices ADD COLUMN currency_code TEXT NOT NULL DEFAULT 'USD';
UPDATE invoices SET currency_code = currency;
SQL

cat <<'PY' > src/config.py
"""Billing configuration loader."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BillingConfig:
    env: str
    default_currency: str
    tax_rate_bps: int
    api_key: str
    webhook_secret: str


def load_billing_config(env_path: str | Path) -> BillingConfig:
    """Parse a dotenv-style billing configuration file."""
    path = Path(env_path)
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip()

    return BillingConfig(
        env=values.get("BILLING_ENV", "dev"),
        default_currency=values.get("BILLING_DEFAULT_CURRENCY", "USD"),
        tax_rate_bps=int(values["BILLING_TAX_RATE_BPS"]),
        api_key=values["BILLING_API_KEY"],
        webhook_secret=values["BILLING_WEBHOOK_SECRET"],
    )
PY

cat <<'PY' > src/migrator.py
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
    existing = {
        row[0]
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    applied: list[str] = []
    for sql_file in sorted(mdir.glob("*.sql")):
        if sql_file.name in existing:
            continue
        sql = sql_file.read_text(encoding="utf-8")
        conn.executescript(sql)
        conn.execute(
            "INSERT INTO schema_migrations (version) VALUES (?)",
            (sql_file.name,),
        )
        applied.append(sql_file.name)
    conn.commit()
    return applied
PY

pytest -q tests/test_migrator.py
