from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from reviewspan.cli import app
from reviewspan.models import CuratedFinding, ReviewSession, SessionMode, Severity
from reviewspan.storage import SessionStore

runner = CliRunner()


def test_codex_brief_outputs_compact_adversarial_review_handoff(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("REVIEWSPAN_CACHE_DIR", str(tmp_path))
    store = SessionStore(root=tmp_path / "sessions")
    store.save(
        ReviewSession(
            id="session-brief",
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
                    final_body="This dereferences a nullable value.",
                    rationale="Nullable value can crash request handling.",
                    suggested_fix="Guard before dereference.",
                )
            ],
        )
    )

    result = runner.invoke(app, ["codex-brief", "session-brief"])

    assert result.exit_code == 0
    assert "/codex:adversarial-review" in result.stdout
    assert "app/service.py:12" in result.stdout
    assert "Token budget: compact" in result.stdout
