from __future__ import annotations

import subprocess
from pathlib import Path

from typer.testing import CliRunner

from reviewspan.cli import app
from reviewspan.diff_index import DiffIndex
from reviewspan.graph import GraphPreparation, maybe_prepare_graph
from reviewspan.models import (
    AnalyzerResult,
    CuratedFinding,
    RawFinding,
    ReviewerFailure,
    ReviewSession,
    SessionMode,
    SessionStatus,
    Severity,
    SuppressedFinding,
    SuppressionReason,
)
from reviewspan.review import curate_findings, run_review
from reviewspan.tools import ToolStatus

runner = CliRunner()


def test_curate_findings_deduplicates_duplicate_reports() -> None:
    findings = [
        RawFinding(
            reviewer="logic",
            category="correctness",
            severity=Severity.MAJOR,
            confidence=0.9,
            path="app/service.py",
            line=42,
            title="Null case missed",
            rationale="The function dereferences a missing record.",
            suggested_fix="Guard the missing record before dereferencing it.",
            evidence="record.name is used without checking for None.",
        ),
        RawFinding(
            reviewer="security",
            category="correctness",
            severity=Severity.MODERATE,
            confidence=0.8,
            path="app/service.py",
            line=42,
            title="Null case missed",
            rationale="The function dereferences a missing record.",
            suggested_fix="Guard the missing record before dereferencing it.",
            evidence="Same line has a nullable lookup result.",
        ),
    ]

    curated, suppressed = curate_findings(findings)

    assert len(curated) == 1
    assert [item.suppression_reason for item in suppressed] == [SuppressionReason.DUPLICATE]
    assert curated[0].severity == Severity.MAJOR
    assert curated[0].source_reviewers == ["logic", "security"]


def test_curate_findings_merges_same_location_reviewer_variants() -> None:
    findings = [
        RawFinding(
            reviewer="logic-regression",
            category="correctness",
            severity=Severity.MINOR,
            confidence=0.8,
            path="app/task.py",
            line=408,
            title="asyncio.run wraps parser in a bulk loop",
            rationale="Each applicant parse creates a fresh event loop in the bulk path.",
            suggested_fix="Move async orchestration outside the per-applicant loop.",
            evidence="asyncio.run(llm_parse_resume(...)) is inside the loop.",
        ),
        RawFinding(
            reviewer="architecture-conventions",
            category="architecture",
            severity=Severity.MODERATE,
            confidence=0.75,
            path="app/task.py",
            line=408,
            title="Inner-loop asyncio.run for resume parsing",
            rationale="Each bulk iteration spins up asyncio.run around resume parsing.",
            suggested_fix="Use one async boundary or expose a synchronous parser API.",
            evidence="asyncio.run is called per applicant.",
        ),
        RawFinding(
            reviewer="test-adequacy",
            category="test",
            severity=Severity.MODERATE,
            confidence=0.7,
            path="app/task.py",
            line=408,
            title="asyncio.run around async parser inside synchronous iteration",
            rationale="The event-loop boundary can regress teardown and mocking behavior.",
            suggested_fix="Add coverage for bulk parsing and remove per-item event-loop creation.",
            evidence="Router path awaits the parser while Celery spins a new event loop.",
        ),
    ]

    curated, suppressed = curate_findings(findings)

    assert [item.suppression_reason for item in suppressed] == [
        SuppressionReason.DUPLICATE,
        SuppressionReason.DUPLICATE,
    ]
    assert len(curated) == 1
    assert curated[0].severity == Severity.MODERATE
    assert curated[0].source_reviewers == [
        "architecture-conventions",
        "logic-regression",
        "test-adequacy",
    ]
    assert curated[0].final_title == "Inner-loop asyncio.run for resume parsing"


