"""Session storage helpers for Reviewspan."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from reviewspan.models import (
    SCHEMA_VERSION,
    AnalyzerEvidence,
    PublishState,
    ReviewSession,
    utc_now,
)
from reviewspan.paths import get_sessions_dir
from reviewspan.reports import render_markdown_report


class SessionStore:
    """Persist and clean up review sessions outside the working repository."""

    def __init__(
        self,
        root: Path | None = None,
        now_fn: Callable[[], datetime] = utc_now,
        completed_ttl: timedelta = timedelta(hours=24),
        abandoned_ttl: timedelta = timedelta(days=7),
    ) -> None:
        self.root = root or get_sessions_dir()
        self.now_fn = now_fn
        self.completed_ttl = completed_ttl
        self.abandoned_ttl = abandoned_ttl
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, session_id: str) -> Path:
        """Return the JSON path for a persisted session."""
        return self.root / f"{session_id}.json"

    def save(self, session: ReviewSession) -> None:
        """Persist a session to disk."""
        path = self.path_for(session.id)
        path.write_text(session.model_dump_json(indent=2), encoding="utf-8")
        self.report_path_for(session.id).write_text(
            render_markdown_report(session),
            encoding="utf-8",
        )
        self.suppressed_path_for(session.id).write_text(
            session.model_dump_json(
                include={"suppressed_findings"},
                indent=2,
            ),
            encoding="utf-8",
        )
        self._write_json_artifact(
            session,
            "raw-findings",
            {"raw_findings": [item.model_dump(mode="json") for item in session.raw_findings]},
        )
        self._write_json_artifact(
            session,
            "curated-findings",
            {
                "curated_findings": [
                    item.model_dump(mode="json") for item in session.curated_findings
                ]
            },
        )
        self._write_json_artifact(
            session,
            "suppressed-findings",
            {
                "suppressed_findings": [
                    item.model_dump(mode="json") for item in session.suppressed_findings
                ]
            },
        )
        self._write_json_artifact(
            session,
            "reviewer-failures",
            {
                "reviewer_failures": [
                    item.model_dump(mode="json") for item in session.reviewer_failures
                ]
            },
        )
        self.analyzer_evidence_path_for(session.id).write_text(
            AnalyzerEvidence(
                review_run_id=session.review_run_id,
                session_id=session.id,
                results=session.analyzer_results,
            ).model_dump_json(indent=2),
            encoding="utf-8",
        )
        self._write_json_artifact(
            session,
            "graph-impact",
            {
                "graph_impact": (
                    session.graph_impact.model_dump(mode="json")
                    if session.graph_impact is not None
                    else None
                )
            },
        )
        self.runtrace_path_for(session.id).write_text(
            "\n".join(item.model_dump_json() for item in session.runtrace)
            + ("\n" if session.runtrace else ""),
            encoding="utf-8",
        )

    def load(self, session_id: str) -> ReviewSession | None:
        """Load a session from disk if present."""
        path = self.path_for(session_id)
        if not path.exists():
            return None
        return ReviewSession.model_validate_json(path.read_text(encoding="utf-8"))

    def report_path_for(self, session_id: str) -> Path:
        """Return the Markdown report path for a session."""
        return self.root / f"{session_id}.md"

    def suppressed_path_for(self, session_id: str) -> Path:
        """Return the suppressed findings artifact path."""
        return self.root / f"{session_id}.suppressed.json"

    def analyzer_evidence_path_for(self, session_id: str) -> Path:
        """Return the analyzer evidence artifact path."""
        return self.root / f"{session_id}.analyzer-evidence.json"

    def runtrace_path_for(self, session_id: str) -> Path:
        """Return the runtrace artifact path."""
        return self.root / f"{session_id}.runtrace.ndjson"

    def list_sessions(self) -> list[ReviewSession]:
        """Return all persisted sessions ordered by most recent update first."""
        sessions = [
            ReviewSession.model_validate_json(path.read_text(encoding="utf-8"))
            for path in self._session_json_paths()
        ]
        return sorted(sessions, key=lambda item: item.updated_at, reverse=True)

    def cleanup(self) -> list[str]:
        """Remove expired sessions and return their ids."""
        removed: list[str] = []
        now = self.now_fn()
        for path in self._session_json_paths():
            session = ReviewSession.model_validate_json(path.read_text(encoding="utf-8"))
            age = now - session.updated_at
            ttl = (
                self.completed_ttl
                if session.publish_state == PublishState.PUBLISHED
                else self.abandoned_ttl
            )
            if age > ttl:
                path.unlink()
                self.report_path_for(session.id).unlink(missing_ok=True)
                self.suppressed_path_for(session.id).unlink(missing_ok=True)
                for artifact in self._artifact_paths_for(session.id):
                    artifact.unlink(missing_ok=True)
                removed.append(session.id)
        return sorted(removed)

    def _session_json_paths(self) -> list[Path]:
        return [
            path
            for path in self.root.glob("*.json")
            if not any(path.name.endswith(suffix) for suffix in self._artifact_suffixes())
        ]

    def _write_json_artifact(
        self,
        session: ReviewSession,
        artifact_name: str,
        payload: dict[str, object],
    ) -> None:
        base = {
            "schema_version": SCHEMA_VERSION,
            "review_run_id": session.review_run_id,
            "session_id": session.id,
        }
        base.update(payload)
        self.root.joinpath(f"{session.id}.{artifact_name}.json").write_text(
            json.dumps(base, indent=2),
            encoding="utf-8",
        )

    def _artifact_suffixes(self) -> tuple[str, ...]:
        return (
            ".suppressed.json",
            ".raw-findings.json",
            ".curated-findings.json",
            ".suppressed-findings.json",
            ".reviewer-failures.json",
            ".analyzer-evidence.json",
            ".graph-impact.json",
        )

    def _artifact_paths_for(self, session_id: str) -> list[Path]:
        return [
            self.root / f"{session_id}.raw-findings.json",
            self.root / f"{session_id}.curated-findings.json",
            self.root / f"{session_id}.suppressed-findings.json",
            self.root / f"{session_id}.reviewer-failures.json",
            self.root / f"{session_id}.analyzer-evidence.json",
            self.root / f"{session_id}.graph-impact.json",
            self.root / f"{session_id}.runtrace.ndjson",
        ]
