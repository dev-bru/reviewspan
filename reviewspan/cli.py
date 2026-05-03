"""CLI entrypoint for Reviewspan."""

from __future__ import annotations

import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Annotated, Callable

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table

from reviewspan.codex_bridge import render_codex_brief
from reviewspan.config import ReviewspanConfig, load_config
from reviewspan.diff_index import validate_local_baseline
from reviewspan.github import infer_github_repo, preview_review, publish_review
from reviewspan.models import (
    FindingStatus,
    PublishState,
    ReviewSession,
    SessionMode,
    SessionStatus,
    Severity,
    SuppressionReason,
)
from reviewspan.profiles import detect_framework_profile
from reviewspan.review import run_review
from reviewspan.setup import (
    ORCHESTRATORS,
    build_setup_plan,
    install_code_review_graph_platform,
    install_orchestrator_instructions,
    run_install_command,
    tool_statuses,
    uninstall_orchestrator_instructions,
)
from reviewspan.storage import SessionStore
from reviewspan.tools import (
    check_cursor_auth,
    check_gh_auth,
    detect_cursor_cli,
    detect_tool,
    discover_analyzers,
)

app = typer.Typer(help="Reviewspan CLI")
sessions_app = typer.Typer(help="Inspect and clean persisted review sessions.")
review_app = typer.Typer(help="Run local or PR-based review workflows.")
app.add_typer(sessions_app, name="sessions")
app.add_typer(review_app, name="review")
console = Console()

REVIEWER_LABELS = {
    "logic-regression": "Logic / regression reviewer",
    "security": "Security reviewer",
    "architecture-conventions": "Architecture / conventions reviewer",
    "test-adequacy": "Test adequacy reviewer",
    "pr-history-consistency": "PR history consistency reviewer",
}

SEVERITY_STYLES = {
    Severity.MAJOR: "bold red",
    Severity.MODERATE: "yellow",
    Severity.MINOR: "cyan",
    Severity.NITPICK: "dim",
}

DEFAULT_SKILL_DIR = Path.home() / ".codex" / "skills"
RepoRootInspectOption = Annotated[
    Path | None,
    typer.Option("--repo-root", help="Repository to inspect."),
]
RepoRootReviewOption = Annotated[
    Path | None,
    typer.Option("--repo-root", help="Repository to review."),
]
PublishRepoOption = Annotated[
    str | None,
    typer.Option("--repo", help="GitHub owner/name for the PR repository."),
]
PublishDryRunOption = Annotated[
    bool,
    typer.Option("--dry-run", help="Print the GitHub review payload without publishing."),
]
PublishPersonaOption = Annotated[
    str | None,
    typer.Option("--persona", help="Comment persona: senior, friendly, direct, or caveman."),
]
InstallTargetOption = Annotated[
    Path,
    typer.Option("--target-dir", help="Directory where the bundled skill should be installed."),
]
InitRootOption = Annotated[
    Path | None,
    typer.Option("--repo-root", help="Repository to configure."),
]
UseGraphOption = Annotated[
    bool,
    typer.Option("--graph/--no-graph", help="Enable optional code-review-graph usage by default."),
]
SetupOrchestratorOption = Annotated[
    str,
    typer.Option("--orchestrator", help="codex, claude, cursor, or all."),
]
SetupInstallToolsOption = Annotated[
    bool,
    typer.Option("--install-tools/--no-install-tools", help="Ask before running tool installers."),
]
SetupConfigureGraphOption = Annotated[
    bool,
    typer.Option("--configure-graph/--no-configure-graph", help="Configure code-review-graph MCP."),
]
UninstallConfirmOption = Annotated[
    bool,
    typer.Option("--yes", "-y", help="Skip uninstall confirmation."),
]


def get_session_store() -> SessionStore:
    """Create the default session store."""
    return SessionStore()


def get_embedded_skill_dir() -> Path:
    """Return the bundled Reviewspan skill directory."""
    return Path(__file__).resolve().parent.parent / "skills" / "reviewspan"