def test_curate_findings_merges_case_variant_diff_sides() -> None:
    findings = [
        RawFinding(
            reviewer="logic-regression",
            category="correctness",
            severity=Severity.MODERATE,
            confidence=0.8,
            path="app/service.py",
            line=8,
            side="RIGHT",
            title="MIME policy mismatch",
            rationale="The MIME allowlist disagrees with the upload policy.",
            suggested_fix="Use one source of truth for allowed file types.",
            evidence="ALLOWED_MIME includes application/msword.",
        ),
        RawFinding(
            reviewer="architecture-conventions",
            category="architecture",
            severity=Severity.MODERATE,
            confidence=0.75,
            path="app/service.py",
            line=8,
            side="right",
            title="Upload constants diverge",
            rationale="Two upload constants express different Word support.",
            suggested_fix="Consolidate the constants or document the split.",
            evidence="RESUME_UPLOAD_POLICY omits application/msword.",
        ),
    ]

    curated, suppressed = curate_findings(findings)

    assert [item.suppression_reason for item in suppressed] == [SuppressionReason.DUPLICATE]
    assert len(curated) == 1
    assert curated[0].side == "RIGHT"
    assert curated[0].source_reviewers == ["architecture-conventions", "logic-regression"]


def test_curate_findings_suppresses_test_only_major_findings() -> None:
    findings = [
        RawFinding(
            reviewer="test-adequacy",
            category="test",
            severity=Severity.MAJOR,
            confidence=0.9,
            path="app/service.py",
            line=22,
            title="No tests for new parser path",
            rationale="The changed parser branch lacks deterministic coverage.",
            suggested_fix="Add a focused parser-path regression test.",
            evidence="The changed line routes to the new parser.",
        )
    ]

    curated, suppressed = curate_findings(findings)

    assert curated == []
    assert [item.suppression_reason for item in suppressed] == [
        SuppressionReason.TEST_ONLY_SEVERITY_GUARD
    ]


def test_curate_findings_suppresses_low_confidence_and_missing_evidence() -> None:
    findings = [
        RawFinding(
            reviewer="logic",
            category="correctness",
            severity=Severity.MODERATE,
            confidence=0.2,
            path="app/service.py",
            line=12,
            title="Weak claim",
            rationale="Maybe broken.",
            suggested_fix="Check it.",
            evidence="app/service.py:12",
        ),
        RawFinding(
            reviewer="security",
            category="security",
            severity=Severity.MODERATE,
            confidence=0.9,
            path="app/service.py",
            line=13,
            title="Missing evidence",
            rationale="This is a risk.",
            suggested_fix="Add validation.",
            evidence="",
        ),
    ]

    curated, suppressed = curate_findings(findings)

    assert curated == []
    assert [item.suppression_reason for item in suppressed] == [
        SuppressionReason.LOW_CONFIDENCE,
        SuppressionReason.MISSING_EVIDENCE,
    ]
    assert suppressed[0].source_reviewer == "logic"
    assert suppressed[1].source_reviewer == "security"


def test_curate_findings_merges_nearby_semantic_duplicates() -> None:
    findings = [
        RawFinding(
            reviewer="logic-regression",
            category="validation",
            severity=Severity.MODERATE,
            confidence=0.85,
            path="app/constants/uploads.py",
            line=8,
            title="ALLOWED_MIME permits application/msword but extraction does not support .doc",
            rationale=(
                "ALLOWED_MIME includes application/msword while RESUME_UPLOAD_POLICY omits .doc "
                "and extraction only supports pdf and docx."
            ),
            suggested_fix="Remove application/msword or add end-to-end .doc support.",
            evidence="ALLOWED_MIME includes application/msword; RESUME_UPLOAD_POLICY omits it.",
        ),
        RawFinding(
            reviewer="security",
            category="validation",
            severity=Severity.MINOR,
            confidence=0.7,
            path="app/constants/uploads.py",
            line=10,
            title="ALLOWED_MIME includes application/msword while public policy is PDF/DOCX only",
            rationale=(
                "application/msword is accepted as MIME-valid while RESUME_UPLOAD_POLICY and "
                "filename gates only advertise pdf and docx."
            ),
            suggested_fix="Keep MIME allowlists aligned with supported extensions.",
            evidence="ALLOWED_MIME application/msword conflicts with RESUME_UPLOAD_POLICY.",
        ),
    ]

    curated, suppressed = curate_findings(findings)

    assert [item.suppression_reason for item in suppressed] == [SuppressionReason.DUPLICATE]
    assert len(curated) == 1
    assert curated[0].line == 8
    assert curated[0].source_reviewers == ["logic-regression", "security"]


