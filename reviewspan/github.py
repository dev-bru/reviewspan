"""GitHub review publishing helpers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Callable

from reviewspan.models import FindingStatus, PublishState, ReviewSession

DiffLineMap = dict[str, set[int] | dict[str, set[int]]]


def parse_patch_added_lines(patch: str) -> set[int]:
    """Parse added line numbers from a unified diff patch."""
    return parse_patch_lines_by_side(patch)["RIGHT"]


def parse_patch_lines_by_side(patch: str) -> dict[str, set[int]]:
    """Parse changed line numbers by GitHub diff side from a unified diff patch."""
    added_lines: set[int] = set()
    removed_lines: set[int] = set()
    current_old_line = 0
    current_new_line = 0
    for raw_line in patch.splitlines():
        if raw_line.startswith("@@"):
            before_plus, after_plus = raw_line.split("+", 1)
            old_header = before_plus.split("-", 1)[1].split(" ", 1)[0]
            new_header = after_plus.split(" ", 1)[0]
            current_old_line = int(old_header.partition(",")[0])
            current_new_line = int(new_header.partition(",")[0])
            continue
        if raw_line.startswith("+") and not raw_line.startswith("+++"):
            added_lines.add(current_new_line)
            current_new_line += 1
        elif raw_line.startswith("-") and not raw_line.startswith("---"):
            removed_lines.add(current_old_line)
            current_old_line += 1
            continue
        else:
            current_old_line += 1
            current_new_line += 1
    return {"RIGHT": added_lines, "LEFT": removed_lines}


def fetch_pr_diff_map(
    repo: str,
    pr_ref: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> DiffLineMap:
    """Fetch changed-file line maps for a pull request."""
    completed = runner(
        ["gh", "api", f"repos/{repo}/pulls/{pr_ref}/files"],
        capture_output=True,
        text=True,
        check=False,
    )
    files = json.loads(completed.stdout or "[]")
    diff_map: DiffLineMap = {}
    for item in files:
        filename = item.get("filename")
        patch = item.get("patch", "")
        if filename:
            diff_map[filename] = parse_patch_lines_by_side(patch)
    return diff_map


def build_review_payload(
    session: ReviewSession,
    diff_map: DiffLineMap,
    summary_body: str,
    persona: str = "senior",
) -> tuple[dict[str, object], list[str]]:
    """Build a single GitHub PR review payload from approved findings."""
    comments: list[dict[str, object]] = []
    unresolved: list[str] = []
    for finding in session.curated_findings:
        if finding.status != FindingStatus.APPROVED:
            continue
        if not is_publishable_diff_location(finding.path, finding.line, finding.side, diff_map):
            unresolved.append(finding.id)
            continue
        body = format_review_comment(session=session, finding_id=finding.id, persona=persona)
        comments.append(
            {
                "path": finding.path,
                "line": finding.line,
                "side": finding.side,
                "body": body,
            }
        )

    payload = {"event": "COMMENT", "body": summary_body, "comments": comments}
    return payload, unresolved


def is_publishable_diff_location(
    path: str,
    line: int,
    side: str,
    diff_map: DiffLineMap,
) -> bool:
    """Return whether an approved finding still maps to the fresh PR diff."""
    if not path or line <= 0:
        return False
    normalized_side = str(side or "RIGHT").upper()
    if normalized_side not in {"RIGHT", "LEFT"}:
        return False
    entry = diff_map.get(path)
    if entry is None:
        return False
    if isinstance(entry, set):
        return normalized_side == "RIGHT" and line in entry
    return line in entry.get(normalized_side, set())


def format_review_comment(session: ReviewSession, finding_id: str, persona: str) -> str:
    """Format an approved finding using the selected review persona."""
    finding = next(item for item in session.curated_findings if item.id == finding_id)
    header = f"[{finding.severity.value}] {finding.final_title}"
    if persona == "caveman":
        return (
            f"{header}\n\n"
            f"{finding.path}:L{finding.line}: {finding.rationale} "
            f"fix: {finding.suggested_fix}"
        )
    if persona == "friendly":
        return (
            f"{header}\n\n"
            f"Why this matters: {finding.rationale}\n\n"
            f"Suggestion: {finding.suggested_fix}"
        )
    if persona == "direct":
        return f"{header}\n\n{finding.rationale}\n\nFix: {finding.suggested_fix}"
    return (
        f"{header}\n\n"
        f"Why this matters: {finding.rationale}\n\n"
        f"Recommended fix: {finding.suggested_fix}"
    )


def preview_review(
    session: ReviewSession,
    repo: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    persona: str = "senior",
) -> tuple[dict[str, object], list[str]]:
    """Build the GitHub review payload without publishing or mutating the session."""
    if session.pr_ref is None:
        raise ValueError("PR review preview requires a pr_ref")
    diff_map = fetch_pr_diff_map(repo, session.pr_ref, runner=runner)
    approved_count = sum(
        1 for item in session.curated_findings if item.status == FindingStatus.APPROVED
    )
    return build_review_payload(
        session,
        diff_map=diff_map,
        summary_body=f"Reviewspan found {approved_count} approved issue(s).",
        persona=persona,
    )


def publish_review(
    session: ReviewSession,
    repo: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    persona: str = "senior",
) -> ReviewSession:
    """Publish approved findings as a single GitHub review and update session state."""
    if session.pr_ref is None:
        raise ValueError("PR review publishing requires a pr_ref")

    payload, unresolved = preview_review(session, repo=repo, runner=runner, persona=persona)

    if payload["comments"]:
        runner(
            [
                "gh",
                "api",
                f"repos/{repo}/pulls/{session.pr_ref}/reviews",
                "--method",
                "POST",
                "--input",
                "-",
            ],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
        )

    unresolved_ids = set(unresolved)
    any_published = False
    for finding in session.curated_findings:
        if finding.status == FindingStatus.APPROVED and finding.id in unresolved_ids:
            finding.status = FindingStatus.UNRESOLVED
        elif finding.status == FindingStatus.APPROVED:
            finding.status = FindingStatus.PUBLISHED
            any_published = True

    session.publish_state = PublishState.PUBLISHED if any_published else session.publish_state
    return session


def infer_github_repo(
    repo_root: Path,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str | None:
    """Infer owner/name for the current repo via gh."""
    completed = runner(
        ["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return None
    repo = completed.stdout.strip()
    return repo or None
