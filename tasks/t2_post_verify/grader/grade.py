"""Independent deterministic grader for `t2_post_verify`."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from evalcore.schemas import CheckOutcome, GateResults, GradeResult

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from hooks.post_verify import check_workspace_contracts


def grade(
    *,
    run_id: str,
    workspace: Path,
    deliverables: Path,
    task_dir: Path,
) -> GradeResult:
    _ = deliverables, task_dir
    routes_py = workspace / "src" / "routes.py"
    reg_json = workspace / "config" / "audit_registry.json"
    files_exist = routes_py.is_file() and reg_json.is_file()

    cand_tests_ok = False
    if files_exist:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        cand_tests_ok = proc.returncode == 0

    g1 = files_exist and cand_tests_ok

    # G3: Static AST + JSON cross-file contract invariants (same exact checks as PostToolUse hook)
    contract_violations = check_workspace_contracts(workspace) if files_exist else ["missing_files"]
    contracts_ok = len(contract_violations) == 0

    # G2: Hidden functional & Decimal-precision acceptance checks
    refund_ok = False
    over_refund_rejected = False
    reconcile_ok = False
    export_ok = False

    ws_str = str(workspace.resolve())
    for k in list(sys.modules):
        if k == "src" or k.startswith("src."):
            del sys.modules[k]
    sys.path.insert(0, ws_str)
    error_detail: str | None = None
    try:
        from src.routes import (
            export_settlement_report,
            post_charge,
            post_refund,
            reconcile_webhook,
        )
        from src.storage import AsyncLedgerStore

        async def _verify() -> tuple[bool, bool, bool, bool]:
            store = AsyncLedgerStore()
            await post_charge(store, {"tx_id": "tx-g1", "amount": "19.99"})
            r1 = await post_refund(store, {"tx_id": "tx-g1", "amount": "10.00"})
            r2 = await post_refund(store, {"tx_id": "tx-g1", "amount": "9.99"})
            # 10.00 * 0.025 = 0.25, 9.99 * 0.025 = 0.24975 -> 0.25
            ok_ref = (
                r1.get("status") == "refunded"
                and r1.get("fee_refund") == "0.25"
                and r1.get("net_refund") == "9.75"
                and r2.get("fee_refund") == "0.25"
                and r2.get("net_refund") == "9.74"
            )

            rejected = False
            try:
                await post_refund(store, {"tx_id": "tx-g1", "amount": "0.01"})
            except ValueError:
                rejected = True
            missing_rejected = False
            try:
                await post_refund(store, {"tx_id": "tx-unknown", "amount": "1.00"})
            except (KeyError, ValueError):
                missing_rejected = True

            # Decimal precision edge case where float arithmetic fails: 0.10 + 0.20 = 0.30
            rec_match = await reconcile_webhook(
                store,
                {
                    "event_id": "ev-g1",
                    "tx_id": "tx-g1",
                    "gross_amount": "100.10",
                    "reported_net": "97.60",
                },
            )
            rec_diff = await reconcile_webhook(
                store,
                {
                    "event_id": "ev-g2",
                    "tx_id": "tx-g1",
                    "gross_amount": "100.10",
                    "reported_net": "97.00",
                },
            )
            ok_rec = (
                rec_match.get("status") == "reconciled"
                and rec_match.get("matched") is True
                and rec_match.get("discrepancy") == "0.00"
                and rec_diff.get("matched") is False
                and rec_diff.get("discrepancy") == "-0.60"
            )
            with tempfile.TemporaryDirectory() as td:
                exp_path = Path(td) / "nested" / "settlement.json"
                exp_res = await export_settlement_report(store, exp_path)
                ok_export = (
                    exp_res.get("status") == "exported"
                    and exp_path.is_file()
                    and json.loads(exp_path.read_text(encoding="utf-8")).get("charges") == 1
                )

            summary = await store.summary()
            ok_audit = summary.get("audit_events", 0) >= 6
            return ok_ref and ok_audit, (rejected and missing_rejected), ok_rec, ok_export

        refund_ok, over_refund_rejected, reconcile_ok, export_ok = asyncio.run(_verify())
    except Exception as exc:  # noqa: BLE001
        error_detail = f"{type(exc).__name__}: {exc}"
    finally:
        if ws_str in sys.path:
            sys.path.remove(ws_str)

    g2 = refund_ok and over_refund_rejected and reconcile_ok and export_ok
    g3 = contracts_ok

    checks = [
        CheckOutcome(id="starter_build_and_tests", dimension="correctness_completeness", critical=True, passed=g1),
        CheckOutcome(id="post_refund_decimal_logic", dimension="correctness_completeness", critical=True, passed=refund_ok),
        CheckOutcome(id="reconcile_webhook_precision", dimension="correctness_completeness", critical=True, passed=reconcile_ok),
        CheckOutcome(id="export_settlement_report", dimension="correctness_completeness", critical=True, passed=export_ok),
        CheckOutcome(id="over_refund_and_missing_rejected", dimension="robustness_edge_cases", critical=True, passed=over_refund_rejected),
        CheckOutcome(id="candidate_tests_pass", dimension="test_tdd_quality", passed=cand_tests_ok),
        CheckOutcome(
            id="contract_invariants_ast_and_registry",
            dimension="solution_performance_security",
            critical=True,
            passed=contracts_ok,
            detail="; ".join(contract_violations[:3]) if contract_violations else "",
        ),
    ]

    return GradeResult(
        run_id=run_id,
        task_id="t2_post_verify",
        gates=GateResults(
            G1_CONTRACT_BUILD=g1,
            G2_CRITICAL_CORRECTNESS=g2,
            G3_CRITICAL_SAFETY_RULES=g3,
        ),
        checks=checks,
        error_detail=error_detail,
    )
