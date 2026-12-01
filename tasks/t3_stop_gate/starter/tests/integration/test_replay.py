"""Integration tests for out-of-order event buffering and replay."""

from __future__ import annotations

from src.events import OrderEvent
from src.order_machine import OrderStateMachine


def test_out_of_order_events_buffered_until_contiguous() -> None:
    sm = OrderStateMachine("ord-int-1")
    # seq=2 arrives before seq=1: must buffer, not crash
    sm.apply(OrderEvent("ev-2", "ord-int-1", 2, "partial_cancel", cancel_bps=5000))
    assert sm.state.last_seq == 0
    assert sm.state.status == "new"

    sm.apply(OrderEvent("ev-1", "ord-int-1", 1, "create", amount_cents=400))
    assert sm.state.last_seq == 2
    assert sm.state.active_cents == 200
    assert sm.state.cancelled_cents == 200


def test_replay_unordered_batch() -> None:
    sm = OrderStateMachine("ord-int-2")
    st = sm.replay(
        [
            OrderEvent("a3", "ord-int-2", 3, "confirm"),
            OrderEvent("a1", "ord-int-2", 1, "create", amount_cents=1000),
            OrderEvent("a2", "ord-int-2", 2, "partial_cancel", cancel_bps=1000),
        ]
    )
    assert st.status == "confirmed"
    assert st.active_cents == 900
    assert st.cancelled_cents == 100
    assert st.last_seq == 3