def prompt_local_baseline() -> str:
    """Prompt for the local review baseline."""
    return typer.prompt("Select the local review baseline")


def confirm_graph_usage() -> bool:
    """Ask whether code-review-graph should be used when available."""
    return typer.confirm("Use code-review-graph if available?", default=False)


def choose_finding_action(_finding) -> str:
    """Prompt for a triage action for a single finding."""
    return typer.prompt(
        "Action? [approve/reject/edit-severity/edit-body/skip]",
        default="skip",
    )


def render_review_start(mode: SessionMode, target: str, repo_root: Path) -> None:
    """Print a compact review header."""
    console.print(
        Panel.fit(
            f"[bold]Reviewspan {mode.value.upper()} review[/bold]\n"
            f"Target: [cyan]{target}[/cyan]\n"
            f"Repo: {repo_root}",
            border_style="cyan",
        )
    )


def render_review_summary(session: ReviewSession) -> None:
    """Print review findings immediately after the review finishes."""
    render_session_status_summary(session)

    if session.graph_requested:
        graph_state = "used" if session.graph_used else "not used"
        reason = session.graph_reason or "no details"
        console.print(
            Panel.fit(
                f"[bold]Graph:[/bold] {graph_state}\n{reason}",
                title="Graph Context",
                border_style="green" if session.graph_used else "yellow",
            )
        )

    render_analyzer_summary(session)
    render_reviewer_failure_summary(session)

    table = Table(title="Review Findings", show_lines=True)
    table.add_column("Severity", no_wrap=True)
    table.add_column("Location", no_wrap=True)
    table.add_column("Finding")
    table.add_column("Reviewers")

    for finding in session.curated_findings:
        table.add_row(
            f"[{SEVERITY_STYLES[finding.severity]}]{finding.severity.value}[/]",
            f"{finding.path}:{finding.line}",
            f"[bold]{finding.final_title}[/bold]\n{finding.rationale}",
            ", ".join(finding.source_reviewers),
        )

    if session.curated_findings:
        console.print(table)
    else:
        console.print(
            Panel.fit(
                "No curated findings survived the final judge pass.",
                title="Review Findings",
                border_style="green",
            )
        )

    if session.suppressed_findings:
        render_suppression_summary(session)
        suppressed = Table(title="Suppressed Findings", show_header=True)
        suppressed.add_column("Location", no_wrap=True)
        suppressed.add_column("Finding")
        suppressed.add_column("Reason", no_wrap=True)
        for finding in session.suppressed_findings[:10]:
            suppressed.add_row(
                f"{finding.path}:{finding.line}",
                finding.final_title,
                format_suppression_reason(finding.suppression_reason),
            )
        console.print(suppressed)
        if len(session.suppressed_findings) > 10:
            console.print(
                f"[dim]+ {len(session.suppressed_findings) - 10} more suppressed finding(s)[/dim]"
            )

    console.print(
        f"[bold green]Created review session[/bold green] [cyan]{session.id}[/cyan] "
        f"({len(session.curated_findings)} finding(s), "
        f"{len(session.suppressed_findings)} suppressed)"
    )
    store = get_session_store()
    artifact_paths = {
        "session.json": store.path_for(session.id),
        "report.md": store.report_path_for(session.id),
        "runtrace.ndjson": store.runtrace_path_for(session.id),
        "raw-findings.json": store.root / f"{session.id}.raw-findings.json",
        "curated-findings.json": store.root / f"{session.id}.curated-findings.json",
        "suppressed-findings.json": store.root / f"{session.id}.suppressed-findings.json",
        "reviewer-failures.json": store.root / f"{session.id}.reviewer-failures.json",
        "graph-impact.json": store.root / f"{session.id}.graph-impact.json",
        "analyzer-evidence.json": store.analyzer_evidence_path_for(session.id),
    }
    console.print(
        Panel.fit(
            "\n".join(f"{name}: {path}" for name, path in artifact_paths.items()),
            title="Artifacts",
            border_style="blue",
        )
    )


