---
name: reviewspan
description: Use when performing local branch reviews, pull request reviews, AI review triage, GitHub PR comment publishing, or Reviewspan environment setup.
---

# Reviewspan

Reviewspan is the primary review workflow for multi-agent code review. Use the `reviewspan` CLI for execution and keep Codex focused on orchestration, interpretation, and user confirmation.

## Codex And Cursor Split

- Cursor CLI agents do the high-volume specialist review work because they can use Cursor's indexed workspace context.
- Codex should conserve context and usage by acting as the orchestrator, final reviewer, and user-facing triage assistant.
- Do not manually re-review the full repo in Codex unless the user explicitly asks for a second-opinion review.
- Use Codex attention for final synthesis: weak-finding rejection, severity judgment, comment wording, and publish approval.

## Use It For

- Reviewing a local branch before opening a PR.
- Reviewing an existing GitHub PR.
- Triage of Reviewspan findings before any PR comments are posted.
- Publishing approved findings as GitHub PR review comments.
- Checking whether a repo is ready for Reviewspan.

## Do Not Use It For

- Automatically posting comments without user approval.
- Replacing deterministic checks such as `ruff`, `mypy`, `eslint`, or `tsc`.
- Fixing code directly. Reviewspan v1 is read-only during review.

## Standard Flow

1. Run `reviewspan doctor` from the repo being reviewed.
2. If the repo has no config, run `reviewspan init`.
3. For local work, run `reviewspan review local`.
4. For an existing PR, run `reviewspan review pr <number-or-url>`.
5. Inspect the generated CLI summary and Markdown report. Treat `completed_with_warnings` as usable partial output, but mention failed reviewers before triage.
6. Run `reviewspan triage <session-id>` and help the user approve, reject, or edit findings.
7. For PR mode only, run `reviewspan publish <session-id> --dry-run`, then publish only after the user explicitly approves.

## Command Reference

- `reviewspan init`
- `reviewspan setup --orchestrator codex|claude|cursor|all`
- `reviewspan uninstall --orchestrator codex|claude|cursor|all`
- `reviewspan doctor`
- `reviewspan smoke-test`
- `reviewspan review local`
- `reviewspan review pr <number-or-url>`
- `reviewspan triage <session-id>`
- `reviewspan publish <session-id> --dry-run`
- `reviewspan codex-brief <session-id>`
- `reviewspan publish <session-id> [--repo owner/name] [--persona senior|friendly|direct|caveman]`
- `reviewspan sessions list`
- `reviewspan sessions show <session-id>`
- `reviewspan sessions cleanup`
- `reviewspan install-skill`

## Operating Rules

- Always run `doctor` first when using Reviewspan in a repo for the first time.
- Use `reviewspan setup --orchestrator <target>` when installing Reviewspan for a teammate or a new AI coding tool.
- Treat `gh auth` failure as a hard blocker for PR mode.
- Treat missing `code-review-graph` as non-blocking; Reviewspan falls back automatically.
- Treat reviewer failures as run status, not finding suppressions. A review can complete with warnings if other reviewers produced usable findings.
- Trust only curated findings that survived deterministic gates: fresh diff location, changed line, confidence, evidence, rationale, duplicate handling, and severity guardrails.
- Prefer `--dry-run` before publishing when using a repo for the first time.
- Use `reviewspan codex-brief <session-id>` before `/codex:adversarial-review` when the user wants Codex validation without a full second review.
- Do not publish `Minor` or `Nitpick` findings unless the user explicitly approves them during triage.
- Keep comments concise and code-specific. Weak or generic findings should be rejected during triage.
- If fresh publish-time line mapping fails, leave the finding unresolved rather than posting a top-level vague comment.
- Use session artifacts when debugging a run: `session.json`, `report.md`, `raw-findings.json`, `curated-findings.json`, `suppressed-findings.json`, `reviewer-failures.json`, `analyzer-evidence.json`, `graph-impact.json`, and `runtrace.ndjson`.

## Personas

- `senior`: direct, precise, and codebase-aware. Use by default.
- `friendly`: softer tone for teams that prefer collaborative phrasing.
- `direct`: shortest wording for experienced teams that want minimal PR noise.
- `caveman`: compact one-line comments for token and PR-noise reduction.

## Optional Codex Adversarial Pass

When the user asks to use Codex more deeply, do not start from scratch. Run `reviewspan codex-brief <session-id>` and use that compact brief with `/codex:adversarial-review`.

Expected Codex role:

- Reject weak, duplicated, generic, or unsupported findings.
- Keep findings that are concrete, line-targeted, and merge-relevant.
- Add missing high-risk findings only when changed code provides evidence.
- Preserve the user's approval gate before publishing.

## Supported Profiles In V1

- `python-fastapi`
- `python-django`
- `typescript-nextjs`
- `generic`

Framework support is strongest for FastAPI, Django, and Next.js TypeScript. Other stacks should use the `generic` profile until dedicated profiles are added.

## Install Targets

- Codex: `~/.codex/skills/reviewspan`.
- Claude Code: `~/.claude/skills/reviewspan`.
- Cursor: `.cursor/rules/reviewspan.mdc` in the target repo.

Use `reviewspan setup --orchestrator all` on machines where teammates use multiple agents. Use `--install-tools` only when the user wants Reviewspan to ask before running missing-tool installers.

Use `reviewspan uninstall --orchestrator <target>` to remove Reviewspan-created skills or Cursor rules. Do not imply this removes external dependencies such as Cursor, Codex, Claude Code, GitHub CLI, or code-review-graph.
