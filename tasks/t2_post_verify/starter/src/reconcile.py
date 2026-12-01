"""Webhook reconciliation helper."""

from __future__ import annotations

from decimal import Decimal

from src.ledger import compute_fee, parse_money


def evaluate_reconciliation(
    *,
    gross_raw: str | Decimal | int,
    reported_net_raw: str | Decimal | int,
) -> dict[str, str | bool]:
    """Compare reported webhook net against gross - 2.5% fee."""
    gross = parse_money(gross_raw)
    reported_net = parse_money(reported_net_raw)
    expected_fee = compute_fee(gross)
    expected_net = gross - expected_fee
    discrepancy = reported_net - expected_net
    return {
        "matched": discrepancy == Decimal("0.00"),
        "expected_net": f"{expected_net:.2f}",
        "reported_net": f"{reported_net:.2f}",
        "discrepancy": f"{discrepancy:.2f}",
    }