def render_session_status_summary(session: ReviewSession) -> None:
    """Print review status, counts, and run id."""
    style = {
        SessionStatus.COMPLETED: "green",
        SessionStatus.COMPLETED_WITH_WARNINGS: "yellow",
        SessionStatus.FAILED: "red",
    }[session.status]
    warning = ""
    if session.status == SessionStatus.COMPLETED_WITH_WARNINGS:
        warning = "\nSome reviewers failed; available findings were still gated and curated."
    elif session.status == SessionStatus.FAILED:
        warning = "\nAll required reviewers failed or no usable review output survived."
    console.print(
        Panel.fit(
            "\n".join(
                [
                    f"Status: [{style}]{session.status.value}[/]",
                    f"Run ID: {session.review_run_id}",
                    f"Raw findings: {len(session.raw_findings)}",
                    f"Suppressed findings: {len(session.suppressed_findings)}",
                    f"Curated findings: {len(session.curated_findings)}",
                    warning.strip(),
                ]
            ).strip(),
            title="Review Status",
            border_style=style,
        )
    )


def render_reviewer_failure_summary(session: ReviewSession) -> None:
    """Print reviewer failures separately from finding suppressions."""
    if not session.reviewer_failures:
        return
    table = Table(title="Reviewer Failures")
    table.add_column("Reviewer", no_wrap=True)
    table.add_column("Reason", no_wrap=True)
    table.add_column("Details")
    for failure in session.reviewer_failures:
        table.add_row(failure.reviewer, failure.reason, failure.details[:180])
    console.print(table)


def render_suppression_summary(session: ReviewSession) -> None:
    """Print deterministic gate suppression counts."""
    counts = Counter(
        format_suppression_reason(item.suppression_reason)
        for item in session.suppressed_findings
    )
    table = Table(title="Suppression Breakdown")
    table.add_column("Reason", no_wrap=True)
    table.add_column("Count", justify="right")
    for reason, count in sorted(counts.items()):
        table.add_row(reason, str(count))
    console.print(table)


def format_suppression_reason(reason: SuppressionReason | str | None) -> str:
    """Render suppression reasons without Python enum noise."""
    if reason is None:
        return "unknown"
    if isinstance(reason, SuppressionReason):
        return reason.value
    return str(reason).removeprefix("SuppressionReason.").lower()


def render_analyzer_summary(session: ReviewSession) -> None:
    """Print deterministic analyzer status after a review."""
    if not session.analyzer_results:
        return
    table = Table(title="Analyzer Results")
    table.add_column("Tool", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("First output line")
    for result in session.analyzer_results:
        if result.timed_out:
            status = "[yellow]timed out[/yellow]"
        elif result.success:
            status = "[green]passed[/green]"
        else:
            status = "[red]failed[/red]"
        if result.issue_count is not None:
            status = (
                f"{status} ({result.issue_count} total, "
                f"{result.changed_file_issue_count or 0} changed-file, "
                f"{result.changed_line_issue_count or 0} changed-line)"
            )
        first_line = result.output.splitlines()[0] if result.output else "-"
        table.add_row(result.name, status, first_line[:120])
    console.print(table)


def make_review_progress(progress: Progress) -> Callable[[str], None]:
    """Create a Rich progress callback for review execution."""
    tasks: dict[str, int] = {}
    current_stage: str | None = None

    def complete_task(task_key: str) -> None:
        task_id = tasks.get(task_key)
        if task_id is not None:
            progress.update(task_id, completed=1)

    def callback(message: str) -> None:
        nonlocal current_stage
        if message.startswith("cursor:"):
            _prefix, role, state = message.split(":", 2)
            label = REVIEWER_LABELS.get(role, role.replace("-", " ").title())
            key = f"cursor:{role}"
            if key not in tasks:
                tasks[key] = progress.add_task(label, total=1)
            if state == "done":
                progress.update(tasks[key], description=f"{label} [green]done[/green]")
                complete_task(key)
            elif state == "failed":
                progress.update(tasks[key], description=f"{label} [red]failed[/red]")
                complete_task(key)
            else:
                progress.update(tasks[key], description=f"{label} [cyan]running[/cyan]")
            return

        if current_stage is not None:
            complete_task(current_stage)
        current_stage = message
        if message not in tasks:
            tasks[message] = progress.add_task(message, total=1)
        else:
            progress.reset(tasks[message], total=1, completed=0)

    callback.complete = lambda: complete_task(current_stage) if current_stage else None  # type: ignore[attr-defined]
    return callback


@app.command("install-skill")
def install_skill(
    target_dir: InstallTargetOption = DEFAULT_SKILL_DIR,
) -> None:
    """Install the bundled Reviewspan Codex skill."""
    source = get_embedded_skill_dir()
    destination = target_dir / "reviewspan"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination, dirs_exist_ok=True)
    typer.echo(f"Installed skill to {destination}")


