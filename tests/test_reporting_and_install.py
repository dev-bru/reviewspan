from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from reviewspan.cli import app
from reviewspan.models import (
    CuratedFinding,
    ReviewSession,
    SessionMode,
    Severity,
    SuppressedFinding,
)
from reviewspan.storage import SessionStore

runner = CliRunner()


def test_session_store_writes_markdown_report(tmp_path: Path) -> None:
    store = SessionStore(root=tmp_path / "sessions")
    session = ReviewSession(
        id="session-report",
        repo_root="/repo",
        mode=SessionMode.LOCAL,
        baseline="HEAD",
        curated_findings=[
            CuratedFinding(
                id="finding-1",
                source_reviewers=["logic"],
                severity=Severity.MODERATE,
                path="app/main.py",
                line=7,
                final_title="Example finding",
                final_body="Rationale. Suggested fix: fix it.",
                rationale="Rationale.",
                suggested_fix="Fix it.",
            )
        ],
    )

    store.save(session)

    report = (tmp_path / "sessions" / "session-report.md").read_text(encoding="utf-8")
    assert "# Reviewspan Report" in report
    assert "Example finding" in report


def test_markdown_report_includes_suppressed_findings_without_curated_findings(
    tmp_path: Path,
) -> None:
    store = SessionStore(root=tmp_path / "sessions")
    session = ReviewSession(
        id="session-suppressed-only",
        repo_root="/repo",
        mode=SessionMode.LOCAL,
        baseline="develop",
        suppressed_findings=[
            SuppressedFinding(
                id="finding-1",
                source_reviewers=["logic"],
                severity=Severity.MODERATE,
                path="app/legacy.py",
                line=20,
                final_title="Pre-existing issue",
                final_body="Outside diff.",
                rationale="Outside diff.",
                suggested_fix="Fix separately.",
                suppression_reason="out_of_diff",
                source_stage="deterministic_gate",
                source_reviewer="logic",
            )
        ],
    )

    store.save(session)

    report = (tmp_path / "sessions" / "session-suppressed-only.md").read_text(
        encoding="utf-8"
    )
    assert "No curated findings." in report
    assert "## Suppressed Findings" in report
    assert "Pre-existing issue" in report


def test_install_skill_copies_embedded_skill_bundle(monkeypatch, tmp_path: Path) -> None:
    source_dir = tmp_path / "source-skill"
    source_dir.mkdir(parents=True)
    (source_dir / "SKILL.md").write_text(
        "---\nname: reviewspan\ndescription: Use when running reviewspan.\n---\n",
        encoding="utf-8",
    )
    target_dir = tmp_path / "installed-skills"
    monkeypatch.setattr("reviewspan.cli.get_embedded_skill_dir", lambda: source_dir)

    result = runner.invoke(app, ["install-skill", "--target-dir", str(target_dir)])

    assert result.exit_code == 0
    assert (target_dir / "reviewspan" / "SKILL.md").exists()
