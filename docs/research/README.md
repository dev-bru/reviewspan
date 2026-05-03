# Reviewspan Research Notes

This directory is for condensed research inputs that influence Reviewspan design. Keep implementation decisions in `docs/status-and-roadmap.md` and forward-looking work in `docs/roadmap.md`.

Current reliability milestone references:

- Diff-scoped reporting patterns from tools such as reviewdog.
- GitHub PR review APIs requiring valid diff-targeted inline comments.
- Cursor headless CLI as the high-context specialist reviewer backend.
- Graph-aware review systems that turn dependency impact into reviewer obligations rather than raw prompt context.

Out of scope for this milestone:

- Direct copying from external review platforms.
- SonarQube, dashboard, webhook, or broad DevOps platform scope.
- Ollama/Qwen or Gemma judge/formatter layers before deterministic gates and artifacts are stable.