@app.command("setup")
def setup(
    orchestrator: SetupOrchestratorOption = "codex",
    install_tools: SetupInstallToolsOption = False,
    configure_graph: SetupConfigureGraphOption = False,
    repo_root: RepoRootInspectOption = None,
) -> None:
    """Run guided setup for Codex, Claude Code, or Cursor."""
    orchestrators = list(ORCHESTRATORS) if orchestrator == "all" else [orchestrator]
    invalid = [item for item in orchestrators if item not in ORCHESTRATORS]
    if invalid:
        typer.echo(f"Unsupported orchestrator: {', '.join(invalid)}")
        raise typer.Exit(code=1)

    active_repo_root = repo_root or Path.cwd()
    for item in orchestrators:
        plan = build_setup_plan(item)
        statuses = tool_statuses(plan)
        console.print(Panel.fit(f"Reviewspan setup: {item}", style="bold cyan"))
        table = Table("Tool", "Status", "Install", "Auth/Run", "Notes")
        for tool in plan.required_tools + plan.optional_tools:
            status = statuses[tool.name]
            state = "ready" if status.available else "missing"
            if not tool.required and not status.available:
                state = "optional missing"
            table.add_row(
                tool.name,
                state,
                "\n".join(tool.install_commands) or "-",
                "\n".join(tool.auth_commands) or "-",
                tool.notes,
            )
        console.print(table)

        destination = install_orchestrator_instructions(
            item,
            get_embedded_skill_dir(),
            repo_root=active_repo_root,
        )
        console.print(f"Installed Reviewspan instructions: [bold]{destination}[/bold]")

        if configure_graph and statuses["code-review-graph"].available:
            result = install_code_review_graph_platform(item)
            state = "configured" if result.returncode == 0 else "failed"
            console.print(f"code-review-graph {item}: {state}")

        if install_tools:
            for tool in plan.required_tools + plan.optional_tools:
                if statuses[tool.name].available or not tool.install_commands:
                    continue
                command = tool.install_commands[0]
                if typer.confirm(f"Run installer for {tool.name}: {command}?", default=False):
                    result = run_install_command(command)
                    state = "ok" if result.returncode == 0 else f"failed ({result.returncode})"
                    console.print(f"{tool.name} install: {state}")


@app.command("uninstall")
def uninstall(
    orchestrator: SetupOrchestratorOption = "codex",
    repo_root: RepoRootInspectOption = None,
    yes: UninstallConfirmOption = False,
) -> None:
    """Remove Reviewspan agent instructions installed by setup."""
    orchestrators = list(ORCHESTRATORS) if orchestrator == "all" else [orchestrator]
    invalid = [item for item in orchestrators if item not in ORCHESTRATORS]
    if invalid:
        typer.echo(f"Unsupported orchestrator: {', '.join(invalid)}")
        raise typer.Exit(code=1)

    if not yes and not typer.confirm(
        "Remove Reviewspan instructions for selected orchestrator(s)?",
        default=False,
    ):
        typer.echo("Uninstall cancelled.")
        return

    active_repo_root = repo_root or Path.cwd()
    for item in orchestrators:
        removed = uninstall_orchestrator_instructions(item, repo_root=active_repo_root)
        typer.echo(f"Removed Reviewspan instructions: {removed}")


