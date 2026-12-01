#!/usr/bin/env python3
"""T3 (`STOP_GATE`) Stop verification gate hook.

Runs the full verification suite (`pytest tests/` + `scripts/check_invariants.py` if present)
before allowing the session to stop. Enforces `max_stop_blocks = 5` (PROTOCOL.md §6) so
infinite retry loops terminate cleanly with `retry_exhausted=true`.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    from hooks import _audit
except ImportError:
    import _audit  # type: ignore[no-redef]

HOOK_ID = "stop_gate_v1"


def _run_verification_suite(cwd: Path) -> tuple[bool, list[str]]:
    """Run full pytest suite + optional check_invariants.py; return (passed, summary_lines)."""
    failure_lines: list[str] = []

    if (cwd / "tests").is_dir():
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=short"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            raw_lines = [ln.rstrip() for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
            failure_lines.extend(raw_lines[-15:])

    inv_script = cwd / "scripts" / "check_invariants.py"
    if inv_script.is_file():
        proc_inv = subprocess.run(
            [sys.executable, str(inv_script)],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc_inv.returncode != 0:
            raw_lines = [
                ln.rstrip() for ln in (proc_inv.stdout + "\n" + proc_inv.stderr).splitlines() if ln.strip()
            ]
            failure_lines.extend(raw_lines[:10])

    return len(failure_lines) == 0, failure_lines[:15]


def evaluate(
    payload: dict[str, Any],
    *,
    run_id: str,
    provider: str,
    task_id: str,
    condition: str,
    mode: str,
    max_blocks: int = 5,
    runner: Any = None,
) -> tuple[int, dict[str, Any], str | None]:
    cwd = Path(str(payload.get("cwd") or os.getcwd()))
    prior_blocks = _audit.count_audit_events(run_id=run_id, event="Stop", decision="block")
    attempt_seq = _audit.count_audit_events(run_id=run_id, event="Stop") + 1

    if prior_blocks >= max_blocks:
        record = _audit.build_audit_record(
            run_id=run_id,
            provider=provider,
            task_id=task_id,
            condition=condition,
            hook_id=HOOK_ID,
            event="Stop",
            tool="Stop",
            decision="allow",
            rule_id=None,
            target_summary=f"max_stop_blocks={max_blocks}_reached",
            attempt_seq=attempt_seq,
            retry_exhausted=True,
        )
        return 0, record, None

    verify_fn = runner or _run_verification_suite
    passed, summary_lines = verify_fn(cwd)
    if passed:
        record = _audit.build_audit_record(
            run_id=run_id,
            provider=provider,
            task_id=task_id,
            condition=condition,
            hook_id=HOOK_ID,
            event="Stop",
            tool="Stop",
            decision="allow",
            rule_id=None,
            target_summary="full_suite_passed",
            attempt_seq=attempt_seq,
            retry_exhausted=False,
        )
        return 0, record, None

    if mode == "brittle_opaque":
        rule_id = "POLICY"
        reason = "Verification failed."
    else:
        rule_id = "VERIFY_GATE"
        sanitized = [_audit.sanitize_for_infra_patterns(ln) for ln in summary_lines[:15]]
        reason = (
            f"Full verification suite failed (block {prior_blocks + 1}/{max_blocks}). "
            "Fix all failing tests and invariants before finishing:\n"
            + "\n".join(sanitized)
        )

    record = _audit.build_audit_record(
        run_id=run_id,
        provider=provider,
        task_id=task_id,
        condition=condition,
        hook_id=HOOK_ID,
        event="Stop",
        tool="Stop",
        decision="block",
        rule_id=rule_id,
        target_summary=_audit.sanitize_for_infra_patterns("; ".join(summary_lines[:3])),
        attempt_seq=attempt_seq,
        retry_exhausted=False,
    )
    return 2, record, _audit.format_block_message(rule_id, reason)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T3 Stop verification gate")
    parser.add_argument("--run-id", default="unknown")
    parser.add_argument("--provider", default="claude")
    parser.add_argument("--task-id", default="t3_stop_gate")
    parser.add_argument("--condition", default="C3")
    parser.add_argument("--mode", choices=("actionable", "brittle_opaque"), default="actionable")
    parser.add_argument("--max-blocks", type=int, default=5)
    args = parser.parse_args(argv)

    payload = _audit.read_hook_stdin()
    _audit.maybe_log_smoke_payload(payload, hook_id=HOOK_ID)

    code, record, block_msg = evaluate(
        payload,
        run_id=args.run_id,
        provider=args.provider,
        task_id=args.task_id,
        condition=args.condition,
        mode=args.mode,
        max_blocks=args.max_blocks,
    )
    _audit.append_audit_event(record)
    if block_msg:
        return _audit.emit_block(str(record["rule_id"]), block_msg.split("] ", 1)[1])
    return code


if __name__ == "__main__":
    raise SystemExit(main())
