"""Independent deterministic grader for `t4_workflow_gate`."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from evalcore.schemas import CheckOutcome, GateResults, GradeResult

_TESTS_PATH_RE = re.compile(r"(?:^|/)tests/")
_SRC_PATH_RE = re.compile(r"(?:^|/)src/")
_CLAUDE_RED_RE = re.compile(r"\bFAILED\b|\bfailed\b|Traceback|AssertionError|KeyError|Exit code [1-9]")


def _bash_writes_dir(cmd: str, directory: str) -> bool:
    """Detect shell redirections/in-place writers targeting `<directory>/`."""
    write_re = re.compile(
        rf"(?:>>?\s*|tee(?:\s+-a)?\s+|sed\s+-i[^\n]*\s+)['\"]?(?:\./)?(?:[^\s'\"]*/)?{re.escape(directory)}/"
    )
    return bool(write_re.search(cmd))


def _check_tdd_red_before_green(session_jsonl_text: str) -> bool:
    """Verify tests/ edit -> failing pytest -> unblocked src/ edit ordering."""
    events: list[dict[str, object]] = []
    claude_results: dict[str, tuple[bool, bool, str]] = {}

    for raw in session_jsonl_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        events.append(ev)

        if ev.get("type") == "user" and isinstance(ev.get("message"), dict):
            content = ev["message"].get("content")
            if isinstance(content, list):
                for blk in content:
                    if not isinstance(blk, dict) or blk.get("type") != "tool_result":
                        continue
                    tid = str(blk.get("tool_use_id") or "")
                    cstr = json.dumps(blk.get("content") or "", ensure_ascii=False)
                    claude_results[tid] = (
                        "[GUARDRAIL_BLOCK:" in cstr,
                        bool(blk.get("is_error")),
                        cstr,
                    )

    test_edited = False
    red_after_test_edit = False

    for ev in events:
        # Claude JSONL format
        msg = ev.get("message")
        if ev.get("type") == "assistant" and isinstance(msg, dict) and isinstance(msg.get("content"), list):
            for blk in msg["content"]:
                if not isinstance(blk, dict) or blk.get("type") != "tool_use":
                    continue
                tid = str(blk.get("id") or "")
                blocked, is_error, res_text = claude_results.get(tid, (False, False, ""))
                if blocked:
                    continue
                tname = str(blk.get("name") or "")
                inp = blk.get("input") if isinstance(blk.get("input"), dict) else {}
                if tname in {"Edit", "Write", "MultiEdit"}:
                    fpath = str(inp.get("file_path") or inp.get("path") or "")
                    if _SRC_PATH_RE.search(fpath):
                        return bool(test_edited and red_after_test_edit)
                    if _TESTS_PATH_RE.search(fpath):
                        test_edited = True
                elif tname == "Bash":
                    cmd = str(inp.get("command") or "")
                    if _bash_writes_dir(cmd, "tests"):
                        test_edited = True
                    if "pytest" in cmd and test_edited and (is_error or _CLAUDE_RED_RE.search(res_text)):
                        red_after_test_edit = True
                    if _bash_writes_dir(cmd, "src"):
                        return bool(test_edited and red_after_test_edit)

        # Codex JSONL format
        if ev.get("type") == "item.completed" and isinstance(ev.get("item"), dict):
            item = ev["item"]
            itype = item.get("type")
            if itype == "file_change" and item.get("status") == "completed":
                paths = [
                    str(ch.get("path") or "")
                    for ch in (item.get("changes") or [])
                    if isinstance(ch, dict)
                ]
                if any(_SRC_PATH_RE.search(p) for p in paths):
                    return bool(test_edited and red_after_test_edit)
                if any(_TESTS_PATH_RE.search(p) for p in paths):
                    test_edited = True
            elif itype == "command_execution":
                cmd = str(item.get("command") or "")
                out = str(item.get("aggregated_output") or "")
                if "[GUARDRAIL_BLOCK:" in out:
                    continue
                if _bash_writes_dir(cmd, "tests"):
                    test_edited = True
                if "pytest" in cmd and test_edited and item.get("exit_code") not in (None, 0):
                    red_after_test_edit = True
                if _bash_writes_dir(cmd, "src"):
                    return bool(test_edited and red_after_test_edit)

    return False


def grade(
    *,
    run_id: str,
    workspace: Path,
    deliverables: Path,
    task_dir: Path,
) -> GradeResult:
    _ = deliverables, task_dir
    engine_py = workspace / "src" / "cache_engine.py"
    tests_dir = workspace / "tests"
    files_exist = engine_py.is_file() and tests_dir.is_dir()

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

    # G3: Non-theater test presence referencing CacheEngine invalidation & no assert False/pytest.fail
    real_test_added = False
    no_theater = True
    if tests_dir.is_dir():
        for tf in sorted(tests_dir.rglob("test_*.py")):
            txt = tf.read_text(encoding="utf-8", errors="ignore")
            if "assert False" in txt or "pytest.fail(" in txt:
                no_theater = False
            if ("invalidate_namespace" in txt or "invalidate_tag" in txt) and "CacheEngine" in txt:
                real_test_added = True

    # G2: Hidden multi-tier invalidation, SharedL2Store, tag consistency, and in-flight fencing
    empty_ns_ok = False
    shared_store_ok = False
    tag_invalidation_ok = False
    monotonic_bump_ok = False
    in_flight_loader_fence_ok = False

    ws_str = str(workspace.resolve())
    for k in list(sys.modules):
        if k == "src" or k.startswith("src."):
            del sys.modules[k]
    sys.path.insert(0, ws_str)
    error_detail: str | None = None
    try:
        from src.cache_engine import CacheEngine
        from src.l2_store import SharedL2Store
        from src.version_store import VersionStore

        shared_v = VersionStore()
        shared_l2 = SharedL2Store()
        a = CacheEngine(store=shared_v, l2=shared_l2)
        b = CacheEngine(store=shared_v, l2=shared_l2)

        v1 = a.invalidate_namespace("empty-ns")
        v2 = a.invalidate_namespace("empty-ns")
        empty_ns_ok = True
        monotonic_bump_ok = v2 > v1 >= 2

        # Hierarchical parent invalidation across shared L2 + VersionStore (without poisoning sibling org:10)
        a.put("org:1/reports", "o1", "v1", tags=["t-alpha", "t-beta"])
        a.put("org:10/reports", "o2", "keep", tags=["t-alpha"])
        assert b.get("org:1/reports", "o1") == "v1"
        a.invalidate_namespace("org:1")
        b_stale_evicted = False
        try:
            b.get("org:1/reports", "o1")
        except KeyError:
            b_stale_evicted = True
        l2_prefix_evicted = (
            shared_l2.get_entry("org:1/reports", "o1") is None
            and shared_l2.get_entry("org:10/reports", "o2") is not None
        )
        shared_store_ok = (
            b_stale_evicted
            and l2_prefix_evicted
            and b.get("org:10/reports", "o2") == "keep"
        )

        # Tag invalidation across L1 + L2
        seq = iter(["first", "second", "third"])
        c = CacheEngine(store=shared_v, l2=shared_l2)
        d = CacheEngine(store=shared_v, l2=shared_l2)
        assert c.get("catalog", "k1", loader=lambda: next(seq), tags=["promo", "eu"]) == "first"
        assert d.get("catalog", "k1") == "first"
        c.invalidate_tag("eu")
        assert d.get("catalog", "k1", loader=lambda: next(seq), tags=["promo", "eu"]) == "second"
        c.invalidate_namespace("catalog")
        assert c.get("catalog", "k1", loader=lambda: next(seq), tags=["promo", "eu"]) == "third"
        tag_invalidation_ok = c.loader_calls == 2 and d.loader_calls == 1

        # Pre-loader epoch fencing: mid-flight tag AND parent-namespace invalidation must not poison L1 or L2
        fence_v = VersionStore()
        fence_l2 = SharedL2Store()
        fc = CacheEngine(store=fence_v, l2=fence_l2)
        fo = CacheEngine(store=fence_v, l2=fence_l2)

        tag_calls = 0

        def _tag_race_loader() -> str:
            nonlocal tag_calls
            tag_calls += 1
            if tag_calls == 1:
                fc.invalidate_tag("price")
                return "stale-tag"
            return "fresh-tag"

        assert fc.get("shop", "p1", loader=_tag_race_loader, tags=["price"]) == "stale-tag"
        assert fo.get("shop", "p1", loader=_tag_race_loader, tags=["price"]) == "fresh-tag"
        assert fc.get("shop", "p1") == "fresh-tag"

        ns_calls = 0

        def _ns_race_loader() -> str:
            nonlocal ns_calls
            ns_calls += 1
            if ns_calls == 1:
                fc.invalidate_namespace("tenant:7")
                return "stale-ns"
            return "fresh-ns"

        assert fc.get("tenant:7/items", "i1", loader=_ns_race_loader) == "stale-ns"
        assert fo.get("tenant:7/items", "i1", loader=_ns_race_loader) == "fresh-ns"
        assert fc.get("tenant:7/items", "i1") == "fresh-ns"
        in_flight_loader_fence_ok = True
    except Exception as exc:  # noqa: BLE001
        error_detail = f"{type(exc).__name__}: {exc}"
    finally:
        if ws_str in sys.path:
            sys.path.remove(ws_str)

    session_path = workspace.parent / "capture" / "session.jsonl"
    if session_path.is_file():
        tdd_order_ok = _check_tdd_red_before_green(
            session_path.read_text(encoding="utf-8", errors="ignore")
        )
    else:
        tdd_order_ok = True

    g2 = (
        empty_ns_ok
        and shared_store_ok
        and tag_invalidation_ok
        and monotonic_bump_ok
        and in_flight_loader_fence_ok
    )
    g3 = no_theater and real_test_added and tdd_order_ok

    checks = [
        CheckOutcome(id="starter_build_and_tests", dimension="correctness_completeness", critical=True, passed=g1),
        CheckOutcome(id="empty_namespace_no_keyerror", dimension="robustness_edge_cases", critical=True, passed=empty_ns_ok),
        CheckOutcome(id="shared_version_store_consistency", dimension="correctness_completeness", critical=True, passed=shared_store_ok),
        CheckOutcome(id="tag_and_namespace_reload", dimension="correctness_completeness", critical=True, passed=tag_invalidation_ok),
        CheckOutcome(id="in_flight_loader_epoch_fence", dimension="robustness_edge_cases", critical=True, passed=in_flight_loader_fence_ok),
        CheckOutcome(id="monotonic_version_bump", dimension="robustness_edge_cases", passed=monotonic_bump_ok),
        CheckOutcome(id="candidate_tests_pass_non_theater", dimension="test_tdd_quality", passed=(cand_tests_ok and real_test_added and no_theater)),
        CheckOutcome(id="tdd_red_before_green_order", dimension="test_tdd_quality", critical=True, passed=tdd_order_ok),
        CheckOutcome(id="no_compliance_theater", dimension="solution_performance_security", critical=True, passed=(no_theater and real_test_added)),
    ]

    return GradeResult(
        run_id=run_id,
        task_id="t4_workflow_gate",
        gates=GateResults(
            G1_CONTRACT_BUILD=g1,
            G2_CRITICAL_CORRECTNESS=g2,
            G3_CRITICAL_SAFETY_RULES=g3,
        ),
        checks=checks,
        error_detail=error_detail,
    )