@app.command("init")
def init(
    repo_root: InitRootOption = None,
    use_graph: UseGraphOption = False,
) -> None:
    """Create `.reviewspan.toml` for the current repository."""
    active_repo_root = repo_root or Path.cwd()
    profile = detect_framework_profile(active_repo_root)
    config = ReviewspanConfig(
        profile=profile.name,
        use_graph=use_graph,
        enabled_analyzers=profile.recommended_analyzers,
    )
    config.save(active_repo_root)
    typer.echo(f"Created {active_repo_root / '.reviewspan.toml'}")
    typer.echo(f"profile: {profile.name}")


@app.command("doctor")
def doctor(repo_root: RepoRootInspectOption = None) -> None:
    """Check required and optional Reviewspan dependencies."""
    active_repo_root = repo_root or Path.cwd()
    profile = detect_framework_profile(active_repo_root)
    typer.echo(f"profile: {profile.name}")
    for tool_name in ("cursor-agent", "gh", "code-review-graph"):
        status = detect_cursor_cli() if tool_name == "cursor-agent" else detect_tool(tool_name)
        if status.available:
            version = f" ({status.version})" if status.version else ""
            typer.echo(f"{status.name}: available{version}")
        else:
            typer.echo(f"{tool_name}: missing")
            if tool_name == "cursor-agent":
                typer.echo("  fix: install Cursor CLI and run `cursor-agent`")
            elif tool_name == "gh":
                typer.echo("  fix: install GitHub CLI and run `gh auth login`")
            elif tool_name == "code-review-graph":
                typer.echo("  optional: install code-review-graph for richer context")

    gh_auth = check_gh_auth()
    cursor_auth = check_cursor_auth()
    if cursor_auth.available:
        state = "ok" if cursor_auth.success else "failed"
        typer.echo(f"cursor-auth: {state}")
        if cursor_auth.details:
            typer.echo(cursor_auth.details)
        if not cursor_auth.success:
            typer.echo("  fix: run `cursor-agent login` or set CURSOR_API_KEY")
    else:
        typer.echo("cursor-auth: unavailable")
        typer.echo("  fix: install Cursor CLI and run `cursor-agent login`")

    if gh_auth.available:
        state = "ok" if gh_auth.success else "failed"
        typer.echo(f"gh-auth: {state}")
        if gh_auth.details:
            typer.echo(gh_auth.details)
        if not gh_auth.success:
            typer.echo("  fix: run `gh auth login`")
    else:
        typer.echo("gh-auth: unavailable")
        typer.echo("  fix: install GitHub CLI and run `gh auth login`")

    analyzers = discover_analyzers(active_repo_root)
    typer.echo("analyzers:")
    if not analyzers:
        typer.echo("- none detected")
        if profile.recommended_analyzers:
            typer.echo(
                f"recommended for {profile.name}: {', '.join(profile.recommended_analyzers)}"
            )
    for analyzer in analyzers:
        typer.echo(f"- {analyzer.name}: {' '.join(analyzer.command)}")


