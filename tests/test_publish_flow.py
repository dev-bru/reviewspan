from __future__ import annotations

import json
from pathlib import Path
from subprocess import CompletedProcess

from typer.testing import CliRunner

from reviewspan.cli import app
from reviewspan.github import build_review_payload, preview_review, publish_review
from reviewspan.models import (
    CuratedFinding,
    FindingStatus,
    PublishState,
    ReviewSession,
    SessionMode,
    Severity,
)
from reviewspan.storage import SessionStore

runner = CliRunner()


def make_session() -> ReviewSession:
    return ReviewSession(
        id="session-pr",
        repo_root="/repo",
        mode=SessionMode.PR,
        pr_ref="123",
        curated_findings=[
            CuratedFinding(
                id="finding-1",
                source_reviewers=["logic"],
                severity=Severity.MAJOR,
                path="app/service.py",
                line=12,
                final_title="Missing guard",
                final_body="This dereferences a nullable value. Suggested fix: guard before use.",
                rationale="This dereferences a nullable value.",
                suggested_fix="Guard before use.",
            ),
            CuratedFinding(
                id="finding-2",
                source_reviewers=["security"],
                severity=Severity.MINOR,
                path="app/other.py",
                line=99,
                final_title="Unused path",
                final_body="This path is not exercised. Suggested fix: remove or test it.",
                rationale="This path is not exercised.",
                suggested_fix="Remove or test it.",
            ),
        ],
    )


def test_build_review_payload_includes_only_approved_and_mapped_findings() -> None:
    session = make_session()
    session.curated_findings[0].status = FindingStatus.APPROVED
    session.curated_findings[1].status = FindingStatus.APPROVED

    payload, unresolved = build_review_payload(
        session,
        diff_map={"app/service.py": {12}},
        summary_body="Reviewspan found 1 approved issue.",
    )

    assert payload["event"] == "COMMENT"
    assert len(payload["comments"]) == 1
    assert payload["comments"][0]["path"] == "app/service.py"
    assert unresolved == ["finding-2"]


def test_review_payload_applies_friendly_comment_persona() -> None:
    session = make_session()
    session.curated_findings[0].status = FindingStatus.APPROVED

    payload, unresolved = build_review_payload(
        session,
        diff_map={"app/service.py": {12}},
        summary_body="Reviewspan found 1 approved issue.",
        persona="friendly",
    )

    assert unresolved == []
    assert "Suggestion:" in payload["comments"][0]["body"]
    assert "Why this matters:" in payload["comments"][0]["body"]


def test_review_payload_applies_caveman_comment_persona() -> None:
    session = make_session()
    session.curated_findings[0].status = FindingStatus.APPROVED

    payload, unresolved = build_review_payload(
        session,
        diff_map={"app/service.py": {12}},
        summary_body="Reviewspan found 1 approved issue.",
        persona="caveman",
    )

    assert unresolved == []
    assert "fix:" in payload["comments"][0]["body"]
    assert "Why this matters:" not in payload["comments"][0]["body"]


def test_review_payload_preserves_finding_diff_side() -> None:
    session = make_session()
    session.curated_findings[0].status = FindingStatus.APPROVED
    session.curated_findings[0].side = "LEFT"

    payload, unresolved = build_review_payload(
        session,
        diff_map={"app/service.py": {"RIGHT": set(), "LEFT": {12}}},
        summary_body="Reviewspan found 1 approved issue.",
    )

    assert unresolved == []
    assert payload["comments"][0]["side"] == "LEFT"


def test_review_payload_marks_invalid_publish_coordinates_unresolved() -> None:
    session = make_session()
    session.curated_findings[0].status = FindingStatus.APPROVED
    session.curated_findings[0].side = "INVALID"

    payload, unresolved = build_review_payload(
        session,
        diff_map={"app/service.py": {"RIGHT": {12}, "LEFT": set()}},
        summary_body="Reviewspan found 1 approved issue.",
    )

    assert payload["comments"] == []
    assert unresolved == ["finding-1"]


def test_preview_review_builds_payload_without_mutating_session() -> None:
    session = make_session()
    session.curated_findings[0].status = FindingStatus.APPROVED

    def fake_runner(*args, **kwargs):
        return CompletedProcess(
            args[0],
            0,
            stdout=json.dumps(
                [{"filename": "app/service.py", "patch": "@@ -10,0 +11,2 @@\n+line1\n+line2"}]
            ),
            stderr="",
        )

    payload, unresolved = preview_review(session, repo="octo/reviewspan", runner=fake_runner)

    assert len(payload["comments"]) == 1
    assert unresolved == []
    assert session.curated_findings[0].status == FindingStatus.APPROVED


def test_publish_review_updates_session_state_for_published_and_unresolved_findings() -> None:
    session = make_session()
    session.curated_findings[0].status = FindingStatus.APPROVED
    session.curated_findings[1].status = FindingStatus.APPROVED

    calls: list[list[str]] = []

    def fake_runner(*args, **kwargs):
        calls.append(args[0])
        if args[0][:4] == ["gh", "api", "repos/octo/reviewspan/pulls/123/files"]:
            return CompletedProcess(
                args[0],
                0,
                stdout=json.dumps(
                    [{"filename": "app/service.py", "patch": "@@ -10,0 +11,2 @@\n+line1\n+line2"}]
                ),
                stderr="",
            )
        return CompletedProcess(args[0], 0, stdout=json.dumps({"id": 1}), stderr="")

    updated = publish_review(
        session,
        repo="octo/reviewspan",
        runner=fake_runner,
    )

    assert len(calls) == 2
    assert updated.publish_state == PublishState.PUBLISHED
    assert updated.curated_findings[0].status == FindingStatus.PUBLISHED
    assert updated.curated_findings[1].status == FindingStatus.UNRESOLVED


def test_triage_command_can_approve_all_findings(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("REVIEWSPAN_CACHE_DIR", str(tmp_path))
    store = SessionStore(root=tmp_path / "sessions")
    store.save(make_session())
    monkeypatch.setattr("reviewspan.cli.choose_finding_action", lambda finding: "approve")

    result = runner.invoke(app, ["triage", "session-pr"])
    updated = store.load("session-pr")

    assert result.exit_code == 0
    assert updated is not None
    assert updated.publish_state == PublishState.READY
    assert all(item.status == FindingStatus.APPROVED for item in updated.curated_findings)


def test_publish_command_dry_run_prints_payload_without_mutating_session(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("REVIEWSPAN_CACHE_DIR", str(tmp_path))
    store = SessionStore(root=tmp_path / "sessions")
    session = make_session()
    session.curated_findings[0].status = FindingStatus.APPROVED
    store.save(session)
    monkeypatch.setattr("reviewspan.cli.infer_github_repo", lambda repo_root: "octo/reviewspan")
    monkeypatch.setattr(
        "reviewspan.cli.preview_review",
        lambda session, repo, persona: ({"event": "COMMENT", "comments": []}, []),
    )

    result = runner.invoke(app, ["publish", "session-pr", "--dry-run"])
    updated = store.load("session-pr")

    assert result.exit_code == 0
    assert '"payload"' in result.stdout
    assert updated is not None
    assert updated.curated_findings[0].status == FindingStatus.APPROVED
