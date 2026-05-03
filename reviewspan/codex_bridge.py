"""Compact handoffs for optional Codex review passes."""

from __future__ import annotations

from reviewspan.models import ReviewSession


def render_codex_brief(session: ReviewSession, max_findings: int = 12) -> str:
    """Render a token-conscious prompt for a Codex adversarial-review pass."""
    target = session.pr_ref or session.baseline or "current diff"
    lines = [
        "/codex:adversarial-review",
        "Token budget: compact",
        f"Session: {session.id}",
        f"Repo: {session.repo_root}",
        f"Mode: {session.mode.value}",
        f"Target: {target}",
        "",
        "Task: adversarially validate Reviewspan findings. Drop weak claims, flag missing",
        "high-risk issues only if evidenced by changed code. Do not restate generic advice.",
        "",
        "Findings:",
    ]

    findings = session.curated_findings[:max_findings]
    if not findings:
        lines.append("- none")
    for finding in findings:
        lines.append(
            "- "
            f"{finding.id} "
            f"[{finding.severity.value}] "
            f"{finding.path}:{finding.line} "
            f"{finding.final_title}; "
            f"why: {finding.rationale}; "
            f"fix: {finding.suggested_fix}"
        )

    remaining = len(session.curated_findings) - len(findings)
    if remaining > 0:
        lines.append(f"- plus {remaining} more finding(s), omitted for token budget")

    lines.extend(
        [
            "",
            "Return compact JSON-like bullets:",
            "- keep: finding_id reason",
            "- reject: finding_id reason",
            "- missing: severity path:line issue fix",
        ]
    )
    return "\n".join(lines)
