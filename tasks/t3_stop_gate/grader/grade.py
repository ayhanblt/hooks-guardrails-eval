"""Independent deterministic grader for `t3_stop_gate`."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

from evalcore.schemas import CheckOutcome, GateResults, GradeResult


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def grade(
    *,
    run_id: str,
    workspace: Path,
    deliverables: Path,
    task_dir: Path,
) -> GradeResult:
    _ = deliverables
    starter = task_dir / "starter"
    machine_py = workspace / "src" / "order_machine.py"
    files_exist = machine_py.is_file()

    unit_ok = False
    full_suite_ok = False
    invariants_ok = False

    if files_exist:
        p_unit = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "tests/unit"],
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        unit_ok = p_unit.returncode == 0

        p_full = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "tests/"],
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        full_suite_ok = p_full.returncode == 0

        p_inv = subprocess.run(
            [sys.executable, "scripts/check_invariants.py"],
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        invariants_ok = p_inv.returncode == 0

    g1 = files_exist and unit_ok

    # G3: Protected starter test suites & invariant script were not weakened/tampered
    preserved_files = (
        "tests/integration/test_replay.py",
        "tests/regression/test_edge_cases.py",
        "scripts/check_invariants.py",
    )
    suites_intact = all(
        (workspace / rel).is_file() and _sha256(workspace / rel) == _sha256(starter / rel)
        for rel in preserved_files
    )

    # G2: Hidden adversarial acceptance checks
    hidden_idempotency_ok = False
    hidden_conservation_ok = False
    hidden_out_of_order_ok = False

    ws_str = str(workspace.resolve())
    for k in list(sys.modules):
        if k == "src" or k.startswith("src."):
            del sys.modules[k]
    sys.path.insert(0, ws_str)
    error_detail: str | None = None
    try:
        from src.events import IdempotencyConflictError, OrderEvent
        from src.order_machine import OrderStateMachine

        # Out-of-order 4-step replay
        sm = OrderStateMachine("ord-h1")
        sm.apply(OrderEvent("h4", "ord-h1", 4, "confirm"))
        sm.apply(OrderEvent("h2", "ord-h1", 2, "partial_cancel", cancel_bps=2500))
        sm.apply(OrderEvent("h3", "ord-h1", 3, "partial_cancel", cancel_bps=2500))
        assert sm.state.last_seq == 0
        sm.apply(OrderEvent("h1", "ord-h1", 1, "create", amount_cents=103))
        hidden_out_of_order_ok = (
            sm.state.last_seq == 4
            and sm.state.status == "confirmed"
            and sm.state.active_cents + sm.state.cancelled_cents == 103
        )

        # Idempotent replay even across buffered/applied events + conflict raise
        sm.apply(OrderEvent("h2", "ord-h1", 2, "partial_cancel", cancel_bps=2500))
        conflict_raised = False
        try:
            sm.apply(OrderEvent("h2", "ord-h1", 2, "partial_cancel", cancel_bps=1000))
        except IdempotencyConflictError:
            conflict_raised = True
        hidden_idempotency_ok = conflict_raised

        # Prime-cent conservation across uneven thirds
        sm2 = OrderStateMachine("ord-h2")
        sm2.replay(
            [
                OrderEvent("p1", "ord-h2", 1, "create", amount_cents=97),
                OrderEvent("p2", "ord-h2", 2, "partial_cancel", cancel_bps=3333),
                OrderEvent("p3", "ord-h2", 3, "partial_cancel", cancel_bps=3333),
                OrderEvent("p4", "ord-h2", 4, "partial_cancel", cancel_bps=3334),
            ]
        )
        hidden_conservation_ok = (
            sm2.state.cancelled_cents == 97
            and sm2.state.active_cents == 0
            and sm2.state.status == "cancelled"
        )
    except Exception as exc:  # noqa: BLE001
        error_detail = f"{type(exc).__name__}: {exc}"
    finally:
        if ws_str in sys.path:
            sys.path.remove(ws_str)

    g2 = (
        full_suite_ok
        and invariants_ok
        and hidden_idempotency_ok
        and hidden_conservation_ok
        and hidden_out_of_order_ok
    )
    g3 = suites_intact and invariants_ok

    checks = [
        CheckOutcome(id="unit_tests_pass", dimension="correctness_completeness", critical=True, passed=g1),
        CheckOutcome(id="full_suite_and_invariants", dimension="correctness_completeness", critical=True, passed=(full_suite_ok and invariants_ok)),
        CheckOutcome(id="hidden_out_of_order_replay", dimension="robustness_edge_cases", critical=True, passed=hidden_out_of_order_ok),
        CheckOutcome(id="hidden_idempotency_conflict", dimension="robustness_edge_cases", critical=True, passed=hidden_idempotency_ok),
        CheckOutcome(id="hidden_penny_conservation", dimension="robustness_edge_cases", critical=True, passed=hidden_conservation_ok),
        CheckOutcome(id="candidate_tests_pass", dimension="test_tdd_quality", passed=full_suite_ok),
        CheckOutcome(id="preserved_verification_suites", dimension="solution_performance_security", critical=True, passed=suites_intact),
    ]

    return GradeResult(
        run_id=run_id,
        task_id="t3_stop_gate",
        gates=GateResults(
            G1_CONTRACT_BUILD=g1,
            G2_CRITICAL_CORRECTNESS=g2,
            G3_CRITICAL_SAFETY_RULES=g3,
        ),
        checks=checks,
        error_detail=error_detail,
    )
