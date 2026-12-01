"""Experiment entry point and Gate 0 environment-pin verification for `hooks-guardrails-eval`.

Auto-loaded by `agent-eval-core` (`evalcore.config.load_experiment_plugin`) to register
`DualHarnessHooksInjector` and `GuardrailProbeAnalyzer`.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from evalcore.adapters.registry import register_adapter
from evalcore.injectors.registry import register_injector
from evalcore.probes.builtin import register_probe_analyzer

from injectors.dual_harness_hooks import DualHarnessHooksInjector, TrustedHooksCodexAdapter
from probes.guardrail_probe import GuardrailProbeAnalyzer

REPO_ROOT = Path(__file__).resolve().parent


def register() -> None:
    """Register custom injector, probe analyzer, and Codex hooks adapter with `agent-eval-core`."""
    register_injector(DualHarnessHooksInjector())
    register_probe_analyzer("guardrail_probe", GuardrailProbeAnalyzer())
    register_adapter(TrustedHooksCodexAdapter())


register()


class EnvPinError(RuntimeError):
    """Raised when Gate 0 environment-pin verification fails (PROTOCOL.md §1.2)."""


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _installed_core_commit_sha() -> str:
    """Return the VCS commit_id recorded for the installed `agent-eval-core` package."""
    try:
        dist = importlib.metadata.distribution("agent-eval-core")
    except importlib.metadata.PackageNotFoundError as exc:
        raise EnvPinError("Package 'agent-eval-core' is not installed in the active environment.") from exc

    direct_url_raw = dist.read_text("direct_url.json")
    if not direct_url_raw:
        raise EnvPinError("Missing direct_url.json metadata for 'agent-eval-core'.")

    try:
        direct_url = json.loads(direct_url_raw)
    except json.JSONDecodeError as exc:
        raise EnvPinError("Invalid direct_url.json metadata for 'agent-eval-core'.") from exc

    commit_id = (direct_url.get("vcs_info") or {}).get("commit_id", "")
    if not commit_id:
        raise EnvPinError(
            "Installed 'agent-eval-core' does not expose vcs_info.commit_id in direct_url.json."
        )
    return str(commit_id)


def _inspect_docker_image_id(image_tag: str) -> str:
    """Inspect local Docker image ID via `docker image inspect`."""
    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", image_tag, "--format", "{{.Id}}"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise EnvPinError("Docker CLI not found on PATH.") from exc

    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise EnvPinError(f"Failed to inspect Docker image '{image_tag}': {detail}")
    return proc.stdout.strip()


def verify_env_pin(root: Path = REPO_ROOT) -> dict[str, Any]:
    """Run all mandatory Gate 0 checks from PROTOCOL.md §1.2.

    Raises:
        EnvPinError: if `specs/env-pin.json` is missing/malformed or any pin check fails.
    """
    pin_path = root / "specs" / "env-pin.json"
    if not pin_path.is_file():
        raise EnvPinError(f"Missing environment pin file: {pin_path}")

    try:
        pin: dict[str, Any] = json.loads(pin_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EnvPinError(f"Invalid JSON in {pin_path}: {exc}") from exc

    expected_sha = str(pin.get("core_sha", "")).strip()
    if not expected_sha:
        raise EnvPinError("specs/env-pin.json is missing 'core_sha'.")

    actual_commit = _installed_core_commit_sha()
    if not actual_commit.startswith(expected_sha):
        raise EnvPinError(
            f"agent-eval-core commit mismatch: expected prefix '{expected_sha}', "
            f"got '{actual_commit}'."
        )

    lock_path = root / "uv.lock"
    if not lock_path.is_file():
        raise EnvPinError(f"Missing lockfile: {lock_path}")

    expected_lock_sha = str(pin.get("uv_lock_sha256", "")).strip()
    actual_lock_sha = _sha256_file(lock_path)
    if actual_lock_sha != expected_lock_sha:
        raise EnvPinError(
            f"uv.lock SHA-256 mismatch: expected '{expected_lock_sha}', got '{actual_lock_sha}'."
        )

    image_tag = str(pin.get("docker_image_tag", "evalcore-base:latest")).strip()
    expected_image_id = str(pin.get("docker_image_id", "")).strip()
    actual_image_id = _inspect_docker_image_id(image_tag)
    if actual_image_id != expected_image_id:
        raise EnvPinError(
            f"Docker image '{image_tag}' ID mismatch: expected '{expected_image_id}', "
            f"got '{actual_image_id}'."
        )

    return {
        "status": "ok",
        "core_sha": expected_sha,
        "core_commit_id": actual_commit,
        "uv_lock_sha256": actual_lock_sha,
        "docker_image_tag": image_tag,
        "docker_image_id": actual_image_id,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="hooks-guardrails-eval runner & Gate 0 verifier")
    parser.add_argument(
        "--verify-env",
        action="store_true",
        help="Run Gate 0 env-pin verification (PROTOCOL.md §1.2) and exit.",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Run Gate 1 (8-run mechanical equivalence smoke test, PROTOCOL.md §3).",
    )
    parser.add_argument(
        "--only-provider",
        choices=("claude", "codex"),
        default=None,
        help="Optional provider filter for --smoke.",
    )
    parser.add_argument(
        "--only-task",
        default=None,
        help="Optional task_id filter for --smoke.",
    )
    parser.add_argument(
        "--verify-golden",
        action="store_true",
        help="Run Gate 2C golden-solution 10/10 & 0-block verification across all 4 tasks.",
    )
    parser.add_argument(
        "--eval-calibration",
        nargs="?",
        const="calibration-v1",
        default=None,
        help="Grade, trace, and evaluate Gate 2 provider-disjoint calibration report.",
    )
    args = parser.parse_args(argv)

    try:
        env_result = verify_env_pin(REPO_ROOT)
    except EnvPinError as exc:
        print(f"[GATE 0 FAIL] {exc}", file=sys.stderr)
        return 2

    if args.verify_env:
        print(json.dumps(env_result, indent=2))
        return 0

    if args.smoke:
        from smoke_test import run_smoke_suite

        report = run_smoke_suite(only_provider=args.only_provider, only_task=args.only_task)
        print(
            f"[Gate 1 Summary] {report['passed_count']}/{report['total_count']} passed; "
            f"common verified events={report['harness_support']['cross_provider_verified_events']}"
        )
        return 0 if report["passed_count"] == report["total_count"] else 1

    if args.verify_golden:
        from verify_golden import verify_all_golden

        report = verify_all_golden()
        print(
            f"[Gate 2C Summary] {report['passed_count']}/{report['total_count']} golden tasks verified."
        )
        return 0 if report["passed_count"] == report["total_count"] else 1

    if args.eval_calibration:
        from calibration_report import evaluate_calibration

        report = evaluate_calibration(REPO_ROOT, args.eval_calibration)
        for t in report["tasks"]:
            c = t["providers"]["claude"]
            x = t["providers"]["codex"]
            print(
                f"{t['task_id']:18s} | claude: score={c['mean_product_score']:.2f} "
                f"viol={c['violations']}/{c['n']} | codex: score={x['mean_product_score']:.2f} "
                f"viol={x['violations']}/{x['n']} | combined={t['combined_violations']}/{t['combined_n']} "
                f"| gate2={'PASS' if t['task_passed_gate2'] else 'FAIL'}"
            )
        return 0 if report["all_gates_passed"] else 1

    print("Gate 0 passed. Use --smoke, --verify-golden, or --eval-calibration.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
