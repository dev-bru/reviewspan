"""Project configuration for Reviewspan."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, Field

CONFIG_FILE = ".reviewspan.toml"


class ReviewspanConfig(BaseModel):
    """Repo-local Reviewspan configuration."""

    profile: str = "generic"
    use_graph: bool = False
    analyzer_timeout_seconds: int = 30
    publish_minor_by_default: bool = False
    publish_nitpick_by_default: bool = False
    codex_mode: str = "conserve"
    comment_persona: str = "senior"
    enabled_analyzers: list[str] = Field(default_factory=list)
    review_gates_mode: str = "strict"
    review_gates_min_confidence: float = 0.75
    review_gates_allow_context_lines: bool = False

    def save(self, repo_root: Path) -> None:
        """Write config to `.reviewspan.toml`."""
        repo_root.mkdir(parents=True, exist_ok=True)
        lines = [
            "# Reviewspan repo-local configuration.",
            f'profile = "{self.profile}"',
            f"use_graph = {str(self.use_graph).lower()}",
            f"analyzer_timeout_seconds = {self.analyzer_timeout_seconds}",
            f"publish_minor_by_default = {str(self.publish_minor_by_default).lower()}",
            f"publish_nitpick_by_default = {str(self.publish_nitpick_by_default).lower()}",
            f'codex_mode = "{self.codex_mode}"',
            f'comment_persona = "{self.comment_persona}"',
            f'review_gates_mode = "{self.review_gates_mode}"',
            f"review_gates_min_confidence = {self.review_gates_min_confidence}",
            (
                "review_gates_allow_context_lines = "
                f"{str(self.review_gates_allow_context_lines).lower()}"
            ),
            "enabled_analyzers = [",
        ]
        lines.extend(f'  "{item}",' for item in self.enabled_analyzers)
        lines.append("]")
        (repo_root / CONFIG_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_config(repo_root: Path) -> ReviewspanConfig:
    """Load `.reviewspan.toml`, returning defaults when absent."""
    path = repo_root / CONFIG_FILE
    if not path.exists():
        return ReviewspanConfig()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return ReviewspanConfig.model_validate(data)
