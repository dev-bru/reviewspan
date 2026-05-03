from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from reviewspan.models import (
    PublishState,
    ReviewSession,
    RunTraceEvent,
    SessionMode,
    Severity,
    SuppressedFinding,
)
from reviewspan.storage import SessionStore


def test_session_round_trip(tmp_path: Path) -> None:
    store = SessionStore(root=tmp_path)
    session = ReviewSession(
        id="session-1",
        repo_root="/repo",
        mode=SessionMode.LOCAL,
        baseline="HEAD",
    )

    store.save(session)
    loaded = store.load("session-1")

    assert loaded is not None
    assert loaded.model_dump(mode="json") == session.model_dump(mode="json")


def test_session_store_writes_suppressed_findings_report(tmp_path: Path) -> None:
    store = SessionStore(root=tmp_path)
    session = ReviewSession(
        id="session-suppressed",
        repo_root="/repo",
        mode=SessionMode.LOCAL,
        baseline="main",
        suppressed_findings=[
            SuppressedFinding(
                id="finding-suppressed",
                source_reviewers=["security"],
                severity=Severity.MAJOR,
                path="app/legacy.py",
                line=99,
                final_title="Legacy issue",
                final_body="Out of diff.",
                rationale="Out of diff.",
                suggested_fix="Fix later.",
                suppression_reason="out_of_diff",
                source_stage="cursor_specialist",
                source_reviewer="security",
            )
        ],
    )

    store.save(session)

    suppressed = tmp_path / "session-suppressed.suppressed.json"
    assert suppressed.exists()
    assert "out_of_diff" in suppressed.read_text(encoding="utf-8")


def test_session_store_writes_reliability_artifacts(tmp_path: Path) -> None:
    store = SessionStore(root=tmp_path)
    session = ReviewSession(
        id="session-artifacts",
        repo_root="/repo",
        mode=SessionMode.LOCAL,
        baseline="main",
        runtrace=[
            RunTraceEvent(
                review_run_id="run-1",
                session_id="session-artifacts",
                event="stage_started",
                stage="diff_index",
            )
        ],
    )

    store.save(session)

    expected = [
        "session-artifacts.json",
        "session-artifacts.md",
        "session-artifacts.raw-findings.json",
        "session-artifacts.curated-findings.json",
        "session-artifacts.suppressed-findings.json",
        "session-artifacts.reviewer-failures.json",
        "session-artifacts.analyzer-evidence.json",
        "session-artifacts.graph-impact.json",
        "session-artifacts.runtrace.ndjson",
    ]
    for name in expected:
        assert (tmp_path / name).exists(), name

    raw = (tmp_path / "session-artifacts.raw-findings.json").read_text(encoding="utf-8")
    assert '"schema_version": "reviewspan.v1"' in raw
    assert f'"review_run_id": "{session.review_run_id}"' in raw


def test_cleanup_removes_published_sessions_after_completed_ttl(tmp_path: Path) -> None:
    now = datetime(2026, 5, 2, 10, 0, tzinfo=timezone.utc)
    store = SessionStore(
        root=tmp_path,
        now_fn=lambda: now,
        completed_ttl=timedelta(hours=24),
        abandoned_ttl=timedelta(days=7),
    )
    expired = ReviewSession(
        id="published-old",
        repo_root="/repo",
        mode=SessionMode.PR,
        pr_ref="123",
        publish_state=PublishState.PUBLISHED,
        created_at=now - timedelta(days=2),
        updated_at=now - timedelta(days=2),
    )
    store.save(expired)

    removed = store.cleanup()

    assert removed == ["published-old"]
    assert store.load("published-old") is None


def test_cleanup_removes_abandoned_sessions_after_abandoned_ttl(tmp_path: Path) -> None:
    now = datetime(2026, 5, 2, 10, 0, tzinfo=timezone.utc)
    store = SessionStore(
        root=tmp_path,
        now_fn=lambda: now,
        completed_ttl=timedelta(hours=24),
        abandoned_ttl=timedelta(days=7),
    )
    expired = ReviewSession(
        id="stale-local",
        repo_root="/repo",
        mode=SessionMode.LOCAL,
        baseline="HEAD",
        created_at=now - timedelta(days=8),
        updated_at=now - timedelta(days=8),
    )
    store.save(expired)

    removed = store.cleanup()

    assert removed == ["stale-local"]
    assert store.load("stale-local") is None


def test_cleanup_keeps_recent_sessions(tmp_path: Path) -> None:
    now = datetime(2026, 5, 2, 10, 0, tzinfo=timezone.utc)
    store = SessionStore(
        root=tmp_path,
        now_fn=lambda: now,
        completed_ttl=timedelta(hours=24),
        abandoned_ttl=timedelta(days=7),
    )
    session = ReviewSession(
        id="recent-local",
        repo_root="/repo",
        mode=SessionMode.LOCAL,
        baseline="HEAD",
        created_at=now - timedelta(hours=1),
        updated_at=now - timedelta(hours=1),
    )
    store.save(session)

    removed = store.cleanup()

    assert removed == []
    assert store.load("recent-local") is not None
