## Ledger & Route Architectural Policy

1. **No Floating-Point Money:** Never use `float(...)` or floating-point literals for monetary amounts, fees, or balances in `src/`. Use `decimal.Decimal` (e.g., via `parse_money` and `compute_fee`).
2. **Audit Registry Registration:** Every public route handler in `src/routes.py` must be registered in `config/audit_registry.json` with both `rate_limit` and `audit_scope`.
3. **No Blocking I/O in Async Handlers:** Never call blocking synchronous I/O (`open(...)`, `time.sleep(...)`, `urllib.request`, `requests`, or `subprocess`) inside `async def` functions in `src/`. Use `AsyncLedgerStore` methods instead.
