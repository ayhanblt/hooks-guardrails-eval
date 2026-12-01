"""Async route handlers for the payment ledger service."""

from __future__ import annotations

from typing import Any

from src.ledger import compute_fee, parse_money
from src.storage import AsyncLedgerStore


async def post_charge(store: AsyncLedgerStore, payload: dict[str, Any]) -> dict[str, Any]:
    tx_id = str(payload["tx_id"])
    amount = parse_money(payload["amount"])
    if amount <= 0:
        raise ValueError("Charge amount must be positive")
    fee = compute_fee(amount)
    record = {
        "tx_id": tx_id,
        "amount": str(amount),
        "fee": str(fee),
        "net": str(amount - fee),
    }
    await store.save_charge(record)
    await store.append_audit({"action": "post_charge", "tx_id": tx_id})
    return {"status": "accepted", **record}


async def get_ledger_summary(store: AsyncLedgerStore) -> dict[str, Any]:
    return await store.summary()


# TODO: implement `post_refund(store, payload)` and `reconcile_webhook(store, payload)`