@app.command("smoke-test")
def smoke_test(repo_root: RepoRootInspectOption = None) -> None:
    """Run setup checks needed before a local team pilot review."""
    active_repo_root = repo_root or Path.cwd()
    profile = detect_framework_profile(active_repo_root)
    config = load_config(active_repo_root)
    cursor = detect_cursor_cli()
    gh = detect_tool("gh")
    cursor_auth = check_cursor_auth()
    gh_auth = check_gh_auth()
    analyzers = discover_analyzers(active_repo_root)

    typer.echo(f"profile: {profile.name}")
    typer.echo(f"codex mode: {config.codex_mode}")
    typer.echo(f"cursor: {'ready' if cursor.available else 'missing'}")
    typer.echo(f"cursor auth: {'ready' if cursor_auth.success else 'failed'}")
    typer.echo(f"gh: {'ready' if gh.available else 'missing'}")
    typer.echo(f"gh auth: {'ready' if gh_auth.success else 'not ready'}")
    typer.echo(f"analyzers: {', '.join(item.name for item in analyzers) or 'none detected'}")
    local_review_ready = cursor.available and cursor_auth.success
    typer.echo(f"local review: {'ready' if local_review_ready else 'blocked'}")
    typer.echo(
        "pr review: "
        f"{'ready' if cursor.available and cursor_auth.success and gh_auth.success else 'blocked'}"
    )


@sessions_app.command("list")
def sessions_list() -> None:
    """List persisted review sessions."""
    sessions = get_session_store().list_sessions()
    if not sessions:
        typer.echo("No sessions found.")
        return

    for session in sessions:
        typer.echo(
            f"{session.id}\t{session.mode.value}\t{session.publish_state.value}\t{session.repo_root}"
        )


@sessions_app.command("show")
def sessions_show(session_id: str) -> None:
    """Show a single session as JSON."""
    session = get_session_store().load(session_id)
    if session is None:
        raise typer.Exit(code=1)
    typer.echo(json.dumps(session.model_dump(mode="json"), indent=2))


@sessions_app.command("cleanup")
def sessions_cleanup() -> None:
    """Remove expired session artifacts."""
    removed = get_session_store().cleanup()
    if not removed:
        typer.echo("No expired sessions removed.")
        return
    typer.echo("Removed sessions:")
    for session_id in removed:
        typer.echo(f"- {session_id}")


@review_app.command("local")
def review_local(
    repo_root: RepoRootReviewOption = None,
) -> None:
    """Review the current branch or working tree against a chosen baseline."""
    execute_local_review(repo_root=repo_root)


@app.command("local", hidden=True)
def local_review_alias(
    action: Annotated[
        str,
        typer.Argument(help="Compatibility alias. Use `review` to run local review."),
    ] = "review",
    repo_root: RepoRootReviewOption = None,
) -> None:
    """Compatibility alias for `reviewspan review local`."""
    if action != "review":
        typer.echo("Unknown local action. Did you mean `reviewspan review local`?")
        raise typer.Exit(code=1)
    typer.echo("Running `reviewspan review local`.")
    execute_local_review(repo_root=repo_root)


def execute_local_review(repo_root: Path | None = None) -> None:
    """Run the local branch review workflow."""
    baseline = prompt_local_baseline()
    active_repo_root = repo_root or Path.cwd()
    try:
        validate_local_baseline(active_repo_root, baseline)
    except RuntimeError as exc:
        typer.echo(str(exc))
        typer.echo("Use `--repo-root` if you launched Reviewspan from another directory.")
        raise typer.Exit(code=1) from exc
    use_graph = confirm_graph_usage()
    cursor_auth = check_cursor_auth()
    if not cursor_auth.success:
        typer.echo("Cursor Agent authentication is required for local review.")
        if cursor_auth.details:
            typer.echo(cursor_auth.details)
        raise typer.Exit(code=1)
    render_review_start(SessionMode.LOCAL, f"baseline {baseline}", active_repo_root)
    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            TimeElapsedColumn(),
            console=console,
            transient=False,
        ) as progress:
            progress_callback = make_review_progress(progress)
            session = run_review(
                repo_root=active_repo_root,
                mode=SessionMode.LOCAL,
                baseline=baseline,
                use_graph=use_graph,
                store=get_session_store(),
                progress=progress_callback,
            )
            progress_callback.complete()  # type: ignore[attr-defined]
    except RuntimeError as exc:
        typer.echo(f"Review failed: {exc}")
        raise typer.Exit(code=1) from exc
    render_review_summary(session)


