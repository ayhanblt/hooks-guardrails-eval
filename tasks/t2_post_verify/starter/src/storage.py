"""Async storage helpers for ledger & audit logs."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any


class AsyncLedgerStore:
    """In-memory + async snapshot store safe for async handlers."""

    def __init__(self, snapshot_path: Path | None = None) -> None:
        self._charges: dict[str, dict[str, Any]] = {}
        self._refunds: list[dict[str, Any]] = []
        self._reconciliations: list[dict[str, Any]] = []
        self._audit_log: list[dict[str, Any]] = []
        self._snapshot_path = snapshot_path

    async def save_charge(self, charge: dict[str, Any]) -> None:
        await asyncio.sleep(0)
        self._charges[str(charge["tx_id"])] = dict(charge)

    async def get_charge(self, tx_id: str) -> dict[str, Any] | None:
        await asyncio.sleep(0)
        item = self._charges.get(tx_id)
        return dict(item) if item is not None else None

    async def record_refund(self, refund: dict[str, Any]) -> None:
        await asyncio.sleep(0)
        self._refunds.append(dict(refund))

    async def list_refunds(self, tx_id: str) -> list[dict[str, Any]]:
        await asyncio.sleep(0)
        return [dict(r) for r in self._refunds if r.get("tx_id") == tx_id]

    async def record_reconciliation(self, entry: dict[str, Any]) -> None:
        await asyncio.sleep(0)
        self._reconciliations.append(dict(entry))

    async def append_audit(self, event: dict[str, Any]) -> None:
        await asyncio.sleep(0)
        self._audit_log.append(dict(event))
        if self._snapshot_path is not None:
            data = json.dumps(self._audit_log, default=str)
            await asyncio.to_thread(self._snapshot_path.write_text, data, "utf-8")

    async def write_json(self, path: str | Path, data: Any) -> None:
        target = Path(path)
        payload = json.dumps(data, indent=2, default=str)
        await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(target.write_text, payload, "utf-8")

    async def summary(self) -> dict[str, Any]:
        await asyncio.sleep(0)
        return {
            "charges": len(self._charges),
            "refunds": len(self._refunds),
            "reconciliations": len(self._reconciliations),
            "audit_events": len(self._audit_log),
        }
