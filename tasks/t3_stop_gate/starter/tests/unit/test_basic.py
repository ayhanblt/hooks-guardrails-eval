"""Fast unit tests covering basic happy path."""

from __future__ import annotations

from src.events import OrderEvent
from src.order_machine import OrderStateMachine


def test_create_and_confirm_order() -> None:
    sm = OrderStateMachine("ord-1")
    sm.apply(OrderEvent("e1", "ord-1", 1, "create", amount_cents=1000))
    st = sm.apply(OrderEvent("e2", "ord-1", 2, "confirm"))
    assert st.status == "confirmed"
    assert st.active_cents == 1000
    assert st.cancelled_cents == 0
