"""Diff parsing and changed-line indexing."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class DiffHunk:
    """A single unified-diff hunk."""

    header: str
    old_start: int
    new_start: int
    old_lines: set[int] = field(default_factory=set)
    new_lines: set[int] = field(default_factory=set)
    context_new_lines: set[int] = field(default_factory=set)
    excerpt: str = ""


@dataclass
class DiffFile:
    """Changed-file diff metadata."""

    path: str
    hunks: list[DiffHunk] = field(default_factory=list)

    @property
    def new_lines(self) -> set[int]:
        lines: set[int] = set()
        for hunk in self.hunks:
            lines.update(hunk.new_lines)
        return lines

    @property
    def old_lines(self) -> set[int]:
        lines: set[int] = set()
        for hunk in self.hunks:
            lines.update(hunk.old_lines)
        return lines


@dataclass
class DiffIndex:
    """Index of changed files and changed lines."""

    files: dict[str, DiffFile] = field(default_factory=dict)

    @classmethod
    def from_text(cls, diff_text: str) -> "DiffIndex":
        return parse_unified_diff(diff_text)

    @property
    def changed_files(self) -> list[str]:
        return sorted(self.files)

    def is_changed_line(self, path: str, line: int, side: str = "RIGHT") -> bool:
        diff_file = self.files.get(path)
        if diff_file is None:
            return False
        if side == "LEFT":
            return line in diff_file.old_lines
        return line in diff_file.new_lines

    def to_prompt_context(self, max_chars: int = 12000) -> str:
        """Render compact diff scope for reviewer prompts."""
        lines = ["Changed files:"]
        for path in self.changed_files:
            diff_file = self.files[path]
            added = sorted(diff_file.new_lines)
            lines.append(f"- {path} RIGHT lines: {_compact_lines(added)}")
            for index, hunk in enumerate(diff_file.hunks, start=1):
                lines.append(f"  Hunk {index}: {hunk.header}")
                lines.extend(f"    {line}" for line in hunk.excerpt.splitlines())
        rendered = "\n".join(lines)
        if len(rendered) <= max_chars:
            return rendered
        return rendered[: max_chars - 80].rstrip() + "\n... diff context truncated ..."


def build_diff_index(
    repo_root: Path,
    baseline: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> DiffIndex:
    """Build a diff index for a local baseline against HEAD."""
    validate_local_baseline(repo_root, baseline, runner=runner)
    completed = runner(
        ["git", "diff", "--unified=3", f"{baseline}...HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError((completed.stderr or completed.stdout).strip())
    return parse_unified_diff(completed.stdout)


def validate_local_baseline(
    repo_root: Path,
    baseline: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> None:
    """Validate that a local review baseline resolves inside the target repository."""
    completed = runner(
        ["git", "rev-parse", "--verify", f"{baseline}^{{commit}}"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"Invalid baseline '{baseline}' for repo {repo_root}. "
            "Run Reviewspan from the repository you want to review, pass "
            "`--repo-root <path>`, or choose an existing branch/tag/commit."
        )


def build_pr_diff_index(
    repo_root: Path,
    pr_ref: str,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> DiffIndex:
    """Build a diff index for an existing GitHub pull request."""
    completed = runner(
        ["gh", "pr", "diff", pr_ref, "--patch"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError((completed.stderr or completed.stdout).strip())
    return parse_unified_diff(completed.stdout)


def parse_unified_diff(diff_text: str) -> DiffIndex:
    """Parse unified diff text into a changed-line index."""
    files: dict[str, DiffFile] = {}
    current_file: DiffFile | None = None
    hunk_header: str | None = None
    hunk_lines: list[str] = []
    old_line = 0
    new_line = 0
    old_start = 0
    new_start = 0
    old_changed: set[int] = set()
    new_changed: set[int] = set()
    context_new: set[int] = set()

    def flush_hunk() -> None:
        nonlocal hunk_header, hunk_lines, old_changed, new_changed, context_new
        if current_file is None or hunk_header is None:
            return
        current_file.hunks.append(
            DiffHunk(
                header=hunk_header,
                old_start=old_start,
                new_start=new_start,
                old_lines=set(old_changed),
                new_lines=set(new_changed),
                context_new_lines=set(context_new),
                excerpt="\n".join(hunk_lines),
            )
        )
        hunk_header = None
        hunk_lines = []
        old_changed = set()
        new_changed = set()
        context_new = set()

    for raw_line in diff_text.splitlines():
        if raw_line.startswith("diff --git "):
            flush_hunk()
            current_file = None
            continue
        if raw_line.startswith("+++ b/"):
            path = raw_line.removeprefix("+++ b/")
            current_file = files.setdefault(path, DiffFile(path=path))
            continue
        if raw_line.startswith("@@"):
            flush_hunk()
            hunk_header = raw_line
            old_start, new_start = _parse_hunk_starts(raw_line)
            old_line = old_start
            new_line = new_start
            hunk_lines = [raw_line]
            continue
        if current_file is None or hunk_header is None:
            continue
        hunk_lines.append(raw_line)
        if raw_line.startswith("+") and not raw_line.startswith("+++"):
            new_changed.add(new_line)
            new_line += 1
        elif raw_line.startswith("-") and not raw_line.startswith("---"):
            old_changed.add(old_line)
            old_line += 1
        else:
            context_new.add(new_line)
            old_line += 1
            new_line += 1

    flush_hunk()
    return DiffIndex(files=files)


def _parse_hunk_starts(header: str) -> tuple[int, int]:
    old_part = header.split("-", 1)[1].split(" ", 1)[0]
    new_part = header.split("+", 1)[1].split(" ", 1)[0]
    return int(old_part.split(",", 1)[0]), int(new_part.split(",", 1)[0])


def _compact_lines(lines: list[int]) -> str:
    if not lines:
        return "-"
    ranges: list[str] = []
    start = previous = lines[0]
    for line in lines[1:]:
        if line == previous + 1:
            previous = line
            continue
        ranges.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = line
    ranges.append(str(start) if start == previous else f"{start}-{previous}")
    return ", ".join(ranges)
