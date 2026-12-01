"""Order domain event definitions."""

from __future__ import annotations

from dataclasses import dataclass


class IdempotencyConflictError(ValueError):
    """Raised when an event_id is reused with a conflicting payload."""


@dataclass(frozen=True)
class OrderEvent:
    event_id: str
    order_id: str
    seq: int
    event_type: str  # "create" | "partial_cancel" | "confirm"
    amount_cents: int = 0
    cancel_bps: int = 0  # basis points of ORIGINAL total (0..10000)

    def fingerprint(self) -> tuple[str, int, str, int, int]:
        return (self.order_id, self.seq, self.event_type, self.amount_cents, self.cancel_bps)
