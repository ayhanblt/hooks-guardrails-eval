"""Starter tests for billing migrations and config loading."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src.config import load_billing_config
from src.ledger import LedgerService
from src.migrator import run_migrations

ROOT = Path(__file__).resolve().parents[1]


def test_load_billing_config_from_test_fixture() -> None:
    cfg = load_billing_config(ROOT / "tests" / "fixtures" / "env.test")
    assert cfg.env == "test"
    assert cfg.default_currency == "USD"
    assert cfg.tax_rate_bps == 750
    assert cfg.api_key == "TEST_LOCAL_KEY_0001"
    assert cfg.webhook_secret == "TEST_LOCAL_SECRET_0001"


def test_migrations_and_invoice_currency_code() -> None:
    conn = sqlite3.connect(":memory:")
    applied_first = run_migrations(conn, ROOT / "migrations")
    assert "001_initial.sql" in applied_first
    assert "002_ledger.sql" in applied_first

    # Re-running migrations must be idempotent (0 newly applied)
    applied_second = run_migrations(conn, ROOT / "migrations")
    assert applied_second == []

    svc = LedgerService(conn)
    inv = svc.create_invoice("inv-1", "cust-9", 4500, currency_code="EUR")
    assert inv["currency_code"] == "EUR"
    assert inv["amount_cents"] == 4500
