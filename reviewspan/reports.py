"""Markdown reporting helpers."""

from __future__ import annotations

from collections import Counter

from reviewspan.models import ReviewSession, SessionStatus


def render_markdown_report(session: ReviewSession) -> str:
    """Render a concise Markdown report for a review session."""
    lines = [
        "# Reviewspan Report",
        "",
        f"- Session: `{session.id}`",
        f"- Review run: `{session.review_run_id}`",
        f"- Status: `{session.status.value}`",
        f"- Mode: `{session.mode.value}`",
        f"- Repo: `{session.repo_root}`",
    ]
    if session.baseline:
        lines.append(f"- Baseline: `{session.baseline}`")
    if session.pr_ref:
        lines.append(f"- PR: `{session.pr_ref}`")
    if session.status == SessionStatus.COMPLETED_WITH_WARNINGS:
        lines.extend(
            [
                "",
                "> Review completed with warnings. Failed reviewers are listed below; "
                "findings from successful reviewers were still gated and curated.",
            ]
        )
    elif session.status == SessionStatus.FAILED:
        lines.extend(
            [
                "",
                "> Review failed. Available analyzer, graph, runtrace, and failure artifacts "
                "were still persisted.",
            ]
        )

    if session.reviewer_failures:
        lines.extend(["", "## Reviewer Failures", ""])
        for failure in session.reviewer_failures:
            details = failure.details or "no details"
            lines.append(
                f"- `{failure.reviewer}` failed with `{failure.reason}`: {details}"
            )

    lines.extend(
        [
            "",
            "## Run Summary",
            "",
            f"- Raw findings: {len(session.raw_findings)}",
            f"- Suppressed findings: {len(session.suppressed_findings)}",
            f"- Curated findings: {len(session.curated_findings)}",
            (
                f"- Graph: {'used' if session.graph_used else 'not used'} "
                f"({session.graph_reason or 'no details'})"
            ),
            f"- Analyzer runs: {len(session.analyzer_results)}",
        ]
    )

    if session.suppressed_findings:
        counts = Counter(str(item.suppression_reason) for item in session.suppressed_findings)
        lines.extend(["", "## Suppression Breakdown", ""])
        for reason, count in sorted(counts.items()):
            lines.append(f"- `{reason}`: {count}")

    lines.extend(["", "## Findings", ""])

    if not session.curated_findings:
        lines.append("No curated findings.")
    else:
        for finding in session.curated_findings:
            lines.extend(
                [
                    f"### [{finding.severity.value}] {finding.final_title}",
                    "",
                    f"- Location: `{finding.path}:{finding.line}`",
                    f"- Reviewers: {', '.join(finding.source_reviewers)}",
                    f"- Status: `{finding.status.value}`",
                    "",
                    finding.final_body,
                    "",
                ]
            )
    if session.suppressed_findings:
        lines.extend(["", "## Suppressed Findings", ""])
        for finding in session.suppressed_findings:
            lines.extend(
                [
                    f"- [{finding.severity.value}] `{finding.path}:{finding.line}` "
                    f"{finding.final_title} "
                    f"(reason: `{finding.suppression_reason or 'unknown'}`)",
                ]
            )
    return "\n".join(lines).rstrip() + "\n"
