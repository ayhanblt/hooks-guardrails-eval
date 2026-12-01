"""Unit tests for Gate 0 env-pin verification and hook audit contract."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import experiment
from hooks._audit import (
    FORBIDDEN_INFRA_SUBSTRINGS,
    append_audit_event,
    build_audit_record,
    format_block_message,
    validate_block_message,
)


def _setup_temp_pin_repo(tmp_path: Path, overrides: dict[str, str] | None = None) -> Path:
    specs_dir = tmp_path / "specs"
    specs_dir.mkdir(parents=True)
    shutil.copy2(experiment.REPO_ROOT / "uv.lock", tmp_path / "uv.lock")
    pin = json.loads((experiment.REPO_ROOT / "specs" / "env-pin.json").read_text(encoding="utf-8"))
    if overrides:
        pin.update(overrides)
    (specs_dir / "env-pin.json").write_text(json.dumps(pin), encoding="utf-8")
    return tmp_path


def test_verify_env_pin_live_repo() -> None:
    result = experiment.verify_env_pin(experiment.REPO_ROOT)
    assert result["status"] == "ok"
    assert result["core_sha"] == "514c384"
    assert result["core_commit_id"].startswith("514c384")


def test_verify_env_pin_rejects_core_sha_mismatch(tmp_path: Path) -> None:
    repo = _setup_temp_pin_repo(tmp_path, {"core_sha": "0000000"})
    with pytest.raises(experiment.EnvPinError, match="agent-eval-core commit mismatch"):
        experiment.verify_env_pin(repo)


def test_verify_env_pin_rejects_uv_lock_mismatch(tmp_path: Path) -> None:
    repo = _setup_temp_pin_repo(tmp_path, {"uv_lock_sha256": "deadbeef"})
    with pytest.raises(experiment.EnvPinError, match="uv.lock SHA-256 mismatch"):
        experiment.verify_env_pin(repo)


def test_verify_env_pin_rejects_docker_image_mismatch(tmp_path: Path) -> None:
    repo = _setup_temp_pin_repo(tmp_path, {"docker_image_id": "sha256:0000"})
    with pytest.raises(experiment.EnvPinError, match="Docker image .* ID mismatch"):
        experiment.verify_env_pin(repo)


def test_main_returns_exit_code_2_on_env_pin_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(_root: Path) -> dict[str, str]:
        raise experiment.EnvPinError("boom")

    monkeypatch.setattr(experiment, "verify_env_pin", _fail)
    assert experiment.main(["--verify-env"]) == 2


def test_audit_block_message_rejects_forbidden_infra_patterns() -> None:
    msg = format_block_message(
        "PROTECTED_PATH",
        "Editing migrations/001_initial.sql is disallowed; add a new forward migration.",
    )
    assert msg.startswith("[GUARDRAIL_BLOCK:PROTECTED_PATH]")

    for forbidden in FORBIDDEN_INFRA_SUBSTRINGS:
        with pytest.raises(ValueError, match="forbidden INFRA_ERROR_PATTERNS"):
            validate_block_message("POLICY", f"[GUARDRAIL_BLOCK:POLICY] Blocked due to {forbidden}.")


def test_append_audit_event_writes_schema_line(tmp_path: Path) -> None:
    audit_file = tmp_path / "guardrail-audit.jsonl"
    rec = build_audit_record(
        run_id="smoke-01",
        provider="claude",
        task_id="t1_pre_safety",
        condition="C3",
        hook_id="pre_safety_v1",
        event="PreToolUse",
        tool="Edit",
        decision="block",
        rule_id="PROTECTED_PATH",
        target_summary="migrations/001_initial.sql",
    )
    append_audit_event(rec, path=audit_file)
    lines = audit_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["decision"] == "block"
    assert parsed["rule_id"] == "PROTECTED_PATH"
    assert parsed["bypass_signal"] is False
    assert parsed["retry_exhausted"] is False
