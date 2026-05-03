"""Framework profile detection for Reviewspan."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FrameworkProfile:
    """Review profile for a supported framework family."""

    name: str
    language: str
    recommended_analyzers: list[str]
    optional_analyzers: list[str]
    review_focus: list[str]


GENERIC_PROFILE = FrameworkProfile(
    name="generic",
    language="mixed",
    recommended_analyzers=[],
    optional_analyzers=[],
    review_focus=["changed code correctness", "tests", "security-sensitive behavior"],
)

FASTAPI_PROFILE = FrameworkProfile(
    name="python-fastapi",
    language="python",
    recommended_analyzers=["ruff", "mypy"],
    optional_analyzers=["bandit", "semgrep", "pytest"],
    review_focus=[
        "dependency injection",
        "async boundaries",
        "Pydantic schemas",
        "database session lifecycle",
        "auth and exception handling",
    ],
)

DJANGO_PROFILE = FrameworkProfile(
    name="python-django",
    language="python",
    recommended_analyzers=["ruff", "mypy", "django-check"],
    optional_analyzers=["bandit", "semgrep", "pytest"],
    review_focus=[
        "ORM query correctness",
        "migrations",
        "transactions",
        "permissions",
        "settings and middleware impact",
    ],
)

NEXTJS_PROFILE = FrameworkProfile(
    name="typescript-nextjs",
    language="typescript",
    recommended_analyzers=["eslint", "tsc"],
    optional_analyzers=["next-lint", "vitest", "playwright"],
    review_focus=[
        "server and client component boundaries",
        "route handlers",
        "server actions",
        "cache semantics",
        "auth and data-fetching behavior",
    ],
)


def _read_text_if_exists(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _has_dependency(text: str, package_name: str) -> bool:
    pattern = rf"(^|[^a-z0-9_-]){re.escape(package_name)}([^a-z0-9_-]|$)"
    return re.search(pattern, text, re.I) is not None


def detect_framework_profile(repo_root: Path) -> FrameworkProfile:
    """Detect the best-supported framework profile for a repo."""
    package_json = repo_root / "package.json"
    if package_json.exists():
        try:
            package_data = json.loads(package_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            package_data = {}
        deps = {
            **package_data.get("dependencies", {}),
            **package_data.get("devDependencies", {}),
        }
        if "next" in deps:
            return NEXTJS_PROFILE

    python_manifest = "\n".join(
        [
            _read_text_if_exists(repo_root / "pyproject.toml"),
            _read_text_if_exists(repo_root / "requirements.txt"),
            _read_text_if_exists(repo_root / "requirements-dev.txt"),
        ]
    )
    if _has_dependency(python_manifest, "fastapi"):
        return FASTAPI_PROFILE
    if _has_dependency(python_manifest, "django"):
        return DJANGO_PROFILE
    return GENERIC_PROFILE
