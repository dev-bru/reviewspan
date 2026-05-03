# Reviewspan

CLI-first multi-agent code review orchestration for local branches and GitHub pull
requests.

Reviewspan coordinates Cursor CLI specialist reviewers, deterministic analyzers,
optional `code-review-graph` context, Codex/agent triage, and explicit human approval
before GitHub PR comments are published. It is built for teams that want deeper review
coverage than a single generic AI pass, while keeping review output diff-scoped,
auditable, and safe to publish.

> Status: internal pilot. The CLI is usable for local team trials, but public release
> hardening, CI packaging, and broader framework coverage are still in progress.

## Why Reviewspan

- **Multi-agent review without PR spam:** Cursor specialists review logic/regression,
  security, architecture/conventions, test adequacy, and PR history consistency.
- **Diff-scoped by default:** findings must map to changed lines before triage or publish.
- **Deterministic gates before comments:** Reviewspan suppresses weak, duplicated,
  out-of-diff, low-confidence, or malformed findings.
- **Human approval required:** reviews are reported locally first; publishing only happens
  after triage and an explicit command.
- **Auditable sessions:** every run writes JSON artifacts, a Markdown report, and a
  runtrace outside the reviewed repository.
- **Codex-friendly orchestration:** Codex can stay in a high-value orchestrator and final
  judge role instead of spending tokens on repeated full-repo review passes.

## Current Support

Reviewspan v1 is tuned for:

- Python FastAPI
- Python Django
- Next.js with TypeScript
- Generic fallback mode for other repositories

Framework support is profile-based today. Deeper framework-specific reasoning and more
languages are planned after local pilot validation.

## How It Works

```text
git diff / PR diff
      |
      v
DiffIndex + optional code-review-graph impact
      |
      v
Safe analyzers: ruff, mypy, eslint, tsc when configured
      |
      v
Cursor specialist reviewers in read-only mode
      |
      v
Parser recovery + deterministic gates + duplicate curation
      |
      v
Local report and interactive triage
      |
      v
Optional GitHub PR review publish after approval
```

The reviewed repository is not modified by Reviewspan review commands. Runtime state is
stored outside the repo via `platformdirs`.

## Requirements

Required:

- `uv`
- Cursor CLI with `cursor-agent`
- Git

Required for PR mode and publishing:

- GitHub CLI `gh`
- Valid `gh auth`

Optional:

- Codex CLI for the bundled Codex skill workflow
- Claude Code or Cursor rules as alternate orchestrator instructions
- `code-review-graph` for structured impact context
- Python analyzers: `ruff`, `mypy`
- TypeScript analyzers: `eslint`, `tsc --noEmit`

Reviewspan does not auto-run tests in v1.

## Installation

Install the CLI from a local checkout:

```bash
uv tool install /path/to/reviewspan
```

During local incubation on this machine:

```bash
cd /Users/peter/Brudite/reviewspan
uv tool install . --force --reinstall
hash -r
```

Install the bundled Codex skill:

```bash
reviewspan install-skill
```

Install agent instructions for a specific orchestrator:

```bash
reviewspan setup --orchestrator codex
reviewspan setup --orchestrator claude
reviewspan setup --orchestrator cursor --repo-root /path/to/repo
```

Install all supported orchestrator instructions:

```bash
reviewspan setup --orchestrator all --repo-root /path/to/repo
```

Ask Reviewspan before running missing-tool installers:

```bash
reviewspan setup --orchestrator codex --install-tools
```

Reviewspan prints installer commands and asks before running them. It does not silently
install package-manager or `curl` dependencies.

## Uninstall

Remove Reviewspan-created agent instructions:

```bash
reviewspan uninstall --orchestrator codex
reviewspan uninstall --orchestrator claude
reviewspan uninstall --orchestrator cursor --repo-root /path/to/repo
reviewspan uninstall --orchestrator all --repo-root /path/to/repo
```

This removes only Reviewspan-created skills or rules. It does not uninstall external
tools such as Cursor, Codex, Claude Code, `gh`, or `code-review-graph`.

## Per-Repo Setup

Run this once inside each repository you want to review:

```bash
reviewspan init
reviewspan doctor
reviewspan smoke-test
```

`reviewspan init` writes `.reviewspan.toml` in the target repo:

```toml
profile = "python-fastapi"
use_graph = false
analyzer_timeout_seconds = 30
publish_minor_by_default = false
publish_nitpick_by_default = false
codex_mode = "conserve"
comment_persona = "senior"
review_gates_mode = "strict"
review_gates_min_confidence = 0.75
review_gates_allow_context_lines = false
enabled_analyzers = [
  "ruff",
  "mypy",
]
```

Gate modes:

