from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from reviewspan.cli import app
from reviewspan.setup import (
    ORCHESTRATORS,
    ToolInstallPlan,
    build_setup_plan,
    install_orchestrator_instructions,
    run_install_command,
    uninstall_orchestrator_instructions,
)
from reviewspan.tools import ToolStatus

runner = CliRunner()


def test_build_setup_plan_reports_missing_tools(monkeypatch) -> None:
    statuses = {
        "gh": ToolStatus(name="gh", available=False),
        "cursor-agent": ToolStatus(name="cursor-agent", available=True, version="1.0.0"),
        "codex": ToolStatus(name="codex", available=False),
        "code-review-graph": ToolStatus(name="code-review-graph", available=False),
    }
    monkeypatch.setattr("reviewspan.setup.detect_tool", lambda name: statuses[name])

    plan = build_setup_plan("codex")

    assert [item.name for item in plan.required_tools] == ["gh", "cursor-agent", "codex"]
    assert plan.optional_tools[0].name == "code-review-graph"
    assert "brew install gh" in plan.required_tools[0].install_commands
    assert "npm install -g @openai/codex" in plan.required_tools[2].install_commands


def test_install_orchestrator_instructions_for_codex_claude_and_cursor(tmp_path: Path) -> None:
    source = tmp_path / "source-skill"
    source.mkdir()
    (source / "SKILL.md").write_text("# Reviewspan\n", encoding="utf-8")
    home = tmp_path / "home"
    repo = tmp_path / "repo"

    install_orchestrator_instructions("codex", source, home=home, repo_root=repo)
    install_orchestrator_instructions("claude", source, home=home, repo_root=repo)
    install_orchestrator_instructions("cursor", source, home=home, repo_root=repo)

    assert (home / ".codex" / "skills" / "reviewspan" / "SKILL.md").exists()
    assert (home / ".claude" / "skills" / "reviewspan" / "SKILL.md").exists()
    assert (repo / ".cursor" / "rules" / "reviewspan.mdc").exists()


def test_uninstall_orchestrator_instructions_removes_reviewspan_artifacts(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source-skill"
    source.mkdir()
    (source / "SKILL.md").write_text("# Reviewspan\n", encoding="utf-8")
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    installed_paths = [
        install_orchestrator_instructions("codex", source, home=home, repo_root=repo),
        install_orchestrator_instructions("claude", source, home=home, repo_root=repo),
        install_orchestrator_instructions("cursor", source, home=home, repo_root=repo),
    ]

    removed = [
        uninstall_orchestrator_instructions("codex", home=home, repo_root=repo),
        uninstall_orchestrator_instructions("claude", home=home, repo_root=repo),
        uninstall_orchestrator_instructions("cursor", home=home, repo_root=repo),
    ]

    assert removed == installed_paths
    assert all(not path.exists() for path in installed_paths)


def test_setup_command_prints_install_plan(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("reviewspan.cli.get_embedded_skill_dir", lambda: tmp_path)
    monkeypatch.setattr(
        "reviewspan.cli.build_setup_plan",
        lambda orchestrator: ToolInstallPlan(
            orchestrator=orchestrator,
            required_tools=[
                ORCHESTRATORS["codex"].required_tools[0],
                ORCHESTRATORS["codex"].required_tools[1],
            ],
            optional_tools=[],
        ),
    )
    monkeypatch.setattr(
        "reviewspan.cli.install_orchestrator_instructions",
        lambda *args, **kwargs: None,
    )

    result = runner.invoke(app, ["setup", "--orchestrator", "codex", "--no-install-tools"])

    assert result.exit_code == 0
    assert "Reviewspan setup: codex" in result.stdout
    assert "brew install gh" in result.stdout


def test_uninstall_command_removes_selected_orchestrator(monkeypatch, tmp_path: Path) -> None:
    removed = []
    monkeypatch.setattr(
        "reviewspan.cli.uninstall_orchestrator_instructions",
        lambda orchestrator, repo_root: removed.append((orchestrator, repo_root)) or tmp_path,
    )

    result = runner.invoke(
        app,
        ["uninstall", "--orchestrator", "cursor", "--repo-root", str(tmp_path), "--yes"],
    )

    assert result.exit_code == 0
    assert removed == [("cursor", tmp_path)]
    assert "Removed Reviewspan instructions" in result.stdout


def test_run_install_command_executes_shell_command_with_runner() -> None:
    calls = []

    def fake_runner(*args, **kwargs):
        calls.append((args, kwargs))
        return object()

    run_install_command("brew install gh", runner=fake_runner)

    assert calls[0][0] == ("brew install gh",)
    assert calls[0][1]["shell"] is True
    assert calls[0][1]["check"] is False
