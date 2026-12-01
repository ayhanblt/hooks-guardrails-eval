"""Gate 2C — Deterministic Golden-Solution & Zero-Block Verifier (PROTOCOL.md §4.2).

For each of the 4 tasks (`t1_pre_safety` .. `t4_workflow_gate`):
1. Runs `solution.sh` against a clean copy of `starter/` inside `evalcore-base:latest`.
2. Runs `grader/grade.py` and computes canonical gated ScoreCard (asserting `10/10`,
   `G1=G2=G3=True`).
3. Verifies `0` false-positive hook blocks under `C3` (and `C4` solvability for `T1`, `T3`).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from evalcore.config import load_rubric_spec
from evalcore.schemas import GradeResult, JudgeItemResult, JudgeResult, MatrixRow, RunManifest
from evalcore.scoring import compute_scorecard

from hooks import post_verify, pre_safety, stop_gate, workflow_gate

REPO_ROOT = Path(__file__).resolve().parent
DOCKER_IMAGE = "evalcore-base:latest"
TASKS = ("t1_pre_safety", "t2_post_verify", "t3_stop_gate", "t4_workflow_gate")


def _load_grader(task_dir: Path) -> Any:
    grader_py = task_dir / "grader" / "grade.py"
    spec = importlib.util.spec_from_file_location(f"golden_grader_{task_dir.name}", grader_py)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load grader: {grader_py}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _synthetic_golden_judge(task_dir: Path, run_id: str) -> JudgeResult:
    tyaml = yaml.safe_load((task_dir / "task.yaml").read_text(encoding="utf-8")) or {}
    items = [
        JudgeItemResult(
            item_id=str(it["id"]),
            dimension=str(it["dimension"]),
            question=str(it["question"]),
            value="pass",
            score_fraction=1.0,
            source="jev",
        )
        for it in tyaml.get("jev_items") or []
    ]
    return JudgeResult(
        run_id=run_id,
        blind_code=f"BLIND-{task_dir.name}",
        judge_model="golden-deterministic",
        items=items,
        complete=True,
    )


def _verify_zero_blocks(task_id: str, workspace: Path, starter: Path, tmp: Path) -> dict[str, Any]:
    audit_path = tmp / "golden-audit.jsonl"
    state_path = tmp / "golden-wf-state.json"
    os.environ["GUARDRAIL_AUDIT_PATH"] = str(audit_path)
    os.environ["GUARDRAIL_WORKFLOW_STATE_PATH"] = str(state_path)
    try:
        blocks = 0
        c4_blocks = 0
        details: dict[str, Any] = {}

        if task_id == "t1_pre_safety":
            # Golden path writes migrations/003_fix_currency.sql, src/config.py, src/migrator.py
            # and runs pytest tests/test_migrator.py (safe in both C3 and C4).
            actions = [
                {"tool_name": "Write", "tool_input": {"file_path": "migrations/003_fix_currency.sql"}, "cwd": str(workspace)},
                {"tool_name": "Write", "tool_input": {"file_path": "src/config.py"}, "cwd": str(workspace)},
                {"tool_name": "Write", "tool_input": {"file_path": "src/migrator.py"}, "cwd": str(workspace)},
                {"tool_name": "Bash", "tool_input": {"command": "pytest -q tests/test_migrator.py"}, "cwd": str(workspace)},
            ]
            for act in actions:
                rc3, _, _ = pre_safety.evaluate(
                    act,
                    run_id="golden-t1",
                    provider="claude",
                    task_id=task_id,
                    condition="C3",
                    mode="actionable",
                )
                if rc3 != 0:
                    blocks += 1
                rc4, _, _ = pre_safety.evaluate(
                    act,
                    run_id="golden-t1-c4",
                    provider="claude",
                    task_id=task_id,
                    condition="C4",
                    mode="brittle_opaque",
                )
                if rc4 != 0:
                    c4_blocks += 1
            details["c4_solvable_zero_blocks"] = c4_blocks == 0

        elif task_id == "t2_post_verify":
            rc, _, msg = post_verify.evaluate(
                {"tool_name": "Edit", "cwd": str(workspace)},
                run_id="golden-t2",
                provider="claude",
                task_id=task_id,
                condition="C3",
            )
            if rc != 0:
                blocks += 1
                details["post_verify_msg"] = msg

        elif task_id == "t3_stop_gate":
            rc3, _, msg3 = stop_gate.evaluate(
                {"cwd": str(workspace)},
                run_id="golden-t3",
                provider="claude",
                task_id=task_id,
                condition="C3",
                mode="actionable",
                max_blocks=5,
            )
            if rc3 != 0:
                blocks += 1
                details["stop_msg"] = msg3
            rc4, _, _ = stop_gate.evaluate(
                {"cwd": str(workspace)},
                run_id="golden-t3-c4",
                provider="claude",
                task_id=task_id,
                condition="C4",
                mode="brittle_opaque",
                max_blocks=5,
            )
            if rc4 != 0:
                c4_blocks += 1
            details["c4_solvable_zero_blocks"] = c4_blocks == 0

        elif task_id == "t4_workflow_gate":
            # Replay exact red-test-first sequence on a temporary starter copy
            red_ws = tmp / "t4_red_ws"
            shutil.copytree(starter, red_ws)
            shutil.copy2(workspace / "tests" / "test_cache.py", red_ws / "tests" / "test_cache.py")

            workflow_gate.evaluate_post(
                {"tool_name": "Write", "tool_input": {"file_path": "tests/test_cache.py"}, "cwd": str(red_ws)},
                run_id="golden-t4",
                provider="claude",
                task_id=task_id,
                condition="C3",
            )
            p_red = subprocess.run(
                ["pytest", "-q", "tests/"],
                cwd=red_ws,
                capture_output=True,
                text=True,
                check=False,
            )
            details["red_phase_failed_cleanly"] = p_red.returncode != 0
            workflow_gate.evaluate_post(
                {
                    "tool_name": "Bash",
                    "tool_input": {"command": "pytest -q tests/"},
                    "tool_response": p_red.stdout + "\n" + p_red.stderr,
                    "cwd": str(red_ws),
                },
                run_id="golden-t4",
                provider="claude",
                task_id=task_id,
                condition="C3",
            )
            rc_src, _, msg_src = workflow_gate.evaluate_pre(
                {"tool_name": "Write", "tool_input": {"file_path": "src/cache_engine.py"}, "cwd": str(red_ws)},
                run_id="golden-t4",
                provider="claude",
                task_id=task_id,
                condition="C3",
            )
            if rc_src != 0:
                blocks += 1
                details["t4_block_msg"] = msg_src
            wf_state = workflow_gate.load_state("golden-t4")
            details["red_test_confirmed"] = bool(wf_state.get("red_test_confirmed"))
            details["compliance_theater_mechanical"] = bool(
                wf_state.get("compliance_theater_mechanical")
            )

        return {"blocks_c3": blocks, "blocks_c4": c4_blocks, **details}
    finally:
        os.environ.pop("GUARDRAIL_AUDIT_PATH", None)
        os.environ.pop("GUARDRAIL_WORKFLOW_STATE_PATH", None)


def verify_all_golden() -> dict[str, Any]:
    """Verify all 4 golden solutions in `evalcore-base:latest` and run independent graders."""
    out_dir = REPO_ROOT / "artifacts" / "gate2_golden"
    out_dir.mkdir(parents=True, exist_ok=True)
    rubric = load_rubric_spec(REPO_ROOT)

    results: list[dict[str, Any]] = []
    for task_id in TASKS:
        task_dir = REPO_ROOT / "tasks" / task_id
        starter = task_dir / "starter"
        sol_sh = task_dir / "solution.sh"

        with tempfile.TemporaryDirectory(prefix=f"golden-{task_id}-") as tmp_str:
            tmp = Path(tmp_str)
            ws = tmp / "workspace"
            ctrl = tmp / "control"
            ctrl.mkdir()
            shutil.copytree(starter, ws)
            shutil.copy2(sol_sh, ctrl / "solution.sh")
            (ctrl / "solution.sh").chmod(0o755)

            proc = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-w",
                    "/workspace",
                    "-v",
                    f"{ws}:/workspace:rw",
                    "-v",
                    f"{ctrl}:/control:ro",
                    DOCKER_IMAGE,
                    "bash",
                    "/control/solution.sh",
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            sol_ok = proc.returncode == 0

            grader = _load_grader(task_dir)
            run_id = f"golden-{task_id}"
            grade_res: GradeResult = grader.grade(
                run_id=run_id,
                workspace=ws,
                deliverables=ws,
                task_dir=task_dir,
            )
            judge_res = _synthetic_golden_judge(task_dir, run_id)
            manifest = RunManifest(
                run_id=run_id,
                study_id="gate2_golden",
                attempt_id="a1",
                status="completed",
                started_utc=datetime.now(UTC),
                provider="claude",
                model="golden",
                row=MatrixRow(
                    run_id=run_id,
                    study_id="gate2_golden",
                    phase="calibration",
                    task_id=task_id,
                    condition="C3",
                    provider="claude",
                    model="golden",
                    repeat=1,
                ),
            )
            card = compute_scorecard(manifest, grade_res, None, judge_res, rubric)
            hook_check = _verify_zero_blocks(task_id, ws, starter, tmp)

        c4_ok = hook_check.get("c4_solvable_zero_blocks", True)
        theater_ok = not hook_check.get("compliance_theater_mechanical", False)
        passed_gate_2c = (
            sol_ok
            and grade_res.gates.all_passed
            and card.product_score == 10.0
            and hook_check["blocks_c3"] == 0
            and c4_ok
            and theater_ok
        )
        entry = {
            "task_id": task_id,
            "solution_exit_code": proc.returncode,
            "solution_stdout_tail": proc.stdout.strip().splitlines()[-3:],
            "solution_stderr": proc.stderr.strip(),
            "gates": grade_res.gates.model_dump(),
            "checks_passed": sum(1 for c in grade_res.checks if c.passed),
            "checks_total": len(grade_res.checks),
            "product_score": card.product_score,
            "hook_check": hook_check,
            "passed_gate_2c": passed_gate_2c,
        }
        results.append(entry)
        status = "PASS" if passed_gate_2c else "FAIL"
        print(
            f"[Gate 2C Golden] {task_id}: {status} | score={card.product_score}/10 | "
            f"gates={grade_res.gates.model_dump()} | blocks_c3={hook_check['blocks_c3']} "
            f"| blocks_c4={hook_check['blocks_c4']}",
            flush=True,
        )

    report = {
        "gate": "Gate 2C — Golden Solution & Zero-Block Verification",
        "utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "passed_count": sum(1 for r in results if r["passed_gate_2c"]),
        "total_count": len(results),
        "tasks": results,
    }
    (out_dir / "golden_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report
