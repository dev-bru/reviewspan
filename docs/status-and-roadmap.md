# Reviewspan Status And Roadmap

This document records the current state of Reviewspan so future conversations can resume without rediscovering decisions.

## Current State

Reviewspan is an internal alpha focused on local team use. The architecture is now reliability-first: reviews persist auditable artifacts, tolerate partial Cursor reviewer failures, gate findings deterministically before triage, and validate PR comment coordinates before publishing.

Implemented:

- Standalone Python CLI named `reviewspan`.
- Bundled Codex skill installed by `reviewspan install-skill`.
- Guided `reviewspan setup` for Codex, Claude Code, Cursor, and all-target installs.
- Guided `reviewspan uninstall` for Reviewspan-created skills and Cursor rules.
- Optional confirmed installer execution for missing tools.
- Session JSON and Markdown reports stored outside target repos.
- `reviewspan doctor` for tool, auth, profile, and analyzer checks.
- `reviewspan init` for `.reviewspan.toml`.
- Framework profile detection for FastAPI, Django, Next.js TypeScript, and generic repos.
- `smoke-test` command for local pilot setup checks.
- Codex usage policy defaults with `codex_mode = "conserve"`.
- Compact Codex bridge via `reviewspan codex-brief <session-id>` for optional `/codex:adversarial-review`.
- Comment personas: `senior`, `friendly`, `direct`, and `caveman`.
- Optional `code-review-graph` preparation with timeout fallback.
- Safe analyzer discovery for Python and TypeScript repos.
- Cursor CLI specialist reviewer orchestration via `cursor-agent`.
- Triage flow for approve, reject, severity edit, and body edit.
- GitHub PR review publishing for approved inline findings.
- Shared `schema_version` and `review_run_id` across persisted artifacts.
- Session statuses: `completed`, `completed_with_warnings`, and `failed`.
- Per-session artifacts for raw findings, curated findings, suppressed findings, reviewer failures, analyzer evidence, graph impact, and runtrace.
- Cursor reviewer parser recovery for fenced JSON, prose-before-JSON, direct JSON, Cursor outer JSON, confidence labels, and known key typos.
- Reviewer failures recorded separately from finding suppressions.
- Deterministic gates for diff location, changed line, confidence, evidence, rationale, duplicates, and test-only Major guardrails.
- Structured `GraphImpact` conversion from `code-review-graph detect-changes`.
- Fresh PR diff validation before building GitHub review payloads.
- Analyzer summaries include total issue counts, changed-file counts, and changed-line counts
  so repo-wide analyzer failures can be distinguished from branch-introduced issues.

## Current Gaps

- Reviewer prompts are improved and schema-constrained, but still need live tuning against real PRs.
- No live end-to-end run has been completed against a real PR.
- No live Cursor-agent review result has been validated.
- No live Codex adversarial-review brief has been validated against a real session.
- PR diff line mapping validates `RIGHT` and `LEFT` sides, but still needs more edge-case coverage for renames and multi-line comments.
- `code-review-graph` is optional and setup can configure it per orchestrator when installed.
- `code-review-graph` impact conversion is implemented, but needs real-repo tuning so graph obligations are more precise.
- Framework support is profile-level, not yet deep framework reasoning.
- No public package release, CI, license, changelog, or public docs site.
- No long-term learning from dismissed PR comments yet.

## Enhancement Backlog

These are the next concrete improvements identified from the Resume-Analyzer pilot runs:

1. Improve analyzer wording so failures read as `repo failed, 0 changed-line issues` when
   analyzer output is repo-wide but not introduced on changed lines.
2. Add `reviewspan sessions inspect <session-id>` for a single artifact-health report:
   session status, reviewer failures, analyzer diff impact, graph status, suppression
   breakdown, and likely publishability.
3. Add default triage recommendations per finding: `publish`, `downgrade`, `reject`, or
   `needs-human-check`.
4. Add triage rejection reasons and persist them for future learned-rule proposals.
5. Tune gates so low-value `Minor` test-maintainability findings and weak edge-case
   findings are hidden or separated unless the user asks for exploratory review.
6. Add `.reviewspan/rules/` so repos can define local review policy, severity preferences,
   and known acceptable patterns.
7. Run pilot reviews on one FastAPI repo, one Django repo if available, and one Next.js
   TypeScript repo before publishing the tool more broadly.
8. Validate GitHub PR dry-run and publish using `env -u GITHUB_TOKEN gh ...` so Reviewspan
   works with local `gh` keychain auth instead of stale environment tokens.

## Local Team Readiness Phase

Next priorities before asking teammates to depend on it:

1. Run real smoke tests on one FastAPI repo, one Django repo if available, and one Next.js TypeScript repo.
2. Use dry-run publish output during team pilots before posting.
3. Add exact setup troubleshooting for Cursor auth and `gh auth`.
4. Compare `senior` vs `caveman` comment personas with the team and choose the default per repo.
5. Validate `reviewspan setup --orchestrator all` on one clean teammate machine.
6. Add `.reviewspan/rules/` for repo-specific review policy.
7. Add `doctor --deep` with Cursor index readiness and analyzer execution probes.
8. Add triage rejection reasons so future learned rules have clean inputs.

## Public Release Phase

Required before open sourcing:

1. Add license, changelog, and contribution guide.
2. Add GitHub Actions CI for tests, lint, packaging, and install smoke tests.
3. Publish package metadata suitable for PyPI.
4. Add release workflow and semantic versioning.
5. Add public documentation for install, config, supported stacks, troubleshooting, and security/privacy.
6. Add sanitized sample review output.
7. Decide whether CodeRabbit CLI integration is optional evidence in public v1 or a later plugin.

## Framework Expansion

Current priority:

- FastAPI
- Django
- Next.js TypeScript

Future targets:

- Flask
- Celery-heavy Python services
- Express
- NestJS
- Go services
- Spring Boot
- Rust services
- Terraform and infrastructure review
