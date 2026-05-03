"""Tool detection and preflight checks for Reviewspan."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from reviewspan.config import load_config
from reviewspan.profiles import detect_framework_profile


@dataclass(eq=True)
class ToolStatus:
    """Status for a resolved CLI tool or preflight check."""

    name: str
    available: bool
    path: str | None = None
    version: str | None = None
    success: bool | None = None
    details: str = ""


@dataclass(eq=True)
class AnalyzerSpec:
    """A safe read-only analyzer command for a repository."""

    name: str
    command: list[str]
    available: bool
    path: str | None = None


def detect_tool(name: str) -> ToolStatus:
    """Detect whether a tool is available and capture its version when possible."""
    path = shutil.which(name)
    if not path:
        if name == "code-review-graph":
            return _detect_code_review_graph_via_uvx()
        return ToolStatus(name=name, available=False)

    try:
        result = subprocess.run(
            [name, "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return ToolStatus(name=name, available=True, path=path, details=str(exc))

    version = (result.stdout or result.stderr).strip().splitlines()
    return ToolStatus(
        name=name,
        available=True,
        path=path,
        version=version[0] if version else None,
    )


def _detect_code_review_graph_via_uvx() -> ToolStatus:
    uvx_path = shutil.which("uvx")
    if not uvx_path:
        return ToolStatus(name="code-review-graph", available=False)
    try:
        result = subprocess.run(
            ["uvx", "--from", "code-review-graph", "code-review-graph", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return ToolStatus(
            name="code-review-graph",
            available=False,
            path=uvx_path,
            details=str(exc),
        )
    if result.returncode != 0:
        return ToolStatus(
            name="code-review-graph",
            available=False,
            path=uvx_path,
            details=(result.stderr or result.stdout).strip(),
        )
    version = (result.stdout or result.stderr).strip().splitlines()
    return ToolStatus(
        name="code-review-graph",
        available=True,
        path=uvx_path,
        version=version[0] if version else None,
        details="via uvx",
    )


def detect_cursor_cli() -> ToolStatus:
    """Detect the supported Cursor CLI, preferring the current cursor-agent binary."""
    current = detect_tool("cursor-agent")
    if current.available:
        return current
    legacy = detect_tool("cursor")
    if legacy.available:
        return legacy
    return ToolStatus(name="cursor-agent", available=False)


def check_gh_auth() -> ToolStatus:
    """Check whether GitHub CLI auth is currently healthy."""
    tool = detect_tool("gh")
    if not tool.available:
        return ToolStatus(name="gh-auth", available=False, details="gh is not installed")

    result = subprocess.run(
        ["gh", "auth", "status"],
        capture_output=True,
        text=True,
        check=False,
    )
    success = result.returncode == 0
    details = (result.stdout if success else result.stderr).strip()
    return ToolStatus(
        name="gh-auth",
        available=True,
        path=tool.path,
        success=success,
        details=details,
    )


def check_cursor_auth() -> ToolStatus:
    """Check whether Cursor Agent can run headless commands."""
    tool = detect_cursor_cli()
    if not tool.available:
        return ToolStatus(
            name="cursor-auth",
            available=False,
            details="cursor-agent is not installed",
        )

    result = subprocess.run(
        [tool.name, "status"],
        capture_output=True,
        text=True,
        check=False,
    )
    success = result.returncode == 0
    details = (result.stdout if success else result.stderr).strip()
    return ToolStatus(
        name="cursor-auth",
        available=True,
        path=tool.path,
        success=success,
        details=details,
    )


def discover_analyzers(repo_root: Path) -> list[AnalyzerSpec]:
    """Auto-detect safe read-only analyzers based on repo files and local tools."""
    analyzers: list[AnalyzerSpec] = []
    config = load_config(repo_root)
    profile = detect_framework_profile(repo_root)

    if (repo_root / "pyproject.toml").exists() or (repo_root / "requirements.txt").exists():
        for name, command in (("ruff", ["ruff", "check", "."]), ("mypy", ["mypy", "."])):
            tool = detect_tool(name)
            if tool.available and _analyzer_enabled(name, config.enabled_analyzers):
                analyzers.append(
                    AnalyzerSpec(
                        name=name,
                        command=command,
                        available=True,
                        path=tool.path,
                    )
                )
        if profile.name == "python-django" and _analyzer_enabled(
            "django-check", config.enabled_analyzers
        ):
            python = detect_tool("python")
            manage_py = repo_root / "manage.py"
            if python.available and manage_py.exists():
                analyzers.append(
                    AnalyzerSpec(
                        name="django-check",
                        command=["python", "manage.py", "check"],
                        available=True,
                        path=python.path,
                    )
                )

    if (repo_root / "package.json").exists():
        for name, command in (("eslint", ["eslint", "."]), ("tsc", ["tsc", "--noEmit"])):
            tool = detect_tool(name)
            if tool.available and _analyzer_enabled(name, config.enabled_analyzers):
                analyzers.append(
                    AnalyzerSpec(
                        name=name,
                        command=command,
                        available=True,
                        path=tool.path,
                    )
                )

    return analyzers


def _analyzer_enabled(name: str, enabled_analyzers: list[str]) -> bool:
    return not enabled_analyzers or name in enabled_analyzers
