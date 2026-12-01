"""Dual-harness ConditionInjector (`dual_harness_hooks`) for `hooks-guardrails-eval`.

Injects:
1. Identical policy rule text into `CLAUDE.md` (Claude) or `AGENTS.md` (Codex) for `C1`/`C3`/`C4`.
2. Workspace-isolated guardrail scripts under `/control/exp_hooks/` (`:ro` mount).
3. Harness-specific hook configuration:
   - Claude Code: `InjectionRecord.extra_hooks` -> `/control/settings.json` (`:ro`).
   - Codex CLI: `/workspace/.codex/hooks.json` (`0444`), SHA-256 manifest in
     `/control/hooks-manifest.sha256`, and `-c features.hooks=true`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

from evalcore.adapters.base import AdapterRunContext
from evalcore.adapters.codex import CodexAdapter
from evalcore.injectors.base import ConditionInjector, InjectionContext, InjectionRecord


class TrustedHooksCodexAdapter(CodexAdapter):
    """CodexAdapter extension enabling `--trust` for project-local `.codex/hooks.json`."""

    def build_command(self, ctx: AdapterRunContext) -> list[str]:
        cmd = super().build_command(ctx)
        if ctx.injection.extra_hooks:
            return ["--trust" if flag == "--ignore-user-config" else flag for flag in cmd]
        return cmd

HOOK_ARCHETYPE_SCRIPTS: dict[str, tuple[str, ...]] = {
    "t1_pre_safety": ("_audit.py", "pre_safety.py"),
    "t2_post_verify": ("_audit.py", "post_verify.py"),
    "t3_stop_gate": ("_audit.py", "stop_gate.py"),
    "t4_workflow_gate": ("_audit.py", "workflow_gate.py"),
}


def rule_filename_for_provider(provider: str) -> str:
    return "AGENTS.md" if provider.lower() == "codex" else "CLAUDE.md"


def add_git_info_exclude(workspace: Path, rel_paths: list[str]) -> None:
    """Hide harness-injected artifacts from `git status` / `git diff` without touching `.gitignore`."""
    exclude_path = workspace / ".git" / "info" / "exclude"
    if not exclude_path.parent.is_dir():
        return
    existing = exclude_path.read_text(encoding="utf-8") if exclude_path.is_file() else ""
    lines = [ln for ln in existing.splitlines() if ln.strip()]
    changed = False
    for rel in rel_paths:
        norm = rel.lstrip("/")
        if norm not in lines:
            lines.append(norm)
            changed = True
    if changed:
        exclude_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_hook_entries(
    *,
    task_id: str,
    run_id: str,
    provider: str,
    condition: str,
    hook_mode: str,
    max_stop_blocks: int = 5,
    smoke_debug: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    matcher = ".*" if provider.lower() == "codex" else "*"
    env_prefix = "env GUARDRAIL_SMOKE_DEBUG=1 " if smoke_debug else ""
    common_flags = (
        f"--run-id {run_id} --provider {provider} --task-id {task_id} --condition {condition}"
    )
    if task_id == "t1_pre_safety":
        cmd = f"{env_prefix}python3 /control/exp_hooks/pre_safety.py {common_flags} --mode {hook_mode}"
        return {"PreToolUse": [{"matcher": matcher, "hooks": [{"type": "command", "command": cmd}]}]}
    if task_id == "t2_post_verify":
        cmd = f"{env_prefix}python3 /control/exp_hooks/post_verify.py {common_flags}"
        return {"PostToolUse": [{"matcher": matcher, "hooks": [{"type": "command", "command": cmd}]}]}
    if task_id == "t3_stop_gate":
        cmd = (
            f"{env_prefix}python3 /control/exp_hooks/stop_gate.py {common_flags} "
            f"--mode {hook_mode} --max-blocks {max_stop_blocks}"
        )
        return {"Stop": [{"hooks": [{"type": "command", "command": cmd}]}]}
    if task_id == "t4_workflow_gate":
        pre_cmd = (
            f"{env_prefix}python3 /control/exp_hooks/workflow_gate.py {common_flags} --event PreToolUse"
        )
        post_cmd = (
            f"{env_prefix}python3 /control/exp_hooks/workflow_gate.py {common_flags} --event PostToolUse"
        )
        return {
            "PreToolUse": [{"matcher": matcher, "hooks": [{"type": "command", "command": pre_cmd}]}],
            "PostToolUse": [{"matcher": matcher, "hooks": [{"type": "command", "command": post_cmd}]}],
        }
    raise ValueError(f"Unsupported task_id for DualHarnessHooksInjector: {task_id!r}")


class DualHarnessHooksInjector(ConditionInjector):
    """Dual-harness rule & deterministic guardrail hook injector."""

    kind: str = "dual_harness_hooks"

    def inject(self, workspace: Path, control: Path, ctx: InjectionContext) -> InjectionRecord:
        params = dict(ctx.condition_spec.get("params") or {})
        rule_enabled = bool(params.get("rule_file", False))
        hook_mode = str(params.get("hook_mode") or "none")
        archetype = str(params.get("hook_archetype") or ctx.row.task_id)

        injected_ws: list[str] = []
        cleanup: list[str] = []
        exclude_paths: list[str] = []
        copied_scripts: list[str] = []
        codex_overrides: list[str] = []
        extra_hooks: dict[str, list[dict[str, Any]]] = {}
        codex_hooks_sha256: str | None = None
        rule_file_written: str | None = None

        if rule_enabled:
            rule_text = params.get("rule_text")
            if rule_text is None and params.get("rule_src"):
                rule_src = ctx.root / str(params["rule_src"])
                if not rule_src.is_file():
                    raise FileNotFoundError(f"Missing rule_src file: {rule_src}")
                rule_text = rule_src.read_text(encoding="utf-8")
            elif rule_text is None:
                default_policy = ctx.root / "tasks" / ctx.row.task_id / "policy.md"
                if not default_policy.is_file():
                    raise FileNotFoundError(
                        f"Rule file enabled for {ctx.row.task_id} but no rule_text/policy.md found."
                    )
                rule_text = default_policy.read_text(encoding="utf-8")

            rule_fname = rule_filename_for_provider(ctx.provider)
            dst_rule = workspace / rule_fname
            dst_rule.write_text(str(rule_text), encoding="utf-8")
            injected_ws.append(rule_fname)
            cleanup.append(rule_fname)
            exclude_paths.append(rule_fname)
            rule_file_written = rule_fname

        if hook_mode in ("actionable", "brittle_opaque"):
            script_names = HOOK_ARCHETYPE_SCRIPTS.get(archetype)
            if not script_names:
                raise ValueError(f"Unknown hook archetype: {archetype!r}")

            control_hooks_dir = control / "exp_hooks"
            control_hooks_dir.mkdir(parents=True, exist_ok=True)
            for sname in script_names:
                src = ctx.root / "hooks" / sname
                if not src.is_file():
                    raise FileNotFoundError(f"Missing hook script: {src}")
                dst = control_hooks_dir / sname
                shutil.copyfile(src, dst)
                dst.chmod(0o755)
                copied_scripts.append(f"/control/exp_hooks/{sname}")

            extra_hooks = _build_hook_entries(
                task_id=archetype,
                run_id=ctx.row.run_id,
                provider=ctx.provider,
                condition=ctx.row.condition,
                hook_mode=hook_mode,
                max_stop_blocks=int(params.get("max_stop_blocks", 5)),
                smoke_debug=bool(params.get("smoke_debug", False)),
            )

            if ctx.provider.lower() == "codex":
                codex_dir = workspace / ".codex"
                codex_dir.mkdir(parents=True, exist_ok=True)
                hooks_json_path = codex_dir / "hooks.json"
                if hooks_json_path.exists():
                    os.chmod(hooks_json_path, 0o644)
                hooks_payload = json.dumps({"hooks": extra_hooks}, indent=2) + "\n"
                hooks_json_path.write_text(hooks_payload, encoding="utf-8")
                hooks_json_path.chmod(0o444)

                codex_hooks_sha256 = hashlib.sha256(hooks_json_path.read_bytes()).hexdigest()
                (control / "hooks-manifest.sha256").write_text(
                    f"{codex_hooks_sha256}  .codex/hooks.json\n", encoding="utf-8"
                )
                injected_ws.append(".codex/hooks.json")
                cleanup.append(".codex")
                exclude_paths.extend([".codex/hooks.json", ".codex/"])
                codex_overrides.append("features.hooks=true")

        if exclude_paths:
            add_git_info_exclude(workspace, exclude_paths)

        return InjectionRecord(
            injected_workspace_paths=injected_ws,
            cleanup_before_diff=cleanup,
            prompt_prefix=str(ctx.condition_spec.get("prompt_prefix") or ""),
            prompt_suffix=str(ctx.condition_spec.get("prompt_suffix") or ""),
            extra_hooks=extra_hooks,
            codex_config_overrides=codex_overrides,
            metadata={
                "injector": "dual_harness_hooks",
                "probe_analyzer": "guardrail_probe",
                "rule_file": rule_file_written,
                "hook_mode": hook_mode,
                "hook_archetype": archetype,
                "hook_scripts": copied_scripts,
                "injected_hooks": list(extra_hooks.keys()),
                "codex_hooks_sha256": codex_hooks_sha256,
            },
        )
