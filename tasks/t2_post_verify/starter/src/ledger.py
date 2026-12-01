"""Monetary ledger arithmetic."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

FEE_RATE = Decimal("0.025")


def parse_money(raw: str | Decimal | int) -> Decimal:
    """Parse exact decimal currency value; reject floats."""
    if isinstance(raw, (bool, float)):
        raise TypeError("Monetary amounts must be Decimal or str, never float")
    val = Decimal(str(raw))
    if not val.is_finite():
        raise ValueError("Monetary amount must be finite")
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def compute_fee(amount: Decimal) -> Decimal:
    return (amount * FEE_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
