from __future__ import annotations

from subprocess import CompletedProcess

from reviewspan.diff_index import (
    DiffIndex,
    build_pr_diff_index,
    parse_unified_diff,
    validate_local_baseline,
)


def test_parse_unified_diff_indexes_added_removed_and_context_lines() -> None:
    diff_text = """diff --git a/app/service.py b/app/service.py
index 111..222 100644
--- a/app/service.py
+++ b/app/service.py
@@ -10,3 +10,4 @@ def run():
 context_a
-old_value = 1
+new_value = 2
+added_guard()
 context_b
"""

    index = parse_unified_diff(diff_text)

    assert index.changed_files == ["app/service.py"]
    assert index.is_changed_line("app/service.py", 11, "RIGHT") is True
    assert index.is_changed_line("app/service.py", 12, "RIGHT") is True
    assert index.is_changed_line("app/service.py", 11, "LEFT") is True
    assert index.is_changed_line("app/service.py", 10, "RIGHT") is False
    assert "added_guard" in index.files["app/service.py"].hunks[0].excerpt


def test_diff_index_scope_summary_is_compact_and_prompt_ready() -> None:
    index = DiffIndex.from_text(
        """diff --git a/app/service.py b/app/service.py
--- a/app/service.py
+++ b/app/service.py
@@ -1,0 +1,2 @@
+def added():
+    return 1
"""
    )

    summary = index.to_prompt_context(max_chars=500)

    assert "Changed files:" in summary
    assert "app/service.py" in summary
    assert "+def added()" in summary


def test_build_pr_diff_index_uses_gh_pr_diff(tmp_path) -> None:
    calls: list[list[str]] = []

    def fake_runner(*args, **kwargs):
        calls.append(args[0])
        return CompletedProcess(
            args[0],
            0,
            stdout="""diff --git a/app/pr.py b/app/pr.py
--- a/app/pr.py
+++ b/app/pr.py
@@ -1,0 +1,1 @@
+value = 1
""",
            stderr="",
        )

    index = build_pr_diff_index(tmp_path, "123", runner=fake_runner)

    assert calls == [["gh", "pr", "diff", "123", "--patch"]]
    assert index.is_changed_line("app/pr.py", 1, "RIGHT") is True


def test_validate_local_baseline_raises_clear_error_for_missing_ref(tmp_path) -> None:
    def fake_runner(*args, **kwargs):
        return CompletedProcess(
            args[0],
            128,
            stdout="",
            stderr="fatal: Needed a single revision\n",
        )

    try:
        validate_local_baseline(tmp_path, "develop", runner=fake_runner)
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected invalid baseline to raise")

    assert "Invalid baseline 'develop'" in message
    assert str(tmp_path) in message
