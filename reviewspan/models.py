"""Data models for Reviewspan."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, Field

SCHEMA_VERSION = "reviewspan.v1"


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def new_review_run_id() -> str:
    """Return a stable id shared by all artifacts for a review run."""
    timestamp = utc_now().strftime("%Y-%m-%dT%H-%M-%SZ")
    return f"{timestamp}_{uuid4().hex[:6]}"


class SessionMode(str, Enum):
    """Supported review session modes."""

    LOCAL = "local"
    PR = "pr"


class Severity(str, Enum):
    """Supported review severities."""

    MAJOR = "Major"
    MODERATE = "Moderate"
    MINOR = "Minor"
    NITPICK = "Nitpick"


class FindingStatus(str, Enum):
    """Finding lifecycle states."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISHED = "published"
    UNRESOLVED = "unresolved"


class PublishState(str, Enum):
    """Publish lifecycle states."""

    NOT_READY = "not_ready"
    READY = "ready"
    PUBLISHED = "published"


class SessionStatus(str, Enum):
    """Review execution status."""

    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"


class SuppressionReason(str, Enum):
    """Finding-level suppression reasons."""

    OUT_OF_DIFF = "out_of_diff"
    INVALID_LOCATION = "invalid_location"
    DUPLICATE = "duplicate"
    LOW_CONFIDENCE = "low_confidence"
    MISSING_EVIDENCE = "missing_evidence"
    MISSING_RATIONALE = "missing_rationale"
    SEVERITY_OVERSTATED = "severity_overstated"
    MALFORMED_FINDING = "malformed_finding"
    TEST_ONLY_SEVERITY_GUARD = "test_only_severity_guard"


class ReviewerFailureReason(str, Enum):
    """Reviewer/tool-level failure reasons."""

    NON_JSON_OUTPUT = "non_json_output"
    TRUNCATED_OUTPUT = "truncated_output"
    CURSOR_AGENT_FAILED = "cursor_agent_failed"
    TIMEOUT = "timeout"
    SCHEMA_UNRECOVERABLE = "schema_unrecoverable"
    EMPTY_RESULT = "empty_result"


class AnalyzerResult(BaseModel):
    """Structured output for a deterministic analyzer run."""

    name: str
    command: list[str]
    available: bool
    success: bool
    timed_out: bool = False
    issue_count: int | None = None
    changed_file_issue_count: int | None = None
    changed_line_issue_count: int | None = None
    output: str = ""


class AnalyzerEvidence(BaseModel):
    """Persisted analyzer evidence artifact."""

    schema_version: str = SCHEMA_VERSION
    review_run_id: str
    session_id: str
    results: list[AnalyzerResult] = Field(default_factory=list)


class ReviewerFailure(BaseModel):
    """A reviewer/tool failure that did not necessarily fail the full session."""

    schema_version: str = SCHEMA_VERSION
    reviewer: str
    reason: str
    details: str = ""


class RawFinding(BaseModel):
    """A finding produced by a specialist reviewer."""

    reviewer: str
    category: str
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    path: str
    line: int
    side: str = "RIGHT"
    title: str
    rationale: str
    suggested_fix: str
    evidence: str
    status: FindingStatus = FindingStatus.PENDING


class RawReviewerResult(BaseModel):
    """Normalized result from a single Cursor reviewer."""

    schema_version: str = "reviewspan.findings.v1"
    reviewer: str
    findings: list[RawFinding] = Field(default_factory=list)
    suppressed_findings: list["SuppressedFinding"] = Field(default_factory=list)


class SpecialistReviewResult(BaseModel):
    """Aggregated specialist review output."""

    schema_version: str = SCHEMA_VERSION
    findings: list[RawFinding] = Field(default_factory=list)
    suppressed_findings: list["SuppressedFinding"] = Field(default_factory=list)
    reviewer_failures: list[ReviewerFailure] = Field(default_factory=list)

    @property
    def failures(self) -> list[ReviewerFailure]:
        return self.reviewer_failures

    def __len__(self) -> int:
        return len(self.findings)

    def __iter__(self):
        return iter(self.findings)

    def __getitem__(self, index: int) -> RawFinding:
        return self.findings[index]


class CuratedFinding(BaseModel):
    """A finding curated by the judge pass."""

    id: str
    source_reviewers: list[str]
    severity: Severity
    path: str
    line: int
    side: str = "RIGHT"
    final_title: str
    final_body: str
    rationale: str
    suggested_fix: str
    suppression_reason: str | None = None
    status: FindingStatus = FindingStatus.PENDING


class SuppressedFinding(CuratedFinding):
    """A candidate finding suppressed before triage/publish."""

    source_stage: str = "cursor_specialist"
    source_reviewer: str = ""
    suppression_reason: SuppressionReason | str


class JudgedFinding(BaseModel):
    """Deterministic judge decision for a raw finding."""

    schema_version: str = SCHEMA_VERSION
    finding_id: str
    publishable: bool
    suppression_reason: SuppressionReason | str | None = None
    judge_rationale: str = ""


class GraphSymbol(BaseModel):
    """Compact graph symbol metadata."""

    name: str
    path: str = ""
    line_start: int | None = None
    line_end: int | None = None
    risk_score: float | None = None


class GraphImpact(BaseModel):
    """Structured code-review-graph impact context."""

    schema_version: str = SCHEMA_VERSION
    review_run_id: str = ""
    session_id: str = ""
    summary: str = ""
    risk_score: float = 0.0
    changed_symbols: list[GraphSymbol] = Field(default_factory=list)
    high_risk_symbols: list[GraphSymbol] = Field(default_factory=list)
    untested_changed_symbols: list[GraphSymbol] = Field(default_factory=list)
    risk_reasons: list[str] = Field(default_factory=list)
    reviewer_questions: dict[str, list[str]] = Field(default_factory=dict)


class RunTraceEvent(BaseModel):
    """A single audit event emitted during review execution."""

    schema_version: str = SCHEMA_VERSION
    review_run_id: str
    session_id: str = ""
    event: str
    stage: str | None = None
    tool: str | None = None
    reviewer: str | None = None
    details: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class ReviewSession(BaseModel):
    """Top-level persisted session model."""

    schema_version: str = SCHEMA_VERSION
    review_run_id: str = Field(default_factory=new_review_run_id)
    id: str
    repo_root: str
    mode: SessionMode
    status: SessionStatus = SessionStatus.COMPLETED
    baseline: str | None = None
    pr_ref: str | None = None
    graph_requested: bool = False
    graph_used: bool = False
    graph_reason: str = ""
    graph_context: str = ""
    graph_impact: GraphImpact | None = None
    analyzer_results: list[AnalyzerResult] = Field(default_factory=list)
    raw_findings: list[RawFinding] = Field(default_factory=list)
    curated_findings: list[CuratedFinding] = Field(default_factory=list)
    suppressed_findings: list[SuppressedFinding] = Field(default_factory=list)
    judged_findings: list[JudgedFinding] = Field(default_factory=list)
    reviewer_failures: list[ReviewerFailure] = Field(default_factory=list)
    runtrace: list[RunTraceEvent] = Field(default_factory=list)
    triage_decisions: dict[str, str] = Field(default_factory=dict)
    publish_state: PublishState = PublishState.NOT_READY
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
