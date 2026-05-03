"""Deterministic analyzer execution."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable

from reviewspan.models import AnalyzerResult
from reviewspan.tools import AnalyzerSpec


def run_analyzers(
    repo_root: Path,
    analyzers: list[AnalyzerSpec],
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    timeout: int = 30,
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
            results.append(
                AnalyzerResult(
                    name=analyzer.name,
                    command=analyzer.command,
                    available=analyzer.available,
                    success=completed.returncode == 0,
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
