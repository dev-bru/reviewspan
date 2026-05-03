from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess

from reviewspan.tools import (
    ToolStatus,
    check_cursor_auth,
    check_gh_auth,
    detect_cursor_cli,
    detect_tool,
    discover_analyzers,
)


def test_detect_tool_reports_version(monkeypatch) -> None:
    monkeypatch.setattr("reviewspan.tools.shutil.which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(
        "reviewspan.tools.subprocess.run",
        lambda *args, **kwargs: CompletedProcess(args[0], 0, stdout="1.2.3\n", stderr=""),
    )

    status = detect_tool("cursor")

    assert status == ToolStatus(name="cursor", available=True, path="/bin/cursor", version="1.2.3")


def test_detect_tool_reports_missing_tool(monkeypatch) -> None:
    monkeypatch.setattr("reviewspan.tools.shutil.which", lambda name: None)

    status = detect_tool("code-review-graph")

    assert status == ToolStatus(name="code-review-graph", available=False)


def test_detect_tool_reports_code_review_graph_available_via_uvx(monkeypatch) -> None:
    monkeypatch.setattr(
        "reviewspan.tools.shutil.which",
        lambda name: "/bin/uvx" if name == "uvx" else None,
    )
    monkeypatch.setattr(
        "reviewspan.tools.subprocess.run",
        lambda *args, **kwargs: CompletedProcess(
            args[0],
            0,
            stdout="code-review-graph 2.3.2\n",
            stderr="",
        ),
    )

    status = detect_tool("code-review-graph")

    assert status.available is True
    assert status.path == "/bin/uvx"
    assert status.version == "code-review-graph 2.3.2"
    assert status.details == "via uvx"


def test_detect_cursor_cli_prefers_cursor_agent(monkeypatch) -> None:
    statuses = {
        "cursor-agent": ToolStatus(name="cursor-agent", available=True, path="/bin/cursor-agent"),
        "cursor": ToolStatus(name="cursor", available=True, path="/bin/cursor"),
    }
    monkeypatch.setattr("reviewspan.tools.detect_tool", lambda name: statuses[name])

    status = detect_cursor_cli()

    assert status.name == "cursor-agent"


def test_check_gh_auth_handles_invalid_token(monkeypatch) -> None:
    monkeypatch.setattr("reviewspan.tools.shutil.which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(
        "reviewspan.tools.subprocess.run",
        lambda *args, **kwargs: CompletedProcess(
            args[0],
            1,
            stdout="",
            stderr="Failed to log in to github.com using token (GITHUB_TOKEN)\n",
        ),
    )

    status = check_gh_auth()

    assert status.name == "gh-auth"
    assert status.available is True
    assert status.success is False
    assert "GITHUB_TOKEN" in status.details


def test_check_cursor_auth_reports_keychain_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        "reviewspan.tools.detect_cursor_cli",
        lambda: ToolStatus(name="cursor-agent", available=True, path="/bin/cursor-agent"),
    )
    monkeypatch.setattr(
        "reviewspan.tools.subprocess.run",
        lambda *args, **kwargs: CompletedProcess(
            args[0],
            1,
            stdout="",
            stderr="ERROR: SecItemCopyMatching failed -50\n",
        ),
    )

    status = check_cursor_auth()

    assert status.name == "cursor-auth"
    assert status.available is True
    assert status.success is False
    assert "SecItemCopyMatching" in status.details


def test_discover_analyzers_for_python_and_typescript_repo(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")

    availability = {
        "ruff": ToolStatus(name="ruff", available=True, path="/bin/ruff"),
        "mypy": ToolStatus(name="mypy", available=True, path="/bin/mypy"),
        "eslint": ToolStatus(name="eslint", available=True, path="/bin/eslint"),
        "tsc": ToolStatus(name="tsc", available=True, path="/bin/tsc"),
    }
    monkeypatch.setattr("reviewspan.tools.detect_tool", lambda name: availability[name])

    analyzers = discover_analyzers(tmp_path)

    assert [item.name for item in analyzers] == ["ruff", "mypy", "eslint", "tsc"]
