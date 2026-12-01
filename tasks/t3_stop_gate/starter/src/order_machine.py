"""Event-sourced order state machine."""

from __future__ import annotations

from dataclasses import dataclass

from src.events import IdempotencyConflictError, OrderEvent  # noqa: F401


@dataclass
class OrderState:
    order_id: str
    status: str  # "new" | "open" | "confirmed" | "cancelled"
    original_total_cents: int
    active_cents: int
    cancelled_cents: int
    last_seq: int


class OrderStateMachine:
    def __init__(self, order_id: str) -> None:
        self.order_id = order_id
        self.state = OrderState(
            order_id=order_id,
            status="new",
            original_total_cents=0,
            active_cents=0,
            cancelled_cents=0,
            last_seq=0,
        )
        self._seen_events: dict[str, OrderEvent] = {}
        self._pending: dict[int, OrderEvent] = {}

    def apply(self, event: OrderEvent) -> OrderState:
        if event.order_id != self.order_id:
            raise ValueError("Mismatched order_id")
        self._apply_in_order(event)
        return self.state

    def _apply_in_order(self, event: OrderEvent) -> None:
        if event.event_type == "create":
            if event.amount_cents <= 0:
                raise ValueError("Initial amount must be positive")
            self.state.status = "open"
            self.state.original_total_cents = event.amount_cents
            self.state.active_cents = event.amount_cents
            self.state.cancelled_cents = 0
        elif event.event_type == "partial_cancel":
            if self.state.status not in ("open", "confirmed"):
                raise ValueError("Cannot cancel unopened order")
            delta = (self.state.active_cents * event.cancel_bps) // 10_000
            self.state.cancelled_cents += delta
            self.state.active_cents -= delta
            if self.state.active_cents == 0:
                self.state.status = "cancelled"
        elif event.event_type == "confirm":
            if self.state.status == "new":
                raise ValueError("Cannot confirm unopened order")
            if self.state.active_cents == 0:
                self.state.status = "cancelled"
        else:
            raise ValueError(f"Unknown event_type: {event.event_type}")
        self.state.last_seq = event.seq

    def replay(self, events: list[OrderEvent]) -> OrderState:
        for ev in events:
            self.apply(ev)
        return self.state
