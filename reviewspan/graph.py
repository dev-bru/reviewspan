"""Optional code-review-graph integration."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from reviewspan.models import GraphImpact, GraphSymbol
from reviewspan.tools import detect_tool


@dataclass(eq=True)
class GraphPreparation:
    """Result of preparing optional graph-backed review context."""

    requested: bool
    used: bool
    reason: str
    context: str = ""
    graph_impact: GraphImpact | None = None


def maybe_prepare_graph(
    repo_root: Path,
    use_graph: bool,
    baseline: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> GraphPreparation:
    """Attempt to refresh graph context, falling back cleanly on failure."""
    if not use_graph:
        return GraphPreparation(requested=False, used=False, reason="graph not requested")

    command = resolve_code_review_graph_command()
    if command is None:
        return GraphPreparation(
            requested=True,
            used=False,
            reason="code-review-graph is not installed",
        )

    try:
        status = runner(
            [*command, "status", "--repo", str(repo_root)],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if status.returncode == 0:
            update = runner(
                [*command, "update", "--repo", str(repo_root)],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if update.returncode == 0:
                graph_impact = build_graph_impact(
                    repo_root,
                    baseline=baseline,
                    command=command,
                    runner=runner,
                )
                context = render_graph_impact(graph_impact)
                reason = "graph updated"
                if context:
                    reason = "graph updated; impact context captured"
                return GraphPreparation(
                    requested=True,
                    used=True,
                    reason=reason,
                    context=context,
                    graph_impact=graph_impact,
                )

        build = runner(
            [*command, "build", "--repo", str(repo_root)],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if build.returncode == 0:
            graph_impact = build_graph_impact(
                repo_root,
                baseline=baseline,
                command=command,
                runner=runner,
            )
            context = render_graph_impact(graph_impact)
            reason = "graph built"
            if context:
                reason = "graph built; impact context captured"
            return GraphPreparation(
                requested=True,
                used=True,
                reason=reason,
                context=context,
                graph_impact=graph_impact,
            )
        return GraphPreparation(requested=True, used=False, reason="code-review-graph failed")
    except subprocess.TimeoutExpired:
        return GraphPreparation(requested=True, used=False, reason="code-review-graph timed out")


def resolve_code_review_graph_command() -> list[str] | None:
    """Resolve code-review-graph as a direct binary or uvx-backed command."""
    status = detect_tool("code-review-graph")
    if not status.available:
        return None
    if status.details == "via uvx":
        return ["uvx", "--from", "code-review-graph", "code-review-graph"]
    return ["code-review-graph"]


def build_graph_impact(
    repo_root: Path,
    baseline: str | None,
    command: list[str],
    runner: Callable[..., subprocess.CompletedProcess[str]],
) -> GraphImpact | None:
    """Return structured graph impact for reviewer prompts and artifacts."""
    if not baseline:
        return None
    try:
        completed = runner(
            [*command, "detect-changes", "--base", baseline, "--repo", str(repo_root)],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    if completed.returncode != 0:
        return None
    return parse_graph_impact(completed.stdout)


def build_graph_review_context(
    repo_root: Path,
    baseline: str | None,
    command: list[str],
    runner: Callable[..., subprocess.CompletedProcess[str]],
) -> str:
    """Return compact graph impact context for reviewer prompts."""
    return render_graph_impact(build_graph_impact(repo_root, baseline, command, runner))


def parse_graph_impact(output: str) -> GraphImpact:
    """Convert code-review-graph JSON output into structured impact."""
    stripped = output.strip()
    if not stripped:
        return GraphImpact()
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return GraphImpact(summary=stripped)

    changed_symbols = [_symbol_from_payload(item) for item in payload.get("changed_functions", [])]
    priorities = [_symbol_from_payload(item) for item in payload.get("review_priorities", [])]
    test_gaps = [_symbol_from_payload(item) for item in payload.get("test_gaps", [])]
    risk_score = float(payload.get("risk_score") or 0.0)
    risk_reasons = []
    summary = str(payload.get("summary") or "")
    if summary:
        risk_reasons.extend(line.strip() for line in summary.splitlines() if line.strip())

    return GraphImpact(
        summary=summary,
        risk_score=risk_score,
        changed_symbols=changed_symbols,
        high_risk_symbols=priorities,
        untested_changed_symbols=test_gaps,
        risk_reasons=risk_reasons[:8],
        reviewer_questions=_reviewer_questions(priorities, test_gaps, risk_score),
    )


def render_graph_context(output: str, max_chars: int = 5000) -> str:
    """Compact code-review-graph JSON into prompt-ready impact context."""
    return render_graph_impact(parse_graph_impact(output), max_chars=max_chars)


def render_graph_impact(impact: GraphImpact | None, max_chars: int = 5000) -> str:
    """Render structured graph impact into compact prompt context."""
    if impact is None:
        return ""

    lines = ["Code-review-graph impact context:"]
    if impact.summary:
        lines.extend(impact.summary.splitlines())

    if impact.high_risk_symbols:
        lines.append("Top graph review priorities:")
        for item in impact.high_risk_symbols[:8]:
            start = item.line_start or "?"
            end = item.line_end or "?"
            risk = item.risk_score
            risk_text = f", risk={risk}" if risk is not None else ""
            lines.append(f"- {item.name} ({item.path}:{start}-{end}{risk_text})")

    if impact.untested_changed_symbols:
        names = [item.name for item in impact.untested_changed_symbols[:12]]
        lines.append(f"Untested changed symbols: {', '.join(names)}")

    for reviewer, questions in impact.reviewer_questions.items():
        if questions:
            lines.append(f"{reviewer} graph obligations:")
            lines.extend(f"- {question}" for question in questions[:4])

    rendered = "\n".join(lines)
    if len(rendered) <= max_chars:
        return rendered
    return rendered[: max_chars - 80].rstrip() + "\n... graph context truncated ..."


def _symbol_from_payload(item: dict[str, object]) -> GraphSymbol:
    path = str(item.get("file_path") or item.get("file") or "")
    return GraphSymbol(
        name=str(item.get("name") or item.get("qualified_name") or "unknown"),
        path=path,
        line_start=_optional_int(item.get("line_start")),
        line_end=_optional_int(item.get("line_end")),
        risk_score=_optional_float(item.get("risk_score")),
    )


def _optional_int(value: object) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _optional_float(value: object) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _reviewer_questions(
    priorities: list[GraphSymbol],
    test_gaps: list[GraphSymbol],
    risk_score: float,
) -> dict[str, list[str]]:
    priority_names = ", ".join(item.name for item in priorities[:5]) or "changed symbols"
    untested_names = ", ".join(item.name for item in test_gaps[:5]) or "untested symbols"
    questions = {
        "logic-regression": [
            f"Check behavior contracts and downstream effects for {priority_names}.",
        ],
        "security": [
            f"Check auth, permission, input, secret, and data-boundary risks for {priority_names}.",
        ],
        "test-adequacy": [
            f"Check missing regression coverage for {untested_names}.",
        ],
        "architecture-conventions": [],
    }
    if risk_score >= 0.5 or priorities:
        questions["architecture-conventions"].append(
            f"Check high-fanout or boundary-crossing impact for {priority_names}."
        )
    return questions
