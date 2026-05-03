"""Setup planning and orchestrator instruction installation."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from reviewspan.tools import ToolStatus, detect_tool


@dataclass(frozen=True)
class SetupTool:
    """A tool Reviewspan can detect and help install."""

    name: str
    required: bool
    install_commands: list[str]
    auth_commands: list[str]
    notes: str = ""


@dataclass(frozen=True)
class OrchestratorTarget:
    """A supported AI orchestrator surface."""

    name: str
    required_tools: list[SetupTool]
    instruction_kind: str


@dataclass(frozen=True)
class ToolInstallPlan:
    """Setup plan for a single orchestrator."""

    orchestrator: str
    required_tools: list[SetupTool]
    optional_tools: list[SetupTool]


GH_TOOL = SetupTool(
    name="gh",
    required=True,
    install_commands=["brew install gh"],
    auth_commands=["gh auth login", "gh auth status"],
    notes="Required for PR review and publishing.",
)
CURSOR_TOOL = SetupTool(
    name="cursor-agent",
    required=True,
    install_commands=["curl https://cursor.com/install -fsS | bash"],
    auth_commands=["cursor-agent"],
    notes="Required backend for parallel specialist reviewers.",
)
CODEX_TOOL = SetupTool(
    name="codex",
    required=True,
    install_commands=["npm install -g @openai/codex", "brew install codex"],
    auth_commands=["codex"],
    notes="Required when installing Reviewspan as a Codex skill.",
)
CLAUDE_TOOL = SetupTool(
    name="claude",
    required=True,
    install_commands=[
        "curl -fsSL https://claude.ai/install.sh | bash",
        "brew install --cask claude-code",
    ],
    auth_commands=["claude"],
    notes="Required when installing Reviewspan as a Claude Code skill.",
)
GRAPH_TOOL = SetupTool(
    name="code-review-graph",
    required=False,
    install_commands=["pipx install code-review-graph", "pip install code-review-graph"],
    auth_commands=[],
    notes="Optional token-saving context accelerator.",
)

ORCHESTRATORS = {
    "codex": OrchestratorTarget(
        name="codex",
        required_tools=[GH_TOOL, CURSOR_TOOL, CODEX_TOOL],
        instruction_kind="codex-skill",
    ),
    "claude": OrchestratorTarget(
        name="claude",
        required_tools=[GH_TOOL, CURSOR_TOOL, CLAUDE_TOOL],
        instruction_kind="claude-skill",
    ),
    "cursor": OrchestratorTarget(
        name="cursor",
        required_tools=[GH_TOOL, CURSOR_TOOL],
        instruction_kind="cursor-rule",
    ),
}


def build_setup_plan(orchestrator: str) -> ToolInstallPlan:
    """Build a setup plan for an orchestrator."""
    if orchestrator not in ORCHESTRATORS:
        raise ValueError(f"Unsupported orchestrator: {orchestrator}")

    target = ORCHESTRATORS[orchestrator]
    required = list(target.required_tools)
    optional = [GRAPH_TOOL]
    return ToolInstallPlan(
        orchestrator=orchestrator,
        required_tools=required,
        optional_tools=optional,
    )


def tool_statuses(plan: ToolInstallPlan) -> dict[str, ToolStatus]:
    """Detect all tools referenced by a setup plan."""
    return {tool.name: detect_tool(tool.name) for tool in plan.required_tools + plan.optional_tools}


def install_orchestrator_instructions(
    orchestrator: str,
    source_skill_dir: Path,
    home: Path | None = None,
    repo_root: Path | None = None,
) -> Path:
    """Install Reviewspan instructions for the selected orchestrator."""
    active_home = home or Path.home()
    if orchestrator == "codex":
        destination = active_home / ".codex" / "skills" / "reviewspan"
        _copy_skill(source_skill_dir, destination)
        return destination
    if orchestrator == "claude":
        destination = active_home / ".claude" / "skills" / "reviewspan"
        _copy_skill(source_skill_dir, destination)
        return destination
    if orchestrator == "cursor":
        active_repo_root = repo_root or Path.cwd()
        destination = active_repo_root / ".cursor" / "rules" / "reviewspan.mdc"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(_cursor_rule_body(), encoding="utf-8")
        return destination
    raise ValueError(f"Unsupported orchestrator: {orchestrator}")


def uninstall_orchestrator_instructions(
    orchestrator: str,
    home: Path | None = None,
    repo_root: Path | None = None,
) -> Path:
    """Remove Reviewspan instructions for the selected orchestrator."""
    active_home = home or Path.home()
    if orchestrator == "codex":
        destination = active_home / ".codex" / "skills" / "reviewspan"
        _remove_path(destination)
        return destination
    if orchestrator == "claude":
        destination = active_home / ".claude" / "skills" / "reviewspan"
        _remove_path(destination)
        return destination
    if orchestrator == "cursor":
        active_repo_root = repo_root or Path.cwd()
        destination = active_repo_root / ".cursor" / "rules" / "reviewspan.mdc"
        _remove_path(destination)
        return destination
    raise ValueError(f"Unsupported orchestrator: {orchestrator}")


def install_code_review_graph_platform(
    orchestrator: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> subprocess.CompletedProcess[str]:
    """Configure code-review-graph for the selected orchestrator."""
    platform = {"codex": "codex", "claude": "claude-code", "cursor": "cursor"}[orchestrator]
    return runner(
        ["code-review-graph", "install", "--platform", platform],
        capture_output=True,
        text=True,
        check=False,
    )


def run_install_command(
    command: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> subprocess.CompletedProcess[str]:
    """Run an explicitly approved install command."""
    return runner(command, shell=True, check=False)


def _copy_skill(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination, dirs_exist_ok=True)


def _remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _cursor_rule_body() -> str:
    return """---
description: Reviewspan code review workflow
alwaysApply: false
---

# Reviewspan

Use `reviewspan` for local branch and pull request reviews. Cursor agents should
perform read-only specialist review passes; Reviewspan handles sessions, triage,
and GitHub PR publishing after explicit human approval.

Preferred flow:

1. `reviewspan doctor`
2. `reviewspan review local` or `reviewspan review pr <number-or-url>`
3. `reviewspan triage <session-id>`
4. `reviewspan publish <session-id> --dry-run`
5. `reviewspan publish <session-id>` only after approval
"""