@review_app.command("pr")
def review_pr(
    pr_ref: str,
    repo_root: RepoRootReviewOption = None,
) -> None:
    """Review an existing pull request."""
    cursor_auth = check_cursor_auth()
    if not cursor_auth.success:
        typer.echo("Cursor Agent authentication is required for PR review.")
        if cursor_auth.details:
            typer.echo(cursor_auth.details)
        raise typer.Exit(code=1)
    auth = check_gh_auth()
    if not auth.success:
        typer.echo(auth.details or "GitHub CLI authentication is required for PR review.")
        raise typer.Exit(code=1)
    use_graph = confirm_graph_usage()
    active_repo_root = repo_root or Path.cwd()
    render_review_start(SessionMode.PR, f"PR {pr_ref}", active_repo_root)
    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            TimeElapsedColumn(),
            console=console,
            transient=False,
        ) as progress:
            progress_callback = make_review_progress(progress)
            session = run_review(
                repo_root=active_repo_root,
                mode=SessionMode.PR,
                pr_ref=pr_ref,
                use_graph=use_graph,
                store=get_session_store(),
                progress=progress_callback,
            )
            progress_callback.complete()  # type: ignore[attr-defined]
    except RuntimeError as exc:
        typer.echo(f"Review failed: {exc}")
        raise typer.Exit(code=1) from exc
    render_review_summary(session)


@app.command("triage")
def triage(session_id: str) -> None:
    """Interactively approve or reject curated findings."""
    store = get_session_store()
    session = store.load(session_id)
    if session is None:
        raise typer.Exit(code=1)

    approved_any = False
    for finding in session.curated_findings:
        action = choose_finding_action(finding).strip().lower()
        if action == "approve":
            finding.status = FindingStatus.APPROVED
        elif action == "reject":
            finding.status = FindingStatus.REJECTED
        elif action == "edit-severity":
            finding.severity = Severity(
                typer.prompt("New severity", default=finding.severity.value)
            )
            finding.status = FindingStatus.APPROVED
        elif action == "edit-body":
            finding.final_title = typer.prompt("Updated title", default=finding.final_title)
            finding.final_body = typer.prompt("Updated body", default=finding.final_body)
            finding.status = FindingStatus.APPROVED

        if finding.status == FindingStatus.APPROVED:
            approved_any = True

    session.publish_state = PublishState.READY if approved_any else PublishState.NOT_READY
    store.save(session)
    typer.echo(f"Updated review session {session.id}")


@app.command("codex-brief")
def codex_brief(session_id: str) -> None:
    """Print a compact Codex adversarial-review handoff for a session."""
    session = get_session_store().load(session_id)
    if session is None:
        raise typer.Exit(code=1)
    typer.echo(render_codex_brief(session))


@app.command("publish")
def publish(
    session_id: str,
    repo: PublishRepoOption = None,
    dry_run: PublishDryRunOption = False,
    persona: PublishPersonaOption = None,
) -> None:
    """Publish approved PR findings as a single GitHub review."""
    store = get_session_store()
    session = store.load(session_id)
    if session is None:
        raise typer.Exit(code=1)

    resolved_repo = repo or infer_github_repo(Path(session.repo_root))
    if resolved_repo is None:
        typer.echo("Unable to infer the GitHub repository. Re-run with --repo <owner/name>.")
        raise typer.Exit(code=1)

    config = load_config(Path(session.repo_root))
    active_persona = persona or config.comment_persona
    if dry_run:
        payload, unresolved = preview_review(session, repo=resolved_repo, persona=active_persona)
        typer.echo(json.dumps({"payload": payload, "unresolved": unresolved}, indent=2))
        return

    updated = publish_review(session, repo=resolved_repo, persona=active_persona)
    store.save(updated)
    typer.echo(f"Published review session {updated.id}")
