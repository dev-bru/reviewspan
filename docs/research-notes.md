# Research Notes

Reviewspan uses public code-review workflow ideas as references, not as copied prompt text.

## Useful References

- OpenAI `skills` catalog: documents Codex skill packaging, installation, restart requirements, and per-skill licensing. This supports keeping Reviewspan as a bundled skill plus CLI rather than only a standalone script.
- OpenAI `gh-address-comments`: useful pattern for `gh auth` checks, PR comment/thread retrieval, numbered user review, and explicit user confirmation before action.
- Gemini CLI code-review extension: useful pattern for exposing separate local review and PR review commands, with PR metadata passed explicitly.
- CodeRabbit skills: useful pattern for agent-native install paths, CLI auth preflight, severity-grouped findings, and optional fix/re-review loops. Reviewspan should not copy prompt text, but can adopt the product pattern of command + skill + explicit approval.
- Caveman and caveman-review: useful pattern for compact review comments and token-conscious summaries. Reviewspan uses this as a `caveman` persona, not as the default reasoning style.
- Claude Code docs: useful pattern for user/project skills and slash-command style workflows. Reviewspan now installs a Claude-compatible skill bundle for teams that use Claude Code.
- Cursor docs: current CLI command is `cursor-agent`, and persistent workflow instructions belong in rules. Reviewspan now installs a repo-local Cursor rule.
- Superpowers `requesting-code-review`: useful pattern for focused reviewer context and using reviewers as independent quality gates instead of broad chat history.

## Source Links

- OpenAI skills catalog: https://github.com/openai/skills
- CodeRabbit skills: https://github.com/coderabbitai/skills
- Gemini CLI code-review extension: https://github.com/gemini-cli-extensions/code-review
- Caveman: https://github.com/JuliusBrussee/caveman

## License Policy

- Do not copy third-party `SKILL.md` or prompt bodies directly unless the license permits it and attribution is preserved.
- Prefer adapting workflow ideas into Reviewspan-specific language.
- Record any copied or closely derived prompt text before public release.

## Reviewspan Prompt Principles

- Cursor agents perform broad, indexed, repo-aware specialist passes.
- Codex performs low-frequency orchestration, final synthesis, adversarial validation, triage assistance, and publish approval.
- Findings need concrete evidence, a line target, severity, and repo-aware fix guidance.
- Weak, generic, speculative, or style-only findings should be filtered before publishing.
- Token-saving should shorten output, not reduce evidence requirements.
