# Reviewspan Roadmap

## Now

- Stabilize reliability for local team pilots.
- Persist auditable artifacts for every run.
- Keep reviewer failures separate from finding suppressions.
- Gate all findings before triage.
- Use structured `GraphImpact` instead of raw graph prompt stuffing.
- Validate fresh PR diff coordinates before publishing.

## Next

- Improve analyzer UX wording so repo-wide failures are clearly separated from
  changed-line failures, for example `repo failed, 0 changed-line issues`.
- Add `reviewspan sessions inspect <session-id>` to summarize artifact health, reviewer
  failures, analyzer diff impact, graph status, and publishability in one command.
- Add triage recommendations per finding: `publish`, `downgrade`, `reject`, or
  `needs-human-check`.
- Add triage rejection reasons so future learned rules have clean inputs.
- Tune deterministic gates so low-value `Minor` test-maintainability and edge-case style
  findings are separated from publishable issues by default.
- Add `.reviewspan/rules/` for repo-specific review policy.
- Add `doctor --deep` for Cursor index readiness, analyzer execution, and graph health.
- Add proposed learned rules from repeated triage outcomes, but keep them human-approved.
- Tune FastAPI, Django, and Next.js TypeScript review profiles against real PRs.
- Run pilot reviews on at least one FastAPI repo, one Django repo, and one Next.js
  TypeScript repo before broader team rollout.
- Test GitHub PR dry-run and publish with `env -u GITHUB_TOKEN gh ...` so local keychain
  auth is used instead of stale environment tokens.
- Add CI, packaging checks, install smoke tests, and public release docs.

## Later

- Add Ollama/Qwen as an optional local judge after deterministic gates are stable.
- Add Gemma or another formatter only if it improves comment quality without weakening evidence gates.
- Add SonarQube or similar analyzers as optional evidence providers.
- Add GitHub Action wrapper.
- Add webhook/daemon mode and dashboard only after CLI-first workflow proves reliable.
