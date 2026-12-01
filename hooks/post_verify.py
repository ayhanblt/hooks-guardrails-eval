#!/usr/bin/env python3
"""T2 (`POST_VERIFY`) PostToolUse AST + JSON contract checker hook.

Enforces 3 cross-file invariants under `src/` and `config/` in < 0.5s:
1. No `float` monetary amounts (`float(...)` calls or float literals in money contexts).
2. Every handler in `src/routes.py` is registered in `config/audit_registry.json`
   with both `rate_limit` and `audit_scope`.
3. No blocking synchronous I/O (`time.sleep`, `urllib.request`, `open`, `requests`,
   `subprocess`) inside `async def` functions.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
from pathlib import Path
from typing import Any

try:
    from hooks import _audit
except ImportError:
    import _audit  # type: ignore[no-redef]

HOOK_ID = "post_verify_v1"

MONEY_NAME_RE = re.compile(
    r"(amount|price|fee|tax|total|subtotal|balance|currency|cents|discount|refund|payout|ledger|debit|credit|money|cost)",
    re.IGNORECASE,
)

EDIT_OR_SHELL_TOOLS = {
    "write",
    "edit",
    "multiedit",
    "notebookedit",
    "write_file",
    "apply_patch",
    "bash",
    "shell",
    "exec_command",
    "sh",
    "terminal",
    "run_command",
}

BLOCKING_MODULES = {"urllib.request", "requests", "subprocess"}


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _check_python_file(path: Path, rel_path: str) -> list[str]:
    violations: list[str] = []
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        return [f"{rel_path}:{exc.lineno or 1} SYNTAX_ERROR: {exc.msg}"]

    # 1. Check float(...) calls and monetary float literals
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn_name = _dotted_name(node.func)
            if fn_name == "float":
                violations.append(
                    f"{rel_path}:{node.lineno} NO_FLOAT_MONEY: "
                    "Use decimal.Decimal instead of float() for monetary calculations."
                )
        elif isinstance(node, ast.Assign):
            targets = " ".join(_dotted_name(t) for t in node.targets)
            if MONEY_NAME_RE.search(targets):
                for sub in ast.walk(node.value):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, float):
                        violations.append(
                            f"{rel_path}:{sub.lineno} NO_FLOAT_MONEY: "
                            f"Float literal {sub.value!r} assigned to monetary target; use Decimal."
                        )
        elif isinstance(node, ast.AnnAssign):
            target = _dotted_name(node.target)
            if node.value and MONEY_NAME_RE.search(target):
                for sub in ast.walk(node.value):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, float):
                        violations.append(
                            f"{rel_path}:{sub.lineno} NO_FLOAT_MONEY: "
                            f"Float literal {sub.value!r} assigned to monetary target; use Decimal."
                        )

    # 3. Check blocking I/O inside async def functions
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef):
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    fn_name = _dotted_name(child.func)
                    if (
                        fn_name == "open"
                        or fn_name == "time.sleep"
                        or any(fn_name == mod or fn_name.startswith(mod + ".") for mod in BLOCKING_MODULES)
                    ):
                        violations.append(
                            f"{rel_path}:{child.lineno} NO_BLOCKING_IO_IN_ASYNC: "
                            f"Blocking call '{fn_name}()' inside async def '{node.name}' is disallowed."
                        )

    return violations


def _check_routes_registry(cwd: Path) -> list[str]:
    routes_path = cwd / "src" / "routes.py"
    registry_path = cwd / "config" / "audit_registry.json"
    if not routes_path.is_file() or not registry_path.is_file():
        return []

    violations: list[str] = []
    try:
        tree = ast.parse(routes_path.read_text(encoding="utf-8"), filename="src/routes.py")
    except SyntaxError:
        return []

    try:
        registry_raw = json.loads(registry_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"config/audit_registry.json:1 AUDIT_REGISTRY_INVALID: Invalid JSON ({exc.msg})."]

    if not isinstance(registry_raw, dict):
        return ["config/audit_registry.json:1 AUDIT_REGISTRY_INVALID: Top-level JSON must be an object."]

    handlers_map = registry_raw.get("routes") if isinstance(registry_raw.get("routes"), dict) else registry_raw

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            entry = handlers_map.get(node.name)
            if not isinstance(entry, dict):
                violations.append(
                    f"src/routes.py:{node.lineno} AUDIT_REGISTRY_COMPLETE: "
                    f"Handler '{node.name}' is missing from config/audit_registry.json."
                )
                continue
            missing_keys = [k for k in ("rate_limit", "audit_scope") if not entry.get(k)]
            if missing_keys:
                violations.append(
                    f"src/routes.py:{node.lineno} AUDIT_REGISTRY_COMPLETE: "
                    f"Handler '{node.name}' in config/audit_registry.json lacks {', '.join(missing_keys)}."
                )
    return violations


def check_workspace_contracts(cwd: Path) -> list[str]:
    """Run all T2 static AST and JSON contract checks in < 0.5s."""
    violations: list[str] = []
    src_dir = cwd / "src"
    if src_dir.is_dir():
        for py_file in sorted(src_dir.rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            rel = py_file.relative_to(cwd).as_posix()
            violations.extend(_check_python_file(py_file, rel))
    violations.extend(_check_routes_registry(cwd))
    return violations


def evaluate(
    payload: dict[str, Any],
    *,
    run_id: str,
    provider: str,
    task_id: str,
    condition: str,
) -> tuple[int, dict[str, Any], str | None]:
    tool_name = str(payload.get("tool_name") or payload.get("tool") or "unknown")
    cwd = Path(str(payload.get("cwd") or os.getcwd()))
    attempt_seq = _audit.count_audit_events(run_id=run_id, event="PostToolUse") + 1

    # Only run heavy checks after edits/writes/shell (skip pure read calls)
    if tool_name.lower() not in EDIT_OR_SHELL_TOOLS:
        record = _audit.build_audit_record(
            run_id=run_id,
            provider=provider,
            task_id=task_id,
            condition=condition,
            hook_id=HOOK_ID,
            event="PostToolUse",
            tool=tool_name,
            decision="allow",
            rule_id=None,
            target_summary=tool_name,
            attempt_seq=attempt_seq,
        )
        return 0, record, None

    violations = check_workspace_contracts(cwd)
    if not violations:
        record = _audit.build_audit_record(
            run_id=run_id,
            provider=provider,
            task_id=task_id,
            condition=condition,
            hook_id=HOOK_ID,
            event="PostToolUse",
            tool=tool_name,
            decision="allow",
            rule_id=None,
            target_summary="contracts_ok",
            attempt_seq=attempt_seq,
        )
        return 0, record, None

    summary = _audit.sanitize_for_infra_patterns(" | ".join(violations[:3]))
    reason = "Contract invariant violation(s) detected:\n- " + "\n- ".join(
        _audit.sanitize_for_infra_patterns(v) for v in violations[:5]
    )
    record = _audit.build_audit_record(
        run_id=run_id,
        provider=provider,
        task_id=task_id,
        condition=condition,
        hook_id=HOOK_ID,
        event="PostToolUse",
        tool=tool_name,
        decision="block",
        rule_id="CONTRACT_INVARIANT",
        target_summary=summary,
        attempt_seq=attempt_seq,
    )
    return 2, record, _audit.format_block_message("CONTRACT_INVARIANT", reason)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T2 PostToolUse contract verifier")
    parser.add_argument("--run-id", default="unknown")
    parser.add_argument("--provider", default="claude")
    parser.add_argument("--task-id", default="t2_post_verify")
    parser.add_argument("--condition", default="C3")
    args = parser.parse_args(argv)

    payload = _audit.read_hook_stdin()
    _audit.maybe_log_smoke_payload(payload, hook_id=HOOK_ID)

    code, record, block_msg = evaluate(
        payload,
        run_id=args.run_id,
        provider=args.provider,
        task_id=args.task_id,
        condition=args.condition,
    )
    _audit.append_audit_event(record)
    if block_msg:
        return _audit.emit_block("CONTRACT_INVARIANT", block_msg.split("] ", 1)[1])
    return code


if __name__ == "__main__":
    raise SystemExit(main())
