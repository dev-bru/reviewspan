"""Deterministic analyzer execution."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Callable

from reviewspan.diff_index import DiffIndex
from reviewspan.models import AnalyzerResult
from reviewspan.tools import AnalyzerSpec


def run_analyzers(
    repo_root: Path,
    analyzers: list[AnalyzerSpec],
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    timeout: int = 30,
    diff_index: DiffIndex | None = None,
) -> list[AnalyzerResult]:
    """Execute safe analyzers and capture structured results."""
    results: list[AnalyzerResult] = []
    for analyzer in analyzers:
        try:
            completed = runner(
                analyzer.command,
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            output = "\n".join(
                part for part in (completed.stdout.strip(), completed.stderr.strip()) if part
            )
            issue_count, changed_file_count, changed_line_count = summarize_analyzer_output(
                analyzer.name,
                output,
                diff_index,
            )
            results.append(
                AnalyzerResult(
                    name=analyzer.name,
                    command=analyzer.command,
                    available=analyzer.available,
                    success=completed.returncode == 0,
                    issue_count=issue_count,
                    changed_file_issue_count=changed_file_count,
                    changed_line_issue_count=changed_line_count,
                    output=output,
                )
            )
        except subprocess.TimeoutExpired:
            results.append(
                AnalyzerResult(
                    name=analyzer.name,
                    command=analyzer.command,
                    available=analyzer.available,
                    success=False,
                    timed_out=True,
                    output=f"{analyzer.name} timed out",
                )
            )
    return results


def summarize_analyzer_output(
    analyzer_name: str,
    output: str,
    diff_index: DiffIndex | None,
) -> tuple[int | None, int | None, int | None]:
    """Count analyzer issues overall, by changed file, and by changed line."""
    issues = parse_analyzer_issue_locations(analyzer_name, output)
    if issues is None:
        return None, None, None
    changed_file_count = 0
    changed_line_count = 0
    changed_files = set(diff_index.changed_files) if diff_index is not None else set()
    for path, line in issues:
        if path in changed_files:
            changed_file_count += 1
        if diff_index is not None and line is not None and diff_index.is_changed_line(path, line):
            changed_line_count += 1
    return len(issues), changed_file_count, changed_line_count


def parse_analyzer_issue_locations(
    analyzer_name: str,
    output: str,
) -> list[tuple[str, int | None]] | None:
    """Extract best-effort issue locations from supported analyzer output."""
    if analyzer_name == "ruff":
        return parse_ruff_locations(output)
    if analyzer_name == "mypy":
        return parse_mypy_locations(output)
    return None


def parse_ruff_locations(output: str) -> list[tuple[str, int | None]]:
    """Parse Ruff text output issue locations."""
    issues: list[tuple[str, int | None]] = []
    for line in output.splitlines():
        match = re.match(r"\s*-->\s+(.+?):(\d+):\d+", line)
        if match:
            issues.append((normalize_analyzer_path(match.group(1)), int(match.group(2))))
    return issues


def parse_mypy_locations(output: str) -> list[tuple[str, int | None]]:
    """Parse mypy text output issue locations."""
    issues: list[tuple[str, int | None]] = []
    for line in output.splitlines():
        match = re.match(r"(.+?):(?:(\d+):)?\s+error:", line)
        if match:
            raw_line = match.group(2)
            issues.append(
                (
                    normalize_analyzer_path(match.group(1)),
                    int(raw_line) if raw_line is not None else None,
                )
            )
    return issues


def normalize_analyzer_path(path: str) -> str:
    """Normalize analyzer paths to diff-index relative paths."""
    return path.removeprefix("./")
