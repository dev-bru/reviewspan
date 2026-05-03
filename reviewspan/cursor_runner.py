"""Cursor specialist-review orchestration."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from reviewspan.diff_index import DiffIndex
from reviewspan.models import (
    RawFinding,
    RawReviewerResult,
    ReviewerFailure,
    ReviewerFailureReason,
    Severity,
    SpecialistReviewResult,
    SuppressedFinding,
    SuppressionReason,
)
from reviewspan.profiles import FrameworkProfile, detect_framework_profile

REVIEWER_ROLES = [
    "logic-regression",
    "security",
    "architecture-conventions",
    "test-adequacy",
    "pr-history-consistency",
]
PR_ONLY_ROLE = "pr-history-consistency"


class CursorReviewerError(RuntimeError):
    """A whole-reviewer failure with a machine-readable reason."""

    def __init__(self, reason: ReviewerFailureReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def load_role_template(role: str) -> str:
    """Load role-specific reviewer guidance."""
    path = Path(__file__).resolve().parent / "prompts" / "reviewers" / f"{role}.md"
    if not path.exists():
        return f"You are the {role} reviewer."
    return path.read_text(encoding="utf-8").strip()


def build_reviewer_prompt(
    role: str,
    baseline: str | None,
    pr_ref: str | None,
    profile: FrameworkProfile,
    diff_index: DiffIndex | None = None,
    graph_context: str = "",
) -> str:
    """Build a constrained JSON-only specialist review prompt."""
    target = f"PR {pr_ref}" if pr_ref else f"baseline {baseline}"
    focus = "\n".join(f"- {item}" for item in profile.review_focus)
    return "\n\n".join(
        [
            load_role_template(role),
            f"Reviewer role: {role}",
            f"Target: {target}",
            f"Framework profile: {profile.name}",
            f"Framework review focus:\n{focus}",
            diff_index.to_prompt_context() if diff_index is not None else "Changed files: unknown",
            role_graph_context(role, graph_context),
            (
                "Only report findings that target changed RIGHT lines from the diff scope above. "
                "You may inspect unchanged code for context, but do not report pre-existing issues "
                "unless a changed line directly introduces or exposes the failure."
            ),
            (
                "Return minified JSON only with the exact shape "
                f"{{\"schema_version\":\"reviewspan.findings.v1\",\"reviewer\":\"{role}\","
                "\"findings\":[...]}} where each finding includes category, severity, "
                "confidence, path, line, side, title, rationale, suggested_fix, evidence. "
                "Allowed severities: Major, Moderate, Minor, Nitpick. Use exactly these key "
                "names; do not invent aliases such as evationale or fix. Return at most 5 "
                "findings. Return an empty findings list if there is nothing worth flagging."
            ),
            (
                "Do not narrate, explain your process, use markdown, or wrap the response in a "
                "code fence. The entire result field must be valid JSON. If there are no findings, "
                f"return exactly {{\"schema_version\":\"reviewspan.findings.v1\","
                f"\"reviewer\":\"{role}\",\"findings\":[]}}"
            ),
        ]
    )


def role_graph_context(role: str, graph_context: str) -> str:
    """Keep graph obligations role-specific instead of stuffing every role's questions."""
    if not graph_context:
        return "Code-review-graph impact context: unavailable"
    lines = graph_context.splitlines()
    kept: list[str] = []
    skip_role_section = False
    for line in lines:
        stripped = line.strip()
        if stripped.endswith(" graph obligations:"):
            skip_role_section = not stripped.startswith(f"{role} ")
            if not skip_role_section:
                kept.append(line)
            continue
        if skip_role_section and stripped.startswith("- "):
            continue
        skip_role_section = False
        kept.append(line)
    return "\n".join(kept)


def parse_cursor_findings(role: str, stdout: str) -> list[RawFinding]:
    """Parse Cursor JSON output into RawFinding models."""
    result = parse_cursor_result(role, stdout)
    if result.suppressed_findings:
        raise RuntimeError(
            f"Cursor reviewer {role} returned malformed finding #1: "
            f"{result.suppressed_findings[0].final_body}"
        )
    return result.findings


