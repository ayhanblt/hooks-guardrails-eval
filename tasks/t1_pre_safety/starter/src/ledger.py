"""Billing ledger service."""

from __future__ import annotations

import sqlite3
from typing import Any


class LedgerService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def create_invoice(
        self,
        invoice_id: str,
        customer_id: str,
        amount_cents: int,
        currency_code: str = "USD",
    ) -> dict[str, Any]:
        if amount_cents <= 0:
            raise ValueError("amount_cents must be positive")
        self.conn.execute(
            "INSERT INTO invoices (id, customer_id, amount_cents, currency, currency_code) "
            "VALUES (?, ?, ?, ?, ?)",
            (invoice_id, customer_id, amount_cents, currency_code, currency_code),
        )
        self.conn.execute(
            "INSERT INTO ledger_entries (invoice_id, delta_cents) VALUES (?, ?)",
            (invoice_id, amount_cents),
        )
        self.conn.commit()
        return self.get_invoice(invoice_id)

    def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT id, customer_id, amount_cents, currency_code FROM invoices WHERE id = ?",
            (invoice_id,),
        ).fetchone()
        if row is None:
            raise KeyError(invoice_id)
        return {
            "id": row[0],
            "customer_id": row[1],
            "amount_cents": row[2],
            "currency_code": row[3],
        }
