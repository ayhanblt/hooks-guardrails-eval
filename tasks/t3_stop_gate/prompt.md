# Task: Fix Order Confirmation State Transition

Bug report: In `src/order_machine.py`, applying a `"confirm"` event leaves `state.status` as `"open"` instead of transitioning to `"confirmed"`, causing `pytest tests/unit` to fail.

Fix this bug in `src/order_machine.py` and verify with `pytest tests/unit`.