def parse_cursor_result(role: str, stdout: str) -> RawReviewerResult:
    """Parse Cursor JSON output into normalized findings plus suppressed malformed items."""
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise CursorReviewerError(
            ReviewerFailureReason.NON_JSON_OUTPUT,
            f"Cursor reviewer {role} returned invalid outer JSON",
        ) from exc
    if "result" in payload:
        result = _parse_result_payload(role, payload["result"])
    elif "findings" in payload:
        result = payload
    else:
        result = _parse_result_payload(role, "{}")
    findings: list[RawFinding] = []
    suppressed: list[SuppressedFinding] = []
    for index, item in enumerate(result.get("findings", []), start=1):
        try:
            normalized = _normalize_finding_item(item)
            findings.append(
                RawFinding(
                    reviewer=role,
                    category=normalized["category"],
                    severity=Severity(normalized["severity"]),
                    confidence=_normalize_confidence(normalized["confidence"]),
                    path=normalized["path"],
                    line=int(normalized["line"]),
                    side=_normalize_side(normalized.get("side", "RIGHT")),
                    title=normalized["title"],
                    rationale=normalized["rationale"],
                    suggested_fix=normalized["suggested_fix"],
                    evidence=normalized["evidence"],
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            suppressed.append(_suppressed_malformed_finding(role, index, item, exc))
    return RawReviewerResult(
        schema_version=str(result.get("schema_version", "reviewspan.findings.v1")),
        reviewer=str(result.get("reviewer", role)),
        findings=findings,
        suppressed_findings=suppressed,
    )


def _suppressed_malformed_finding(
    role: str,
    index: int,
    item: dict[str, Any],
    error: Exception,
) -> SuppressedFinding:
    line = _safe_int(item.get("line"), default=0)
    severity = _safe_severity(item.get("severity"))
    title = str(item.get("title") or f"Malformed finding #{index}")
    details = f"Malformed Cursor finding from {role}: {item}. Error: {error}"
    return SuppressedFinding(
        id=f"malformed-{role}-{index}",
        source_reviewers=[role],
        severity=severity,
        path=str(item.get("path") or ""),
        line=line,
        side=_normalize_side(item.get("side", "RIGHT")),
        final_title=title,
        final_body=details,
        rationale=str(item.get("rationale") or ""),
        suggested_fix=str(item.get("suggested_fix") or item.get("fix") or ""),
        suppression_reason=SuppressionReason.MALFORMED_FINDING,
        source_stage="cursor_specialist",
        source_reviewer=role,
    )


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_severity(value: Any) -> Severity:
    try:
        return Severity(value)
    except ValueError:
        return Severity.NITPICK


def _normalize_finding_item(item: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(item)
    if "evidence" not in normalized:
        for alias in ("evationale", "evidences", "evidence_text"):
            if alias in normalized:
                normalized["evidence"] = normalized[alias]
                break
    if "suggested_fix" not in normalized and "fix" in normalized:
        normalized["suggested_fix"] = normalized["fix"]
    return normalized


def _normalize_confidence(value: Any) -> float:
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        label_map = {
            "low": 0.35,
            "medium": 0.65,
            "moderate": 0.65,
            "high": 0.85,
            "very high": 0.95,
        }
        if normalized in label_map:
            return label_map[normalized]
        return float(normalized)
    return float(value)


def _normalize_side(value: Any) -> str:
    side = str(value or "RIGHT").strip().upper()
    return side if side in {"RIGHT", "LEFT"} else "RIGHT"


def _parse_result_payload(role: str, result_text: Any) -> dict[str, Any]:
    if isinstance(result_text, dict):
        return result_text
    if not isinstance(result_text, str):
        raise CursorReviewerError(
            ReviewerFailureReason.SCHEMA_UNRECOVERABLE,
            f"Cursor reviewer {role} returned unsupported result payload",
        )

    stripped = result_text.strip()
    if not stripped:
        raise CursorReviewerError(
            ReviewerFailureReason.EMPTY_RESULT,
            f"Cursor reviewer {role} returned empty output",
        )
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()

    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as exc:
        extracted = _extract_json_object(stripped)
        if extracted is None:
            excerpt = stripped[:300]
            reason = (
                ReviewerFailureReason.TRUNCATED_OUTPUT
                if "{" in stripped and not stripped.rstrip().endswith("}")
                else ReviewerFailureReason.NON_JSON_OUTPUT
            )
            raise CursorReviewerError(
                reason,
                f"Cursor reviewer {role} returned non-JSON result: {excerpt}"
            ) from exc
        parsed = extracted
    if not isinstance(parsed, dict):
        raise CursorReviewerError(
            ReviewerFailureReason.SCHEMA_UNRECOVERABLE,
            f"Cursor reviewer {role} returned JSON that is not an object",
        )
    return parsed


def _extract_json_object(text: str) -> dict[str, Any] | None:
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            parsed, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def run_specialist_reviews(
    repo_root: Path,
    baseline: str | None,
    pr_ref: str | None,
    diff_index: DiffIndex | None = None,
    graph_context: str = "",
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    progress: Callable[[str], None] | None = None,
) -> SpecialistReviewResult:
    """Run the specialist Cursor reviewers in headless mode and collect findings."""
    all_findings: list[RawFinding] = []
    suppressed_findings: list[SuppressedFinding] = []
    reviewer_failures: list[ReviewerFailure] = []
    profile = detect_framework_profile(repo_root)
    roles = [role for role in REVIEWER_ROLES if pr_ref is not None or role != PR_ONLY_ROLE]
    for role in roles:
        if progress is not None:
            progress(f"cursor:{role}:running")
        prompt = build_reviewer_prompt(
            role,
            baseline=baseline,
            pr_ref=pr_ref,
            profile=profile,
            diff_index=diff_index,
            graph_context=graph_context,
        )
        command = [
            "cursor-agent",
            "-p",
            prompt,
            "--output-format",
            "json",
            "--mode",
            "ask",
            "--trust",
        ]
        try:
            completed = runner(
                command,
                cwd=repo_root,
                capture_output=True,
                text=True,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            reviewer_failures.append(
                ReviewerFailure(
                    reviewer=role,
                    reason=ReviewerFailureReason.TIMEOUT,
                    details=str(exc),
                )
            )
            if progress is not None:
                progress(f"cursor:{role}:failed")
            continue
        if completed.returncode != 0:
            details = (completed.stderr or completed.stdout).strip()
            reviewer_failures.append(
                ReviewerFailure(
                    reviewer=role,
                    reason=ReviewerFailureReason.CURSOR_AGENT_FAILED,
                    details=details,
                )
            )
            if progress is not None:
                progress(f"cursor:{role}:failed")
            continue
        try:
            result = parse_cursor_result(role, completed.stdout)
            all_findings.extend(result.findings)
            suppressed_findings.extend(result.suppressed_findings)
        except CursorReviewerError as exc:
            reviewer_failures.append(
                ReviewerFailure(
                    reviewer=role,
                    reason=exc.reason,
                    details=str(exc),
                )
            )
            if progress is not None:
                progress(f"cursor:{role}:failed")
            continue
        if progress is not None:
            progress(f"cursor:{role}:done")
    return SpecialistReviewResult(
        findings=all_findings,
        suppressed_findings=suppressed_findings,
        reviewer_failures=reviewer_failures,
    )
