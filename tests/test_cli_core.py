from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from typer.testing import CliRunner

from reviewspan.cli import app
from reviewspan.models import PublishState, ReviewSession, SessionMode
from reviewspan.storage import SessionStore
from reviewspan.tools import AnalyzerSpec, ToolStatus

runner = CliRunner()


def test_doctor_reports_tool_and_auth_status(monkeypatch) -> None:
    monkeypatch.setattr(
        "reviewspan.cli.detect_cursor_cli",
        lambda: ToolStatus(name="cursor-agent", available=True, version="3.2.16"),
    )
    monkeypatch.setattr(
        "reviewspan.cli.detect_tool",
        lambda name: {
            "gh": ToolStatus(name="gh", available=True, version="2.88.1"),
            "code-review-graph": ToolStatus(name="code-review-graph", available=False),
        }[name],
    )
    monkeypatch.setattr(
        "reviewspan.cli.check_gh_auth",
        lambda: ToolStatus(name="gh-auth", available=True, success=False, details="invalid token"),
    )
    monkeypatch.setattr(
        "reviewspan.cli.discover_analyzers",
        lambda path: [AnalyzerSpec(name="ruff", command=["ruff", "check", "."], available=True)],
    )

    result = runner.invoke(app, ["doctor"])

    assert result.exit_code == 0
    assert "cursor-agent: available (3.2.16)" in result.stdout
    assert "gh-auth: failed" in result.stdout
    assert "ruff" in result.stdout


def test_sessions_list_and_show(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("REVIEWSPAN_CACHE_DIR", str(tmp_path))
    store = SessionStore(root=tmp_path / "sessions")
    store.save(
        ReviewSession(
            id="session-1",
            repo_root="/repo",
            mode=SessionMode.LOCAL,
            baseline="HEAD",
            publish_state=PublishState.READY,
        )
    )

    list_result = runner.invoke(app, ["sessions", "list"])
    show_result = runner.invoke(app, ["sessions", "show", "session-1"])

    assert list_result.exit_code == 0
    assert "session-1" in list_result.stdout
    assert show_result.exit_code == 0
    assert '"id": "session-1"' in show_result.stdout


def test_sessions_cleanup_reports_removed_items(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("REVIEWSPAN_CACHE_DIR", str(tmp_path))
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("reviewspan.cli.get_session_store", lambda: SessionStore(root=sessions_dir))
    stale = ReviewSession(
        id="session-stale",
        repo_root="/repo",
        mode=SessionMode.LOCAL,
        baseline="HEAD",
    )
    SessionStore(root=sessions_dir).save(stale)
    monkeypatch.setattr(
        "reviewspan.cli.get_session_store",
        lambda: SessionStore(root=sessions_dir, abandoned_ttl=timedelta(seconds=0)),
    )

    result = runner.invoke(app, ["sessions", "cleanup"])

    assert result.exit_code == 0
    assert "session-stale" in result.stdout