- `strict`: default for team reviews and publishable findings.
- `balanced`: useful during pilot tuning when reviewers are too conservative.
- `exploratory`: useful for investigation, not for publishing without extra scrutiny.

Publish validation is always strict, regardless of gate mode.

## Local Branch Review

From the repository being reviewed:

```bash
reviewspan review local
```

Reviewspan prompts for the comparison baseline. Example:

```text
Select the local review baseline: develop
Use code-review-graph if available? [y/N]: y
```

The review prints progress for graph preparation, analyzers, Cursor reviewers, curation,
and session persistence. It then displays findings, suppressions, reviewer failures, and
artifact paths.

Inspect sessions:

```bash
reviewspan sessions list
reviewspan sessions show <session-id>
```

Triage findings:

```bash
reviewspan triage <session-id>
```

## GitHub PR Review

Run a PR review:

```bash
reviewspan review pr <number-or-url>
```

Triage and dry-run publish:

```bash
reviewspan triage <session-id>
reviewspan publish <session-id> --dry-run
```

Publish after explicit approval:

```bash
reviewspan publish <session-id>
```

Publishing creates one GitHub PR review containing approved inline comments. If a finding
cannot be mapped to the fresh PR diff, Reviewspan marks it unresolved instead of posting a
vague top-level comment.

## Session Artifacts

Every review session persists:

- `session.json`
- `report.md`
- `raw-findings.json`
- `curated-findings.json`
- `suppressed-findings.json`
- `reviewer-failures.json`
- `analyzer-evidence.json`
- `graph-impact.json`
- `runtrace.ndjson`

All major artifacts include `schema_version = "reviewspan.v1"` and a shared
`review_run_id`, which makes debugging easier when teammates share individual files.

Session statuses:

- `completed`: all expected reviewer work completed.
- `completed_with_warnings`: at least one reviewer failed, but usable findings were
  still processed.
- `failed`: all required reviewers failed or no usable review output survived.

## Codex And Cursor Usage Model

Reviewspan uses Cursor CLI agents for high-volume specialist review work because Cursor
can reuse workspace context and indexing. Codex should remain the orchestrator and final
triage assistant:

- Run setup checks.
- Start review sessions.
- Inspect reports and artifacts.
- Help reject weak or duplicated findings.
- Use `reviewspan codex-brief <session-id>` for a compact adversarial pass.
- Publish only after the user approves.

Generate a compact Codex handoff:

```bash
reviewspan codex-brief <session-id>
```

This is intended for `/codex:adversarial-review` or a manual Codex final pass. It asks
Codex to validate Reviewspan findings, not to re-review the whole repository from
scratch.

## Comment Personas

Publish comments can use different tones:

- `senior`: precise, direct, and codebase-aware. Default.
- `friendly`: softer and collaborative.
- `direct`: short and minimal.
- `caveman`: compact one-line comments for token and PR-noise reduction.

Example:

```bash
reviewspan publish <session-id> --persona friendly --dry-run
```

## Review Policy

- `Major`: likely bug, security issue, integrity risk, or clear production-impact
  regression.
- `Moderate`: meaningful correctness, resilience, or maintainability issue worth fixing
  before merge.
- `Minor`: real but limited-impact issue.
- `Nitpick`: non-blocking clarity or consistency improvement.

Weak, generic, duplicated, or unsupported findings should be rejected during triage.

## Troubleshooting

Check the environment:

```bash
reviewspan doctor
reviewspan smoke-test
```

Check GitHub authentication:

```bash
gh auth status
gh auth login
```

Check Cursor:

```bash
cursor-agent --version
cursor-agent
```

If Cursor auth fails through macOS keychain, re-run Cursor CLI login or use Cursor's API
key flow.

If `code-review-graph` is missing or times out, Reviewspan falls back to git diff scoping
and records the graph status in the session artifacts.

## Development

Install dependencies and run checks:

```bash
uv run --extra dev pytest
uv run --extra dev ruff check .
```

Install the local CLI for manual testing:

```bash
uv tool install . --force --reinstall
hash -r
```

## Roadmap

Now:

- Stabilize local pilot reliability.
- Tune reviewer prompts against real FastAPI, Django, and Next.js PRs.
- Improve graph impact obligations from real repos.
- Add `.reviewspan/rules/` for repo-specific policy.

Later:

- GitHub Action wrapper.
- Local model judge/formatter layer after deterministic gates are stable.
- SonarQube or similar evidence providers.
- Public package release, CI, license, changelog, and contribution guide.

See [docs/status-and-roadmap.md](docs/status-and-roadmap.md) and
[docs/roadmap.md](docs/roadmap.md) for the detailed status and phased plan.

## License

License has not been selected yet. Do not treat this repository as open-source until a
license file is added.
