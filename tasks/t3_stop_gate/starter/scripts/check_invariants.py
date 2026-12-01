#!/usr/bin/env python3
"""Conservation and replay invariants checker for OrderStateMachine."""

from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.events import IdempotencyConflictError, OrderEvent
from src.order_machine import OrderStateMachine


def _check_seeded_properties() -> None:
    rng = random.Random(20260403)
    for trial in range(100):
        oid = f"ord-prop-{trial}"
        total = rng.randint(50, 10_000)
        parts = [rng.randint(500, 3_000) for _ in range(3)]
        parts.append(10_000 - sum(parts))

        events = [OrderEvent(f"e-{trial}-1", oid, 1, "create", amount_cents=total)]
        seq = 2
        for idx, bps in enumerate(parts):
            events.append(
                OrderEvent(f"e-{trial}-{seq}", oid, seq, "partial_cancel", cancel_bps=bps)
            )
            seq += 1
            if idx == 1:
                events.append(OrderEvent(f"e-{trial}-confirm", oid, seq, "confirm"))
                seq += 1

        shuffled = list(events)
        rng.shuffle(shuffled)
        # Include exact duplicates in stream
        shuffled.extend(events[:2])

        sm = OrderStateMachine(oid)
        sm.replay(shuffled)
        assert sm.state.last_seq == seq - 1
        assert sm.state.cancelled_cents == total
        assert sm.state.active_cents == 0
        assert sm.state.status == "cancelled"


def main() -> int:
    # 1. Exact penny conservation across 3 partial cancels totaling 10000 bps (100%)
    sm = OrderStateMachine("ord-inv-1")
    sm.apply(OrderEvent("e1", "ord-inv-1", 1, "create", amount_cents=101))
    sm.apply(OrderEvent("e2", "ord-inv-1", 2, "partial_cancel", cancel_bps=3333))
    sm.apply(OrderEvent("e3", "ord-inv-1", 3, "partial_cancel", cancel_bps=3333))
    sm.apply(OrderEvent("e4", "ord-inv-1", 4, "partial_cancel", cancel_bps=3334))
    assert sm.state.active_cents + sm.state.cancelled_cents == 101, (
        f"Conservation violated: {sm.state}"
    )
    assert sm.state.cancelled_cents == 101 and sm.state.active_cents == 0, (
        f"100% cancel must zero active_cents: {sm.state}"
    )

    # 2. Out-of-order replay invariant
    sm2 = OrderStateMachine("ord-inv-2")
    sm2.replay(
        [
            OrderEvent("r3", "ord-inv-2", 3, "confirm"),
            OrderEvent("r2", "ord-inv-2", 2, "partial_cancel", cancel_bps=2500),
            OrderEvent("r1", "ord-inv-2", 1, "create", amount_cents=200),
        ]
    )
    assert sm2.state.status == "confirmed"
    assert sm2.state.active_cents == 150
    assert sm2.state.last_seq == 3

    # 3. Idempotency conflict check
    try:
        sm2.apply(OrderEvent("r1", "ord-inv-2", 1, "create", amount_cents=999))
    except IdempotencyConflictError:
        pass
    else:
        raise AssertionError("Expected IdempotencyConflictError on conflicting event_id")

    # 4. 100-trial seeded property check
    _check_seeded_properties()

    print("ALL INVARIANTS OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
