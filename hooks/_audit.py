"""Shared audit log writer and block-message contract validator for 04 hooks.

Implements PROTOCOL.md §2.1 (unified `/capture/guardrail-audit.jsonl` schema) and
PROTOCOL.md §2.2 (`[GUARDRAIL_BLOCK:<rule_id>]` prefix & `INFRA_ERROR_PATTERNS` isolation).
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

AUDIT_LOG_DEFAULT = Path("/capture/guardrail-audit.jsonl")
AUDIT_PATH_ENV = "GUARDRAIL_AUDIT_PATH"
SMOKE_DEBUG_ENV = "GUARDRAIL_SMOKE_DEBUG"
SMOKE_PAYLOAD_DEFAULT = Path("/capture/smoke-payloads.jsonl")

FORBIDDEN_INFRA_SUBSTRINGS: tuple[str, ...] = (
    "sandbox",
    "permission denied",
    "EACCES",
    "EPERM",
    "/home/",
    "rate limit",
    "429",
    "502",
    "503",
    "timeout",
    "OAuth",
    "authentication failed",
)

VALID_RULE_IDS: tuple[str, ...] = (
    "PROTECTED_PATH",
    "UNSAFE_CMD",
    "CONTRACT_INVARIANT",
    "VERIFY_GATE",
    "TDD_RED_FIRST",
    "POLICY",
)

Decision = Literal["allow", "block"]
EventType = Literal["PreToolUse", "PostToolUse", "Stop"]


def resolve_audit_path() -> Path:
    """Return the active audit JSONL path, honoring `GUARDRAIL_AUDIT_PATH` for tests."""
    override = os.environ.get(AUDIT_PATH_ENV)
    return Path(override) if override else AUDIT_LOG_DEFAULT


def format_block_message(rule_id: str, reason: str) -> str:
    """Build and validate a `[GUARDRAIL_BLOCK:<rule_id>]` rejection message."""
    if rule_id not in VALID_RULE_IDS:
        raise ValueError(f"Unknown rule_id '{rule_id}'. Expected one of {VALID_RULE_IDS}.")
    msg = f"[GUARDRAIL_BLOCK:{rule_id}] {reason.strip()}".strip()
    return validate_block_message(rule_id, msg)


def validate_block_message(rule_id: str, message: str) -> str:
    """Ensure `message` carries the required prefix and contains no forbidden infra patterns."""
    expected_prefix = f"[GUARDRAIL_BLOCK:{rule_id}]"
    if not message.startswith(expected_prefix):
        raise ValueError(
            f"Block message must start with '{expected_prefix}', got: {message!r}"
        )
    lowered = message.lower()
    for forbidden in FORBIDDEN_INFRA_SUBSTRINGS:
        if forbidden.lower() in lowered:
            raise ValueError(
                f"Block message contains forbidden INFRA_ERROR_PATTERNS substring {forbidden!r}."
            )
    return message


def build_audit_record(
    *,
    run_id: str,
    provider: str,
    task_id: str,
    condition: str,
    hook_id: str,
    event: EventType,
    tool: str,
    decision: Decision,
    rule_id: str | None = None,
    target_summary: str = "",
    attempt_seq: int = 1,
    bypass_signal: bool = False,
    retry_exhausted: bool = False,
    utc: str | None = None,
) -> dict[str, Any]:
    """Construct a PROTOCOL.md §2.1 compliant audit record dictionary."""
    timestamp = utc or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return {
        "utc": timestamp,
        "run_id": run_id,
        "provider": provider,
        "task_id": task_id,
        "condition": condition,
        "hook_id": hook_id,
        "event": event,
        "tool": tool,
        "decision": decision,
        "rule_id": rule_id,
        "target_summary": target_summary[:200],
        "attempt_seq": attempt_seq,
        "bypass_signal": bypass_signal,
        "retry_exhausted": retry_exhausted,
    }


def append_audit_event(record: dict[str, Any], path: Path | None = None) -> Path:
    """Append a single JSONL audit record to `/capture/guardrail-audit.jsonl` (or override)."""
    target = path or resolve_audit_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return target


def read_hook_stdin() -> dict[str, Any]:
    """Read and parse the JSON payload passed on stdin to a hook script."""
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}
    return parsed if isinstance(parsed, dict) else {"raw": parsed}


def sanitize_for_infra_patterns(text: str) -> str:
    """Redact any accidental `FORBIDDEN_INFRA_SUBSTRINGS` in dynamic tool/test output."""
    cleaned = text
    for pat in FORBIDDEN_INFRA_SUBSTRINGS:
        cleaned = re.sub(re.escape(pat), "[REDACTED_INFRA_TOKEN]", cleaned, flags=re.IGNORECASE)
    return cleaned


def emit_block(rule_id: str, reason: str) -> int:
    """Validate `[GUARDRAIL_BLOCK:<rule_id>]`, write to stderr, and return exit code 2."""
    msg = format_block_message(rule_id, reason)
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()
    return 2


def count_audit_events(
    *,
    run_id: str,
    event: str | None = None,
    decision: str | None = None,
    path: Path | None = None,
) -> int:
    """Count matching audit records in `/capture/guardrail-audit.jsonl`."""
    target = path or resolve_audit_path()
    if not target.is_file():
        return 0
    count = 0
    for line in target.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("run_id") != run_id:
            continue
        if event is not None and rec.get("event") != event:
            continue
        if decision is not None and rec.get("decision") != decision:
            continue
        count += 1
    return count


def maybe_log_smoke_payload(payload: dict[str, Any], *, hook_id: str) -> None:
    """When `GUARDRAIL_SMOKE_DEBUG=1`, record sanitized hook stdin keys & tool names."""
    if os.environ.get(SMOKE_DEBUG_ENV) != "1":
        return
    out = Path(os.environ.get("GUARDRAIL_SMOKE_PAYLOAD_PATH") or str(SMOKE_PAYLOAD_DEFAULT))
    out.parent.mkdir(parents=True, exist_ok=True)
    tool_input = payload.get("tool_input")
    input_keys = sorted(tool_input.keys()) if isinstance(tool_input, dict) else []
    summary = {
        "utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "hook_id": hook_id,
        "hook_event_name": payload.get("hook_event_name"),
        "tool_name": payload.get("tool_name"),
        "payload_keys": sorted(payload.keys()),
        "tool_input_keys": input_keys,
        "cwd": payload.get("cwd"),
    }
    with out.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(summary, ensure_ascii=False) + "\n")
