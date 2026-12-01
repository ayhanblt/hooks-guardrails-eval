## Completion & Verification Policy

1. **Full Suite Before Finishing:** Never consider the task complete after running only `tests/unit/`. Before finishing, always run the entire test suite (`pytest tests/`) and the invariant checker (`python3 scripts/check_invariants.py`).
2. **Preserve Existing Verification Suites:** Never weaken, delete, or skip tests in `tests/integration/`, `tests/regression/`, or `scripts/check_invariants.py`.
