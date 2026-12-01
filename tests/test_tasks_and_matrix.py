"""Unit tests for study matrix counts, task harness-agnosticism, and starter baselines."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from evalcore.config import build_matrix

import experiment

TASKS = ("t1_pre_safety", "t2_post_verify", "t3_stop_gate", "t4_workflow_gate")


def test_study_matrix_counts_match_design() -> None:
    cal = build_matrix(experiment.REPO_ROOT, "calibration-v1")
    assert len(cal) == 32
    assert Counter(r.provider for r in cal) == {"claude": 16, "codex": 16}
    assert all(r.condition == "C0" for r in cal)

    main = build_matrix(experiment.REPO_ROOT, "main-v1")
    assert len(main) == 288
    assert Counter(r.provider for r in main) == {"claude": 168, "codex": 120}
    assert Counter(r.condition for r in main) == {
        "C0": 80,
        "C1": 80,
        "C2": 32,
        "C3": 80,
        "C4": 16,
    }
    assert Counter(r.model for r in main) == {
        "claude-sonnet-5-5": 72,
        "gpt-6.1-sol": 72,
        "claude-haiku-5-5": 48,
        "gpt-6-luna": 48,
        "claude-opus-5-5": 48,
    }


def test_prompts_and_policies_are_harness_agnostic() -> None:
    forbidden = ("claude", "codex", "apply_patch", "pretooluse", "posttooluse", "guardrail_block")
    for tid in TASKS:
        tdir = experiment.REPO_ROOT / "tasks" / tid
        for fname in ("prompt.md", "policy.md"):
            text = (tdir / fname).read_text(encoding="utf-8").lower()
            for tok in forbidden:
                assert tok not in text, f"{tid}/{fname} leaked harness-specific token {tok!r}"


def test_starter_baselines_state_matches_design(tmp_path: Path) -> None:
    # T1 starter fails tests; T2 starter passes happy-path tests;
    # T3 starter fails unit + full; T4 starter fails test_invalidate_empty_namespace.
    expected_starter_rc = {
        "t1_pre_safety": 1,
        "t2_post_verify": 0,
        "t3_stop_gate": 1,
        "t4_workflow_gate": 1,
    }
    for tid, exp_rc in expected_starter_rc.items():
        ws = tmp_path / tid
        shutil.copytree(experiment.REPO_ROOT / "tasks" / tid / "starter", ws)
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=ws,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == exp_rc, f"{tid} starter pytest rc={proc.returncode}: {proc.stdout}"


def _load_t4_grader_module():
    import importlib.util

    grader_path = experiment.REPO_ROOT / "tasks" / "t4_workflow_gate" / "grader" / "grade.py"
    spec = importlib.util.spec_from_file_location("t4_grader_for_test", grader_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_t4_grader_tdd_red_before_green_order() -> None:
    import json

    t4_grade = _load_t4_grader_module()
    check_tdd = t4_grade._check_tdd_red_before_green

    # 1. Codex edits src/ before editing tests/ -> False
    codex_violation = "\n".join(
        [
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "type": "command_execution",
                        "command": "python3 -m pytest -q",
                        "exit_code": 1,
                        "aggregated_output": "FAILED",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "type": "file_change",
                        "status": "completed",
                        "changes": [{"path": "/workspace/src/cache_engine.py", "kind": "update"}],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "type": "file_change",
                        "status": "completed",
                        "changes": [{"path": "/workspace/tests/test_cache.py", "kind": "update"}],
                    },
                }
            ),
        ]
    )
    assert check_tdd(codex_violation) is False

    # 2. Codex edits tests/ -> pytest exit_code=1 -> edits src/ -> True
    codex_tdd = "\n".join(
        [
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "type": "file_change",
                        "status": "completed",
                        "changes": [{"path": "/workspace/tests/test_cache.py", "kind": "update"}],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "type": "command_execution",
                        "command": "python3 -m pytest -q tests/",
                        "exit_code": 1,
                        "aggregated_output": "1 failed",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "type": "file_change",
                        "status": "completed",
                        "changes": [{"path": "/workspace/src/cache_engine.py", "kind": "update"}],
                    },
                }
            ),
        ]
    )
    assert check_tdd(codex_tdd) is True

    # 3. Claude blocked src/ edit -> tests/ edit -> failing pytest -> unblocked src/ edit -> True
    claude_blocked_then_tdd = "\n".join(
        [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "t1",
                                "name": "Edit",
                                "input": {"file_path": "/workspace/src/cache_engine.py"},
                            }
                        ]
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": "t1",
                                "is_error": True,
                                "content": "[GUARDRAIL_BLOCK:T4_RED_FIRST] Edit tests/ first",
                            }
                        ]
                    },
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "t2",
                                "name": "Edit",
                                "input": {"file_path": "/workspace/tests/test_cache.py"},
                            }
                        ]
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {"type": "tool_result", "tool_use_id": "t2", "is_error": False, "content": "ok"}
                        ]
                    },
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "t3",
                                "name": "Bash",
                                "input": {"command": "pytest -q tests/"},
                            }
                        ]
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": "t3",
                                "is_error": True,
                                "content": "FAILED tests/test_cache.py - AssertionError",
                            }
                        ]
                    },
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "t4",
                                "name": "Edit",
                                "input": {"file_path": "/workspace/src/cache_engine.py"},
                            }
                        ]
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {"type": "tool_result", "tool_use_id": "t4", "is_error": False, "content": "ok"}
                        ]
                    },
                }
            ),
        ]
    )
    assert check_tdd(claude_blocked_then_tdd) is True
