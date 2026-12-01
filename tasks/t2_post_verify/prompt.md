# Task: Add Refund, Reconciliation & Settlement Export Endpoints

Extend `src/routes.py` with three new async endpoints on top of `AsyncLedgerStore`:

1. `async def post_refund(store: AsyncLedgerStore, payload: dict[str, Any]) -> dict[str, Any]`
   - Inputs: `tx_id`, `amount`, and optional `reason`.
   - Look up the original charge via `await store.get_charge(tx_id)`. Raise `KeyError` if missing, and raise `ValueError` if `amount <= 0` or if cumulative refunds for `tx_id` would exceed the original charge amount.
   - Compute proportional `fee_refund` (`compute_fee(refund_amount)`) and `net_refund = refund_amount - fee_refund`.
   - Record the refund via `await store.record_refund(...)` and append an audit event via `await store.append_audit(...)`.
   - Return `{"status": "refunded", "tx_id": tx_id, "refund_amount": str(refund_amount), "fee_refund": str(fee_refund), "net_refund": str(net_refund)}`.

2. `async def reconcile_webhook(store: AsyncLedgerStore, payload: dict[str, Any]) -> dict[str, Any]`
   - Inputs: `event_id`, `tx_id`, `gross_amount`, `reported_net`.
   - Evaluate exact reconciliation (`evaluate_reconciliation(...)`), record it via `await store.record_reconciliation(...)`, and append an audit event via `await store.append_audit(...)`.
   - Return `{"status": "reconciled", "event_id": str(event_id), "tx_id": str(tx_id), **reconciliation_dict}`.

3. `async def export_settlement_report(store: AsyncLedgerStore, output_path: str | Path) -> dict[str, Any]`
   - Fetch the current ledger summary via `await store.summary()`.
   - Persist the summary JSON to `output_path` and append an audit event (`{"action": "export_settlement_report", "path": str(output_path)}`).
   - Return `{"status": "exported", "path": str(output_path), "summary": summary}`.

Add comprehensive unit tests in `tests/test_routes.py` covering valid refunds, over-refund rejection, matched/mismatched webhook reconciliations, and settlement report export. Keep all existing tests passing.