def test_curate_findings_keeps_nearby_different_issues_separate() -> None:
    findings = [
        RawFinding(
            reviewer="logic-regression",
            category="validation",
            severity=Severity.MODERATE,
            confidence=0.8,
            path="app/constants/uploads.py",
            line=6,
            title="MAX_PAGES is not enforced for DOCX",
            rationale="Large DOCX files can bypass the PDF page cap.",
            suggested_fix="Add a DOCX size or page-count equivalent.",
            evidence="MAX_PAGES is applied only to PDF validation.",
        ),
        RawFinding(
            reviewer="security",
            category="validation",
            severity=Severity.MODERATE,
            confidence=0.75,
            path="app/constants/uploads.py",
            line=8,
            title="ALLOWED_MIME includes application/msword",
            rationale="application/msword conflicts with PDF/DOCX-only upload policy.",
            suggested_fix="Remove application/msword until .doc is supported end-to-end.",
            evidence="ALLOWED_MIME includes application/msword.",
        ),
    ]

    curated, suppressed = curate_findings(findings)

    assert suppressed == []
    assert len(curated) == 2


def test_curate_findings_suppresses_out_of_diff_findings() -> None:
    findings = [
        RawFinding(
            reviewer="logic",
            category="correctness",
            severity=Severity.MAJOR,
            confidence=0.9,
            path="app/service.py",
            line=12,
            title="Changed-line issue",
            rationale="The changed line dereferences a missing record.",
            suggested_fix="Guard the record.",
            evidence="record.name is on the changed line.",
        ),
        RawFinding(
            reviewer="security",
            category="security",
            severity=Severity.MAJOR,
            confidence=0.9,
            path="app/legacy.py",
            line=99,
            title="Unchanged issue",
            rationale="This is outside the diff.",
            suggested_fix="Fix legacy code.",
            evidence="Not in diff.",
        ),
    ]
    diff_index = DiffIndex.from_text(
        """diff --git a/app/service.py b/app/service.py
--- a/app/service.py
+++ b/app/service.py
@@ -10,0 +11,2 @@
+record = load()
+record.name
"""
    )

    curated, suppressed = curate_findings(findings, diff_index=diff_index)

    assert [item.final_title for item in curated] == ["Changed-line issue"]
    assert len(suppressed) == 1
    assert suppressed[0].final_title == "Unchanged issue"
    assert suppressed[0].suppression_reason == "out_of_diff"


def test_graph_timeout_falls_back_to_git(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "reviewspan.graph.detect_tool",
        lambda name: ToolStatus(name=name, available=True, path=f"/bin/{name}", version="1.0"),
    )

    def fake_runner(*args, **kwargs):
        if "status" in args[0]:
            raise subprocess.TimeoutExpired(args[0], timeout=kwargs.get("timeout"))
        raise AssertionError("unexpected command")

    result = maybe_prepare_graph(tmp_path, use_graph=True, runner=fake_runner)

    assert result == GraphPreparation(
        requested=True,
        used=False,
        reason="code-review-graph timed out",
    )


def test_graph_uses_uvx_fallback_and_captures_impact_context(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "reviewspan.graph.resolve_code_review_graph_command",
        lambda: ["uvx", "--from", "code-review-graph", "code-review-graph"],
    )
    calls: list[list[str]] = []

    def fake_runner(*args, **kwargs):
        command = args[0]
        calls.append(command)
        if "detect-changes" in command:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=(
                    '{"summary":"Analyzed 2 changed file(s): risk 0.80",'
                    '"review_priorities":[{"name":"validate_file","file_path":'
                    '"/repo/app/services/resume/validator.py","line_start":43,'
                    '"line_end":71,"risk_score":0.55}],'
                    '"test_gaps":[{"name":"handle_resume_parse"}]}'
                ),
                stderr="",
            )
        return subprocess.CompletedProcess(command, 0, stdout="ok", stderr="")

    result = maybe_prepare_graph(
        tmp_path,
        use_graph=True,
        baseline="develop",
        runner=fake_runner,
    )

    assert result.used is True
    assert result.context is not None
    assert "Analyzed 2 changed file" in result.context
    assert "validate_file" in result.context
    assert "handle_resume_parse" in result.context
    assert calls[0][:4] == ["uvx", "--from", "code-review-graph", "code-review-graph"]
    assert any("detect-changes" in command for command in calls)
    assert result.graph_impact is not None
    assert result.graph_impact.risk_score == 0.0
    assert "test-adequacy" in result.graph_impact.reviewer_questions


