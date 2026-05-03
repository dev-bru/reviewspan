"""Review orchestration primitives."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable
from uuid import uuid4

from reviewspan.analyzers import run_analyzers
from reviewspan.config import load_config
from reviewspan.cursor_runner import run_specialist_reviews
from reviewspan.diff_index import DiffIndex, build_diff_index, build_pr_diff_index
from reviewspan.graph import maybe_prepare_graph
from reviewspan.models import (
    CuratedFinding,
    JudgedFinding,
    RawFinding,
    ReviewSession,
    RunTraceEvent,
    SessionMode,
    SessionStatus,
    Severity,
    SpecialistReviewResult,
    SuppressedFinding,
    SuppressionReason,
    new_review_run_id,
)
from reviewspan.storage import SessionStore
from reviewspan.tools import AnalyzerSpec, discover_analyzers


def severity_rank(severity: Severity) -> int:
    """Map severities to a descending priority rank."""
    return {
        Severity.MAJOR: 4,
        Severity.MODERATE: 3,
        Severity.MINOR: 2,
        Severity.NITPICK: 1,
    }[severity]


def curate_findings(
    findings: list[RawFinding],
    diff_index: DiffIndex | None = None,
    min_confidence: float = 0.5,
) -> tuple[list[CuratedFinding], list[SuppressedFinding]]:
    """Merge duplicate findings and normalize them into publishable comments."""
    gated_findings, suppressed = gate_raw_findings(
        findings,
        diff_index=diff_index,
        min_confidence=min_confidence,
    )
    groups = cluster_findings(gated_findings)

    curated: list[CuratedFinding] = []
    for group in groups:
        best = max(group, key=lambda item: (severity_rank(item.severity), item.confidence))
        path = best.path
        line = best.line
        side = normalize_side(best.side)
        reviewers = sorted({item.reviewer for item in group})
        body = f"{best.rationale} Suggested fix: {best.suggested_fix}"
        item = CuratedFinding(
            id=f"finding-{uuid4().hex[:12]}",
            source_reviewers=reviewers,
            severity=normalize_curated_severity(best.severity, reviewers),
            path=path,
            line=line,
            side=side,
            final_title=best.title,
            final_body=body,
            rationale=best.rationale,
            suggested_fix=best.suggested_fix,
        )
        if diff_index is not None and not diff_index.is_changed_line(path, line, side):
            suppressed.append(
                suppress_raw_finding(
                    best,
                    SuppressionReason.OUT_OF_DIFF,
                    source_stage="deterministic_gate",
                )
            )
        else:
            curated.append(item)
            for duplicate in group:
                if duplicate is best:
                    continue
                suppressed.append(
                    suppress_raw_finding(
                        duplicate,
                        SuppressionReason.DUPLICATE,
                        source_stage="dedupe",
                    )
                )
    return (
        sorted(curated, key=lambda item: (item.path, item.line, -severity_rank(item.severity))),
        sorted(suppressed, key=lambda item: (item.path, item.line, item.final_title)),
    )


def gate_raw_findings(
    findings: list[RawFinding],
    diff_index: DiffIndex | None,
    min_confidence: float,
) -> tuple[list[RawFinding], list[SuppressedFinding]]:
    """Apply deterministic gates before curation."""
    accepted: list[RawFinding] = []
    suppressed: list[SuppressedFinding] = []
    for finding in findings:
        side = normalize_side(finding.side)
        if not finding.path or finding.line <= 0:
            suppressed.append(suppress_raw_finding(finding, SuppressionReason.INVALID_LOCATION))
        elif diff_index is not None and not diff_index.is_changed_line(
            finding.path, finding.line, side
        ):
            suppressed.append(suppress_raw_finding(finding, SuppressionReason.OUT_OF_DIFF))
        elif finding.confidence < min_confidence:
            suppressed.append(suppress_raw_finding(finding, SuppressionReason.LOW_CONFIDENCE))
        elif not finding.evidence.strip():
            suppressed.append(suppress_raw_finding(finding, SuppressionReason.MISSING_EVIDENCE))
        elif not finding.rationale.strip():
            suppressed.append(suppress_raw_finding(finding, SuppressionReason.MISSING_RATIONALE))
        elif is_test_only_major(finding):
            suppressed.append(
                suppress_raw_finding(finding, SuppressionReason.TEST_ONLY_SEVERITY_GUARD)
            )
        else:
            accepted.append(finding)
    return accepted, suppressed


def suppress_raw_finding(
    finding: RawFinding,
    reason: SuppressionReason,
    source_stage: str = "deterministic_gate",
) -> SuppressedFinding:
    """Convert a raw finding into a suppressed finding artifact."""
    return SuppressedFinding(
        id=f"suppressed-{uuid4().hex[:12]}",
        source_reviewers=[finding.reviewer],
        severity=normalize_curated_severity(finding.severity, [finding.reviewer]),
        path=finding.path,
        line=finding.line,
        side=normalize_side(finding.side),
        final_title=finding.title,
        final_body=f"{finding.rationale} Suggested fix: {finding.suggested_fix}",
        rationale=finding.rationale,
        suggested_fix=finding.suggested_fix,
        suppression_reason=reason,
        source_stage=source_stage,
        source_reviewer=finding.reviewer,
    )


def cluster_findings(findings: list[RawFinding]) -> list[list[RawFinding]]:
    """Cluster exact and nearby semantic duplicates into publishable groups."""
    groups: list[list[RawFinding]] = []
    for finding in findings:
        for group in groups:
            if should_merge_findings(group[0], finding):
                group.append(finding)
                break
        else:
            groups.append([finding])
    return groups


def should_merge_findings(left: RawFinding, right: RawFinding) -> bool:
    """Return whether two raw findings describe the same publishable issue."""
    if left.path != right.path:
        return False
    if normalize_side(left.side) != normalize_side(right.side):
        return False
    if left.line == right.line:
        return True
    if abs(left.line - right.line) > 3:
        return False
    return token_similarity(finding_text(left), finding_text(right)) >= 0.25


def finding_text(finding: RawFinding) -> str:
    return " ".join([finding.title, finding.rationale, finding.evidence])


def token_similarity(left: str, right: str) -> float:
    left_tokens = significant_tokens(left)
    right_tokens = significant_tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def significant_tokens(text: str) -> set[str]:
    stop_words = {
        "and",
        "are",
        "but",
        "for",
        "from",
        "into",
        "not",
        "only",
        "that",
        "the",
        "this",
        "while",
        "with",
    }
    return {
        token
        for token in re.findall(r"[a-zA-Z0-9_.-]{3,}", text.lower())
        if token not in stop_words
    }


def normalize_side(value: str) -> str:
    """Normalize reviewer-provided GitHub diff sides."""
    side = str(value or "RIGHT").strip().upper()
    return side if side in {"RIGHT", "LEFT"} else "RIGHT"


def normalize_curated_severity(severity: Severity, reviewers: list[str]) -> Severity:
    """Apply judge-side severity guardrails after specialist review."""
    if reviewers == ["test-adequacy"] and severity == Severity.MAJOR:
        return Severity.MINOR
    return severity


def is_test_only_major(finding: RawFinding) -> bool:
    """Suppress standalone missing-test claims that overstate severity."""
    if finding.reviewer != "test-adequacy" or finding.severity != Severity.MAJOR:
        return False
    text = " ".join([finding.title, finding.rationale, finding.evidence]).lower()
    test_only_markers = (
        "missing test",
        "missing coverage",
        "no test",
        "no coverage",
        "lacks coverage",
        "untested",
    )
    impact_markers = (
        "data loss",
        "security",
        "auth",
        "permission",
        "production",
        "crash",
        "corruption",
        "exploit",
    )
    return any(marker in text for marker in test_only_markers) and not any(
        marker in text for marker in impact_markers
    )


def resolve_gate_min_confidence(mode: str, configured: float) -> float:
    """Apply strictness mode without weakening an explicit stricter threshold."""
    mode_thresholds = {
        "strict": 0.75,
        "balanced": 0.65,
        "exploratory": 0.5,
    }
    mode_threshold = mode_thresholds.get(mode, 0.75)
    if configured == 0.75:
        return mode_threshold
    return configured


def run_review(
    *,
    repo_root: Path,
    mode: SessionMode,
    baseline: str | None = None,
    pr_ref: str | None = None,
    use_graph: bool = False,
    store: SessionStore | None = None,
    progress: Callable[[str], None] | None = None,
    diff_index: DiffIndex | None = None,
) -> ReviewSession:
    """Create and persist a new review session."""
    emit = progress or (lambda _message: None)
    runtrace: list[RunTraceEvent] = []
    review_run_id = new_review_run_id()

    def trace(event: str, stage: str | None = None, details: str = "") -> None:
        if review_run_id is None:
            return
        runtrace.append(
            RunTraceEvent(
                review_run_id=review_run_id,
                event=event,
                stage=stage,
                details=details,
            )
        )

    config = load_config(repo_root)
    emit("Building diff index")
    trace("stage_started", "diff_index")
    active_diff_index = diff_index
    if active_diff_index is None:
        if baseline:
            active_diff_index = build_diff_index(repo_root, baseline)
        elif pr_ref:
            active_diff_index = build_pr_diff_index(repo_root, pr_ref)
        else:
            active_diff_index = DiffIndex()
    trace("stage_succeeded", "diff_index")
    emit("Preparing graph context")
    trace("stage_started", "graph")
    graph_state = maybe_prepare_graph(repo_root, use_graph=use_graph, baseline=baseline)
    if graph_state.graph_impact is not None:
        graph_state.graph_impact.review_run_id = review_run_id
    trace("stage_succeeded", "graph", graph_state.reason)
    emit("Running analyzers")
    trace("stage_started", "analyzers")
    analyzers: list[AnalyzerSpec] = discover_analyzers(repo_root)
    analyzer_results = run_analyzers(repo_root, analyzers, diff_index=active_diff_index)
    trace("stage_succeeded", "analyzers")
    emit("Running Cursor specialist reviewers")
    trace("stage_started", "cursor_reviewers")
    specialist_result = run_specialist_reviews(
        repo_root,
        baseline=baseline,
        pr_ref=pr_ref,
        diff_index=active_diff_index,
        graph_context=graph_state.context,
        progress=emit,
    )
    if isinstance(specialist_result, list):
        specialist_result = SpecialistReviewResult(findings=specialist_result)
    trace("stage_succeeded", "cursor_reviewers")
    emit("Curating findings")
    trace("stage_started", "curation")
    curated, suppressed = curate_findings(
        specialist_result.findings,
        diff_index=active_diff_index,
        min_confidence=resolve_gate_min_confidence(
            config.review_gates_mode,
            config.review_gates_min_confidence,
        ),
    )
    suppressed = [*specialist_result.suppressed_findings, *suppressed]
    judged = [
        JudgedFinding(
            finding_id=item.id,
            publishable=False,
            suppression_reason=item.suppression_reason,
            judge_rationale=f"Suppressed by {item.source_stage}",
        )
        for item in suppressed
    ]
    trace("stage_succeeded", "curation")
    emit("Saving session")
    reviewer_failures = specialist_result.reviewer_failures
    reviewer_count = 5 if pr_ref else 4
    if reviewer_failures and len(reviewer_failures) >= reviewer_count and not curated:
        status = SessionStatus.FAILED
    elif reviewer_failures:
        status = SessionStatus.COMPLETED_WITH_WARNINGS
    else:
        status = SessionStatus.COMPLETED
    session = ReviewSession(
        id=f"session-{uuid4().hex[:12]}",
        review_run_id=review_run_id,
        repo_root=str(repo_root),
        mode=mode,
        status=status,
        baseline=baseline,
        pr_ref=pr_ref,
        graph_requested=use_graph,
        graph_used=graph_state.used,
        graph_reason=graph_state.reason,
        graph_context=graph_state.context,
        graph_impact=graph_state.graph_impact,
        analyzer_results=analyzer_results,
        raw_findings=specialist_result.findings,
        curated_findings=curated,
        suppressed_findings=suppressed,
        judged_findings=judged,
        reviewer_failures=reviewer_failures,
    )
    if session.graph_impact is not None:
        session.graph_impact.review_run_id = session.review_run_id
        session.graph_impact.session_id = session.id
    for item in runtrace:
        item.review_run_id = session.review_run_id
        item.session_id = session.id
    session.runtrace = [
        *runtrace,
        RunTraceEvent(
            review_run_id=session.review_run_id,
            session_id=session.id,
            event="session_saved",
            stage="storage",
        ),
    ]

    active_store = store or SessionStore()
    active_store.save(session)
    return session
