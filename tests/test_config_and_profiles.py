from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from reviewspan.cli import app
from reviewspan.config import ReviewspanConfig, load_config
from reviewspan.profiles import detect_framework_profile
from reviewspan.tools import ToolStatus

runner = CliRunner()


def test_detect_fastapi_profile_from_pyproject_dependency(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["fastapi>=0.110"]\n',
        encoding="utf-8",
    )

    profile = detect_framework_profile(tmp_path)

    assert profile.name == "python-fastapi"
    assert "ruff" in profile.recommended_analyzers
    assert "bandit" in profile.optional_analyzers


def test_detect_django_profile_from_requirements(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("Django==5.0.0\n", encoding="utf-8")

    profile = detect_framework_profile(tmp_path)

    assert profile.name == "python-django"
    assert "django-check" in profile.recommended_analyzers


def test_detect_nextjs_profile_from_package_json(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"dependencies": {"next": "15.0.0", "typescript": "5.6.0"}}',
        encoding="utf-8",
    )

    profile = detect_framework_profile(tmp_path)

    assert profile.name == "typescript-nextjs"
    assert "tsc" in profile.recommended_analyzers


def test_init_writes_reviewspan_config_with_detected_profile(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"dependencies": {"next": "15.0.0", "typescript": "5.6.0"}}',
        encoding="utf-8",
    )

    result = runner.invoke(app, ["init", "--repo-root", str(tmp_path), "--no-graph"])
    config = load_config(tmp_path)

    assert result.exit_code == 0
    assert (tmp_path / ".reviewspan.toml").exists()
    assert config.profile == "typescript-nextjs"
    assert config.use_graph is False
    assert config.codex_mode == "conserve"
    assert config.comment_persona == "senior"


def test_config_round_trip_defaults(tmp_path: Path) -> None:
    config = ReviewspanConfig(profile="python-fastapi", use_graph=True)
    config.save(tmp_path)

    loaded = load_config(tmp_path)

    assert loaded == config


def test_doctor_reports_framework_profile_and_remediation(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["fastapi>=0.110"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "reviewspan.cli.detect_cursor_cli",
        lambda: ToolStatus(name="cursor-agent", available=False),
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
        lambda: ToolStatus(name="gh-auth", available=True, success=False, details="bad auth"),
    )
    monkeypatch.setattr("reviewspan.cli.discover_analyzers", lambda path: [])

    result = runner.invoke(app, ["doctor", "--repo-root", str(tmp_path)])

    assert result.exit_code == 0
    assert "profile: python-fastapi" in result.stdout
    assert "fix: install Cursor CLI and run `cursor-agent`" in result.stdout
    assert "fix: run `gh auth login`" in result.stdout


def test_smoke_test_reports_readiness_and_codex_budget_mode(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["fastapi>=0.110"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "reviewspan.cli.detect_tool",
        lambda name: ToolStatus(name=name, available=True, version="1.0"),
    )
    monkeypatch.setattr(
        "reviewspan.cli.check_gh_auth",
        lambda: ToolStatus(name="gh-auth", available=True, success=True),
    )
    monkeypatch.setattr(
        "reviewspan.cli.check_cursor_auth",
        lambda: ToolStatus(
            name="cursor-auth",
            available=True,
            success=False,
            details="ERROR: SecItemCopyMatching failed -50",
        ),
    )
    monkeypatch.setattr("reviewspan.cli.discover_analyzers", lambda path: [])

    result = runner.invoke(app, ["smoke-test", "--repo-root", str(tmp_path)])

    assert result.exit_code == 0
    assert "profile: python-fastapi" in result.stdout
    assert "codex mode: conserve" in result.stdout
    assert "cursor auth: failed" in result.stdout
    assert "local review: blocked" in result.stdout
