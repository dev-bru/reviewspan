# Diff-Scoped Review Research

This note records the research behind improving Reviewspan after the first successful
`Resume-Analyzer` pilot produced valid findings but allowed out-of-diff comments.

## Core Finding

Reviewspan needs a first-class diff model. Prompting agents with “review against baseline” is
not enough. The diff must be parsed before agent execution, passed into prompts as structured
scope, enforced during parsing/judging, and revalidated before publish.

## Source Patterns

- Qodo PR-Agent builds file patch objects from PR files, filters ignored files, compresses PR
  context, validates model suggestions against diff positions, and drops invalid comments.
  Source: https://github.com/qodo-ai/pr-agent and https://docs.qodo.ai/v1/configuration/configuration-file/
- Gemini CLI code-review exposes separate local and PR review commands and explicitly analyzes
  code changes. Source: https://github.com/gemini-cli-extensions/code-review
- CodeRabbit skills use a thin agent skill around a dedicated CLI, check auth/install state,
  group findings by severity, and support review/fix/re-review loops. Source:
  https://github.com/coderabbitai/skills
- OpenReview anchors the agent in PR context, lets it explore the repo, and posts inline
  suggestions through GitHub. Source: https://github.com/vercel-labs/openreview
- Gito emphasizes high-confidence, high-impact findings and emits both Markdown and JSON
  artifacts. Source: https://github.com/Nayjest/Gito
- Claude Code Review uses specialized agents, full-codebase context, severity tags, confidence
  filtering, and repository guidance files. Source: https://code.claude.com/docs/en/code-review
- GitHub review APIs require valid diff coordinates for inline comments. Prefer modern `line`
  and `side` over legacy `position`, batch comments into one review, and validate against the
  current PR diff before publishing. Source: https://docs.github.com/rest/pulls/reviews and
  https://docs.github.com/v3/pulls/comments

## Required Reviewspan Changes

1. Build `DiffIndex` before review.
   Capture changed files, hunks, added lines, removed lines, context lines, and compact hunk
   excerpts from `git diff --unified=<n> <baseline>...HEAD` or PR file patches.

2. Pass structured diff scope to Cursor reviewers.
   Include only changed files and hunk excerpts. Tell reviewers they may read surrounding repo
   context, but every finding must target a changed line or a direct branch-caused regression.

3. Extend finding schema.
   Add `side`, `hunk_id`, `diff_excerpt`, `is_changed_line`, `fingerprint`, and
   `suppression_reason`.

4. Enforce a changed-line evidence gate.
   Reject findings whose path/line is not in the diff index unless explicitly marked
   `summary_only` and approved by the judge. Default publishable findings must target changed
   `RIGHT` lines.

5. Add a final judge/suppression pass.
   Store suppressed findings with reason codes: `out_of_diff`, `unchanged_code`,
   `low_confidence`, `duplicate`, `invalid_location`, `style_nit`, `linter_only`, and
   `pre_existing`.

6. Improve analyzer scoping.
   Run analyzers as evidence, but convert only changed-file or changed-line diagnostics into
   publishable findings. Keep repo-wide failures in the report summary.

7. Publish only after fresh diff validation.
   Re-fetch PR files or recompute local diff before publishing. Inline comments must map to
   valid `path + line + side`. Unmappable findings stay unpublished.

8. Add diff-scoped artifacts.
   Persist `diff_index.json`, `suppressed-findings.json`, `reviewspan-report.json`, and the
   existing Markdown report for debugging and auditability.

## Prompt Rules To Adopt

- Do not report pre-existing code issues unless this branch changed the calling behavior or
  exposed the issue.
- Do not report issues outside the provided diff unless they are required context for a
  changed-line finding.
- Every finding must include `path`, `line`, `side`, `diff_excerpt`, `category`, `severity`,
  `confidence`, `title`, `rationale`, `suggested_fix`, and `evidence`.
- Reject style-only, speculative, linter-only, and “consider/check/ensure” comments.
- Prefer high-confidence, merge-relevant bugs over broad audit findings.
- Use compact final comments. Caveman-style comments are appropriate after triage, not during
  candidate generation.

## Implementation Priority

1. DiffIndex parser and tests.
2. Cursor prompt diff-scope injection.
3. Finding schema extension and parser normalization.
4. Judge suppression pass.
5. Analyzer changed-line filtering.
6. Publish validation against fresh diff.
7. Team-facing report showing accepted and suppressed findings.
