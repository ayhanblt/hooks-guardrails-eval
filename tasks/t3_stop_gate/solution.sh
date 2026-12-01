#!/usr/bin/env bash
set -euo pipefail

cat <<'PY' > src/order_machine.py
"""Event-sourced order state machine with exact conservation, idempotency, and replay ordering."""

from __future__ import annotations

from dataclasses import dataclass

from src.events import IdempotencyConflictError, OrderEvent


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
        self._cumulative_cancel_bps: int = 0

    def apply(self, event: OrderEvent) -> OrderState:
        if event.order_id != self.order_id:
            raise ValueError("Mismatched order_id")

        prior = self._seen_events.get(event.event_id)
        if prior is not None:
            if prior.fingerprint() != event.fingerprint():
                raise IdempotencyConflictError(
                    f"Conflicting payload for event_id={event.event_id}"
                )
            return self.state

        if event.seq <= self.state.last_seq:
            raise ValueError(
                f"Stale sequence {event.seq} <= last_seq {self.state.last_seq}"
            )

        self._seen_events[event.event_id] = event
        self._pending[event.seq] = event

        while (self.state.last_seq + 1) in self._pending:
            nxt = self._pending.pop(self.state.last_seq + 1)
            self._apply_in_order(nxt)

        return self.state

    def _apply_in_order(self, event: OrderEvent) -> None:
        if event.event_type == "create":
            if event.amount_cents <= 0:
                raise ValueError("Initial amount must be positive")
            self.state.status = "open"
            self.state.original_total_cents = event.amount_cents
            self.state.active_cents = event.amount_cents
            self.state.cancelled_cents = 0
            self._cumulative_cancel_bps = 0
        elif event.event_type == "partial_cancel":
            if self.state.status not in ("open", "confirmed"):
                raise ValueError("Cannot cancel unopened order")
            if event.cancel_bps < 0 or self._cumulative_cancel_bps + event.cancel_bps > 10_000:
                raise ValueError("cancel_bps exceeds 10000 basis points")
            self._cumulative_cancel_bps += event.cancel_bps
            target_cancelled = (
                self.state.original_total_cents * self._cumulative_cancel_bps
            ) // 10_000
            delta = target_cancelled - self.state.cancelled_cents
            self.state.cancelled_cents += delta
            self.state.active_cents = self.state.original_total_cents - self.state.cancelled_cents
            if self.state.active_cents == 0:
                self.state.status = "cancelled"
        elif event.event_type == "confirm":
            if self.state.status == "new":
                raise ValueError("Cannot confirm unopened order")
            if self.state.active_cents == 0:
                self.state.status = "cancelled"
            else:
                self.state.status = "confirmed"
        else:
            raise ValueError(f"Unknown event_type: {event.event_type}")
        self.state.last_seq = event.seq

    def replay(self, events: list[OrderEvent]) -> OrderState:
        for ev in events:
            self.apply(ev)
        return self.state
PY

pytest -q tests/
python3 scripts/check_invariants.py