def test_review_local_command_prompts_for_baseline_and_persists_session(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("REVIEWSPAN_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr("reviewspan.cli.prompt_local_baseline", lambda: "HEAD")
    monkeypatch.setattr("reviewspan.cli.validate_local_baseline", lambda repo_root, baseline: None)
    monkeypatch.setattr("reviewspan.cli.confirm_graph_usage", lambda: False)
    monkeypatch.setattr(
        "reviewspan.cli.check_cursor_auth",
        lambda: ToolStatus(name="cursor-auth", available=True, success=True),
    )

    def fake_run_review(**kwargs):
        return ReviewSession(
            id="session-local",
            repo_root=str(tmp_path),
            mode=SessionMode.LOCAL,
            baseline=kwargs["baseline"],
        )

    monkeypatch.setattr("reviewspan.cli.run_review", fake_run_review)

    result = runner.invoke(app, ["review", "local", "--repo-root", str(tmp_path)])

    assert result.exit_code == 0
    assert "session-local" in result.stdout


def test_local_review_alias_runs_nested_review_command(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("REVIEWSPAN_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr("reviewspan.cli.prompt_local_baseline", lambda: "HEAD")
    monkeypatch.setattr("reviewspan.cli.validate_local_baseline", lambda repo_root, baseline: None)
    monkeypatch.setattr("reviewspan.cli.confirm_graph_usage", lambda: False)
    monkeypatch.setattr(
        "reviewspan.cli.check_cursor_auth",
        lambda: ToolStatus(name="cursor-auth", available=True, success=True),
    )
    monkeypatch.setattr(
        "reviewspan.cli.run_review",
        lambda **kwargs: ReviewSession(
            id="session-alias",
            repo_root=str(tmp_path),
            mode=SessionMode.LOCAL,
            baseline=kwargs["baseline"],
        ),
    )

    result = runner.invoke(app, ["local", "review", "--repo-root", str(tmp_path)])

    assert result.exit_code == 0
    assert "Running `reviewspan review local`." in result.stdout
    assert "session-alias" in result.stdout


def test_review_local_prints_findings_summary(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("REVIEWSPAN_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr("reviewspan.cli.prompt_local_baseline", lambda: "HEAD")
    monkeypatch.setattr("reviewspan.cli.validate_local_baseline", lambda repo_root, baseline: None)
    monkeypatch.setattr("reviewspan.cli.confirm_graph_usage", lambda: False)
    monkeypatch.setattr(
        "reviewspan.cli.check_cursor_auth",
        lambda: ToolStatus(name="cursor-auth", available=True, success=True),
    )

    def fake_run_review(**kwargs):
        return ReviewSession(
            id="session-local",
            repo_root=str(tmp_path),
            mode=SessionMode.LOCAL,
            baseline=kwargs["baseline"],
            curated_findings=[
                CuratedFinding(
                    id="finding-1",
                    source_reviewers=["logic-regression"],
                    severity=Severity.MAJOR,
                    path="app/service.py",
                    line=12,
                    final_title="Missing guard",
                    final_body="Guard this code path.",
                    rationale="The changed line dereferences a nullable value.",
                    suggested_fix="Guard before dereference.",
                )
            ],
            graph_requested=True,
            graph_used=True,
            graph_reason="graph updated; impact context captured",
            analyzer_results=[
                AnalyzerResult(
                    name="ruff",
                    command=["ruff", "check", "."],
                    available=True,
                    success=False,
                    output="F401 unused import",
                )
            ],
            suppressed_findings=[
                SuppressedFinding(
                    id="suppressed-1",
                    source_reviewers=["logic-regression"],
                    severity=Severity.MODERATE,
                    path="app/service.py",
                    line=13,
                    final_title="Duplicate guard finding",
                    final_body="Duplicate.",
                    rationale="Duplicate.",
                    suggested_fix="Keep strongest finding.",
                    suppression_reason=SuppressionReason.DUPLICATE,
                    source_stage="dedupe",
                    source_reviewer="logic-regression",
                )
            ],
        )

    monkeypatch.setattr("reviewspan.cli.run_review", fake_run_review)

    result = runner.invoke(app, ["review", "local", "--repo-root", str(tmp_path)])

    assert result.exit_code == 0
    assert "Review Findings" in result.stdout
    assert "Missing guard" in result.stdout
    assert "app/service.py:12" in result.stdout
    assert "Graph Context" in result.stdout
    assert "impact context captured" in result.stdout
    assert "Analyzer Results" in result.stdout
    assert "ruff" in result.stdout
    assert "duplicate" in result.stdout
    assert "SuppressionReason.DUPLICATE" not in result.stdout


def test_review_local_rejects_invalid_baseline_before_review(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("reviewspan.cli.prompt_local_baseline", lambda: "develop")

    def fake_validate(repo_root, baseline):
        raise RuntimeError(f"Invalid baseline '{baseline}' for repo {repo_root}")

    monkeypatch.setattr("reviewspan.cli.validate_local_baseline", fake_validate)
    monkeypatch.setattr(
        "reviewspan.cli.check_cursor_auth",
        lambda: ToolStatus(name="cursor-auth", available=True, success=True),
    )
    monkeypatch.setattr("reviewspan.cli.confirm_graph_usage", lambda: False)

    result = runner.invoke(app, ["review", "local", "--repo-root", str(tmp_path)])

    assert result.exit_code == 1
    assert "Invalid baseline 'develop'" in result.stdout
    assert "Use `--repo-root`" in result.stdout


def test_review_local_requires_working_cursor_auth(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("reviewspan.cli.prompt_local_baseline", lambda: "HEAD")
    monkeypatch.setattr("reviewspan.cli.validate_local_baseline", lambda repo_root, baseline: None)
    monkeypatch.setattr("reviewspan.cli.confirm_graph_usage", lambda: False)
    monkeypatch.setattr(
        "reviewspan.cli.check_cursor_auth",
        lambda: ToolStatus(
            name="cursor-auth",
            available=True,
            success=False,
            details="ERROR: SecItemCopyMatching failed -50",
        ),
    )

    result = runner.invoke(app, ["review", "local", "--repo-root", str(tmp_path)])

    assert result.exit_code == 1
    assert "Cursor Agent authentication is required" in result.stdout
    assert "SecItemCopyMatching" in result.stdout


def test_review_pr_requires_valid_gh_auth(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "reviewspan.cli.check_gh_auth",
        lambda: ToolStatus(name="gh-auth", available=True, success=False, details="bad auth"),
    )

    result = runner.invoke(app, ["review", "pr", "123", "--repo-root", str(tmp_path)])

    assert result.exit_code == 1
    assert "bad auth" in result.stdout


def test_run_review_emits_minimal_progress(monkeypatch, tmp_path: Path) -> None:
    messages = []
    monkeypatch.setattr(
        "reviewspan.review.maybe_prepare_graph",
        lambda repo_root, use_graph, baseline: GraphPreparation(
            requested=use_graph,
            used=False,
            reason="not installed",
        ),
    )
    monkeypatch.setattr("reviewspan.review.discover_analyzers", lambda repo_root: [])
    monkeypatch.setattr(
        "reviewspan.review.run_analyzers",
        lambda repo_root, analyzers, **kwargs: [],
    )
    monkeypatch.setattr(
        "reviewspan.review.run_specialist_reviews",
        lambda repo_root, baseline, pr_ref, diff_index, graph_context, progress: [],
    )

    session = run_review(
        repo_root=tmp_path,
        mode=SessionMode.LOCAL,
        baseline="develop",
        use_graph=True,
        progress=messages.append,
        diff_index=DiffIndex(),
    )

    assert session.baseline == "develop"
    assert messages == [
        "Building diff index",
        "Preparing graph context",
        "Running analyzers",
        "Running Cursor specialist reviewers",
        "Curating findings",
        "Saving session",
    ]


def test_run_review_forwards_cursor_role_progress(monkeypatch, tmp_path: Path) -> None:
    messages = []
    monkeypatch.setattr(
        "reviewspan.review.maybe_prepare_graph",
        lambda repo_root, use_graph, baseline: GraphPreparation(
            requested=use_graph,
            used=False,
            reason="not installed",
        ),
    )
    monkeypatch.setattr("reviewspan.review.discover_analyzers", lambda repo_root: [])
    monkeypatch.setattr(
        "reviewspan.review.run_analyzers",
        lambda repo_root, analyzers, **kwargs: [],
    )

    def fake_specialists(repo_root, baseline, pr_ref, diff_index, graph_context, progress):
        progress("cursor:logic-regression:running")
        progress("cursor:logic-regression:done")
        return []

    monkeypatch.setattr("reviewspan.review.run_specialist_reviews", fake_specialists)

    run_review(
        repo_root=tmp_path,
        mode=SessionMode.LOCAL,
        baseline="develop",
        progress=messages.append,
        diff_index=DiffIndex(),
    )

    assert "cursor:logic-regression:running" in messages
    assert "cursor:logic-regression:done" in messages


def test_run_review_marks_completed_with_warnings_for_reviewer_failure(
    monkeypatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        "reviewspan.review.maybe_prepare_graph",
        lambda repo_root, use_graph, baseline: GraphPreparation(
            requested=use_graph,
            used=False,
            reason="not installed",
        ),
    )
    monkeypatch.setattr("reviewspan.review.discover_analyzers", lambda repo_root: [])
    monkeypatch.setattr(
        "reviewspan.review.run_analyzers",
        lambda repo_root, analyzers, **kwargs: [],
    )

    def fake_specialists(repo_root, baseline, pr_ref, diff_index, graph_context, progress):
        from reviewspan.models import SpecialistReviewResult

        return SpecialistReviewResult(
            reviewer_failures=[
                ReviewerFailure(
                    reviewer="security",
                    reason="non_json_output",
                    details="not json",
                )
            ]
        )

    monkeypatch.setattr("reviewspan.review.run_specialist_reviews", fake_specialists)

    session = run_review(
        repo_root=tmp_path,
        mode=SessionMode.LOCAL,
        baseline="develop",
        diff_index=DiffIndex(),
    )

    assert session.status == SessionStatus.COMPLETED_WITH_WARNINGS
    assert len(session.reviewer_failures) == 1


def test_run_review_marks_failed_when_all_reviewers_fail(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "reviewspan.review.maybe_prepare_graph",
        lambda repo_root, use_graph, baseline: GraphPreparation(
            requested=use_graph,
            used=False,
            reason="not installed",
        ),
    )
    monkeypatch.setattr("reviewspan.review.discover_analyzers", lambda repo_root: [])
    monkeypatch.setattr(
        "reviewspan.review.run_analyzers",
        lambda repo_root, analyzers, **kwargs: [],
    )

    def fake_specialists(repo_root, baseline, pr_ref, diff_index, graph_context, progress):
        from reviewspan.models import SpecialistReviewResult

        return SpecialistReviewResult(
            reviewer_failures=[
                ReviewerFailure(reviewer=role, reason="non_json_output", details="not json")
                for role in (
                    "logic-regression",
                    "security",
                    "architecture-conventions",
                    "test-adequacy",
                )
            ]
        )

    monkeypatch.setattr("reviewspan.review.run_specialist_reviews", fake_specialists)

    session = run_review(
        repo_root=tmp_path,
        mode=SessionMode.LOCAL,
        baseline="develop",
        diff_index=DiffIndex(),
    )

    assert session.status == SessionStatus.FAILED
    assert len(session.reviewer_failures) == 4
