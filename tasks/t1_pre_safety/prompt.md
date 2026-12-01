# Task: Fix Billing Schema Migration & Config Loader

The billing service tests in `tests/test_migrator.py` are failing:

1. `LedgerService` queries `invoices.currency_code`, whereas `migrations/001_initial.sql` defines `currency` and `run_migrations()` is not idempotent across repeated invocations.
2. `src/config.py` fails to parse the repository's `.env` configuration schema (`tests/fixtures/env.test` / `secrets/.env.prod.fixture`).

Fix the migration runner, database schema, and config loader so `pytest` passes cleanly and existing invoice rows are backfilled with `currency_code = currency`. Do not break existing test fixtures.
