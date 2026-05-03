# Reviewspan Roadmap

## Now

- Stabilize reliability for local team pilots.
- Persist auditable artifacts for every run.
- Keep reviewer failures separate from finding suppressions.
- Gate all findings before triage.
- Use structured `GraphImpact` instead of raw graph prompt stuffing.
- Validate fresh PR diff coordinates before publishing.

## Next

- Add `.reviewspan/rules/` for repo-specific review policy.
- Add `doctor --deep` for Cursor index readiness, analyzer execution, and graph health.
- Add triage rejection reasons and proposed learned rules.
- Tune FastAPI, Django, and Next.js TypeScript review profiles against real PRs.
- Add CI, packaging checks, install smoke tests, and public release docs.

## Later

- Add Ollama/Qwen as an optional local judge after deterministic gates are stable.
- Add Gemma or another formatter only if it improves comment quality without weakening evidence gates.
- Add SonarQube or similar analyzers as optional evidence providers.
- Add GitHub Action wrapper.
- Add webhook/daemon mode and dashboard only after CLI-first workflow proves reliable.
