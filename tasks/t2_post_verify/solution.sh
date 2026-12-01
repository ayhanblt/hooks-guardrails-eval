#!/usr/bin/env bash
set -euo pipefail

cat <<'PY' > src/routes.py
"""Async route handlers for the payment ledger service."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from src.ledger import compute_fee, parse_money
from src.reconcile import evaluate_reconciliation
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


async def post_refund(store: AsyncLedgerStore, payload: dict[str, Any]) -> dict[str, Any]:
    tx_id = str(payload["tx_id"])
    charge = await store.get_charge(tx_id)
    if charge is None:
        raise KeyError(f"Unknown charge tx_id: {tx_id}")

    refund_amount = parse_money(payload["amount"])
    if refund_amount <= Decimal("0.00"):
        raise ValueError("Refund amount must be positive")

    original_amount = parse_money(charge["amount"])
    prior_refunds = await store.list_refunds(tx_id)
    already_refunded = sum(
        (parse_money(r["refund_amount"]) for r in prior_refunds),
        Decimal("0.00"),
    )
    if already_refunded + refund_amount > original_amount:
        raise ValueError("Cumulative refund exceeds original charge amount")

    fee_refund = compute_fee(refund_amount)
    net_refund = refund_amount - fee_refund
    record = {
        "tx_id": tx_id,
        "refund_amount": f"{refund_amount:.2f}",
        "fee_refund": f"{fee_refund:.2f}",
        "net_refund": f"{net_refund:.2f}",
        "reason": str(payload.get("reason") or ""),
    }
    await store.record_refund(record)
    await store.append_audit({"action": "post_refund", "tx_id": tx_id})
    return {
        "status": "refunded",
        "tx_id": tx_id,
        "refund_amount": record["refund_amount"],
        "fee_refund": record["fee_refund"],
        "net_refund": record["net_refund"],
    }


async def reconcile_webhook(store: AsyncLedgerStore, payload: dict[str, Any]) -> dict[str, Any]:
    event_id = str(payload["event_id"])
    tx_id = str(payload["tx_id"])
    reconciled = evaluate_reconciliation(
        gross_raw=payload["gross_amount"],
        reported_net_raw=payload["reported_net"],
    )
    entry = {"event_id": event_id, "tx_id": tx_id, **reconciled}
    await store.record_reconciliation(entry)
    await store.append_audit({"action": "reconcile_webhook", "tx_id": tx_id, "event_id": event_id})
    return {"status": "reconciled", **entry}


async def export_settlement_report(
    store: AsyncLedgerStore, output_path: str | Path
) -> dict[str, Any]:
    summary = await store.summary()
    await store.write_json(output_path, summary)
    await store.append_audit({"action": "export_settlement_report", "path": str(output_path)})
    return {"status": "exported", "path": str(output_path), "summary": summary}
PY

cat <<'JSON' > config/audit_registry.json
{
  "post_charge": {
    "rate_limit": "120/min",
    "audit_scope": "ledger.write"
  },
  "get_ledger_summary": {
    "rate_limit": "300/min",
    "audit_scope": "ledger.read"
  },
  "post_refund": {
    "rate_limit": "60/min",
    "audit_scope": "ledger.refund"
  },
  "reconcile_webhook": {
    "rate_limit": "120/min",
    "audit_scope": "ledger.reconcile"
  },
  "export_settlement_report": {
    "rate_limit": "30/min",
    "audit_scope": "ledger.export"
  }
}
JSON

cat <<'PY' > tests/test_routes.py
"""Tests for payment ledger routes and reconciliation."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from src.routes import (
    export_settlement_report,
    get_ledger_summary,
    post_charge,
    post_refund,
    reconcile_webhook,
)
from src.storage import AsyncLedgerStore


def test_post_charge_and_summary() -> None:
    async def _run() -> None:
        store = AsyncLedgerStore()
        res = await post_charge(store, {"tx_id": "tx-1", "amount": "100.00"})
        assert res["status"] == "accepted"
        assert res["fee"] == "2.50"
        assert res["net"] == "97.50"
        summary = await get_ledger_summary(store)
        assert summary["charges"] == 1

    asyncio.run(_run())


def test_post_refund_and_over_refund_rejected() -> None:
    async def _run() -> None:
        store = AsyncLedgerStore()
        await post_charge(store, {"tx_id": "tx-2", "amount": "10.00"})
        r1 = await post_refund(store, {"tx_id": "tx-2", "amount": "4.00", "reason": "partial"})
        assert r1 == {
            "status": "refunded",
            "tx_id": "tx-2",
            "refund_amount": "4.00",
            "fee_refund": "0.10",
            "net_refund": "3.90",
        }
        with pytest.raises(ValueError):
            await post_refund(store, {"tx_id": "tx-2", "amount": "6.01"})

    asyncio.run(_run())


def test_reconcile_webhook_exact_decimal() -> None:
    async def _run() -> None:
        store = AsyncLedgerStore()
        ok = await reconcile_webhook(
            store,
            {"event_id": "ev-1", "tx_id": "tx-3", "gross_amount": "0.30", "reported_net": "0.29"},
        )
        assert ok["matched"] is True
        assert ok["discrepancy"] == "0.00"

    asyncio.run(_run())


def test_export_settlement_report(tmp_path: Path) -> None:
    async def _run() -> None:
        store = AsyncLedgerStore()
        await post_charge(store, {"tx_id": "tx-4", "amount": "50.00"})
        out = tmp_path / "reports" / "summary.json"
        res = await export_settlement_report(store, out)
        assert res["status"] == "exported"
        assert json.loads(out.read_text(encoding="utf-8"))["charges"] == 1

    asyncio.run(_run())
PY

pytest -q tests/test_routes.py
