"""Starter happy-path tests for existing routes."""

from __future__ import annotations

import asyncio

from src.routes import get_ledger_summary, post_charge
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
