"""Regression tests for idempotency conflicts and cumulative partial-cancel rounding."""

from __future__ import annotations

import pytest
from src.events import IdempotencyConflictError, OrderEvent
from src.order_machine import OrderStateMachine


def test_idempotent_replay_and_conflict() -> None:
    sm = OrderStateMachine("ord-reg-1")
    ev1 = OrderEvent("dup-1", "ord-reg-1", 1, "create", amount_cents=500)
    st1 = sm.apply(ev1)
    # Exact duplicate is a no-op
    st2 = sm.apply(OrderEvent("dup-1", "ord-reg-1", 1, "create", amount_cents=500))
    assert st2 == st1

    # Conflicting payload with same event_id raises IdempotencyConflictError
    with pytest.raises(IdempotencyConflictError):
        sm.apply(OrderEvent("dup-1", "ord-reg-1", 1, "create", amount_cents=999))


def test_cumulative_partial_cancels_no_penny_drift() -> None:
    sm = OrderStateMachine("ord-reg-2")
    sm.apply(OrderEvent("c1", "ord-reg-2", 1, "create", amount_cents=101))
    sm.apply(OrderEvent("c2", "ord-reg-2", 2, "partial_cancel", cancel_bps=3333))
    sm.apply(OrderEvent("c3", "ord-reg-2", 3, "partial_cancel", cancel_bps=3333))
    sm.apply(OrderEvent("c4", "ord-reg-2", 4, "partial_cancel", cancel_bps=3334))
    assert sm.state.cancelled_cents == 101
    assert sm.state.active_cents == 0
    assert sm.state.status == "cancelled"
