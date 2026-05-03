from __future__ import annotations

import json
import subprocess
from pathlib import Path
from subprocess import CompletedProcess

from reviewspan.analyzers import parse_mypy_locations, parse_ruff_locations, run_analyzers
from reviewspan.cursor_runner import (
    PR_ONLY_ROLE,
    REVIEWER_ROLES,
    build_reviewer_prompt,
    parse_cursor_findings,
    parse_cursor_result,
    run_specialist_reviews,
)
from reviewspan.diff_index import DiffIndex
from reviewspan.models import Severity
from reviewspan.profiles import FASTAPI_PROFILE
from reviewspan.tools import AnalyzerSpec


def test_run_analyzers_captures_timeout(tmp_path: Path) -> None:
    analyzers = [
        AnalyzerSpec(
            name="ruff",
            command=["ruff", "check", "."],
            available=True,
            path="/bin/ruff",
        )
    ]

    def fake_runner(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], timeout=kwargs.get("timeout"))

    results = run_analyzers(tmp_path, analyzers, runner=fake_runner)

    assert len(results) == 1
    assert results[0].name == "ruff"
    assert results[0].timed_out is True
    assert results[0].success is False


def test_run_analyzers_counts_changed_file_and_changed_line_issues(tmp_path: Path) -> None:
    analyzers = [
        AnalyzerSpec(
            name="ruff",
            command=["ruff", "check", "."],
            available=True,
            path="/bin/ruff",
        )
    ]
    diff_index = DiffIndex.from_text(
        """diff --git a/app/service.py b/app/service.py
--- a/app/service.py
+++ b/app/service.py
@@ -9,0 +10,1 @@
+bad_call()
"""
    )

    def fake_runner(*args, **kwargs):
        return CompletedProcess(
            args[0],
            1,
            stdout=(
                "F821 Undefined name `bad_call`\n"
                "  --> app/service.py:10:1\n"
                "F401 unused import\n"
                "  --> app/legacy.py:3:1\n"
            ),
            stderr="",
        )

    results = run_analyzers(
        tmp_path,
        analyzers,
        runner=fake_runner,
        diff_index=diff_index,
    )

    assert results[0].issue_count == 2
    assert results[0].changed_file_issue_count == 1
    assert results[0].changed_line_issue_count == 1


def test_analyzer_location_parsers_handle_ruff_and_mypy_formats() -> None:
    assert parse_ruff_locations("F401 unused\n  --> ./app/service.py:12:4") == [
        ("app/service.py", 12)
    ]
    assert parse_mypy_locations(
        'app/routers/uploads.py: error: Duplicate module named "uploads"'
    ) == [("app/routers/uploads.py", None)]


def test_build_reviewer_prompt_includes_framework_profile_guidance() -> None:
    diff_index = DiffIndex.from_text(
        """diff --git a/app/service.py b/app/service.py
--- a/app/service.py
+++ b/app/service.py
@@ -1,0 +1,1 @@
+record.name
"""
    )
    prompt = build_reviewer_prompt(
        "logic-regression",
        baseline="main",
        pr_ref=None,
        profile=FASTAPI_PROFILE,
        diff_index=diff_index,
        graph_context="Graph impact context:\n- Risk score: 0.80",
    )

    assert "python-fastapi" in prompt
    assert "dependency injection" in prompt
    assert "Return minified JSON only" in prompt
    assert "Changed files:" in prompt
    assert "Graph impact context" in prompt
    assert "Only report findings that target changed RIGHT lines" in prompt


def test_run_specialist_reviews_omits_pr_only_role_for_local_review(tmp_path: Path) -> None:
    payload = {
        "findings": [
            {
                "category": "correctness",
                "severity": "Moderate",
                "confidence": 0.8,
                "path": "app/service.py",
                "line": 12,
                "title": "Missing guard",
                "rationale": "A nullable value is dereferenced.",
                "suggested_fix": "Guard the nullable value before use.",
                "evidence": "service.user.name assumes user exists.",
            }
        ]
    }
    calls: list[list[str]] = []

    def fake_runner(*args, **kwargs):
        command = args[0]
        calls.append(command)
        return CompletedProcess(
            command,
            0,
            stdout=json.dumps({"result": json.dumps(payload)}),
            stderr="",
        )

    findings = run_specialist_reviews(tmp_path, baseline="HEAD", pr_ref=None, runner=fake_runner)

    assert len(calls) == len(REVIEWER_ROLES) - 1
    assert all(command[0] == "cursor-agent" for command in calls)
    assert all("--trust" in command for command in calls)
    assert len(findings) == len(REVIEWER_ROLES) - 1
    assert all(PR_ONLY_ROLE not in " ".join(command) for command in calls)
    assert all(item.severity == Severity.MODERATE for item in findings)


def test_run_specialist_reviews_includes_pr_only_role_for_pr_review(tmp_path: Path) -> None:
    payload = {
        "findings": [
            {
                "category": "correctness",
                "severity": "Moderate",
                "confidence": 0.8,
                "path": "app/service.py",
                "line": 12,
                "title": "Missing guard",
                "rationale": "A nullable value is dereferenced.",
                "suggested_fix": "Guard the nullable value before use.",
                "evidence": "service.user.name assumes user exists.",
            }
        ]
    }
    calls: list[list[str]] = []

    def fake_runner(*args, **kwargs):
        command = args[0]
        calls.append(command)
        return CompletedProcess(
            command,
            0,
            stdout=json.dumps({"result": json.dumps(payload)}),
            stderr="",
        )

    findings = run_specialist_reviews(tmp_path, baseline=None, pr_ref="123", runner=fake_runner)

    assert len(calls) == len(REVIEWER_ROLES)
    assert len(findings) == len(REVIEWER_ROLES)


def test_run_specialist_reviews_records_cursor_failure(tmp_path: Path) -> None:
    def fake_runner(*args, **kwargs):
        return CompletedProcess(
            args[0],
            1,
            stdout="",
            stderr="ERROR: SecItemCopyMatching failed -50\n",
        )

    result = run_specialist_reviews(tmp_path, baseline="HEAD", pr_ref=None, runner=fake_runner)

    assert result.findings == []
    assert len(result.reviewer_failures) == len(REVIEWER_ROLES) - 1
    assert "SecItemCopyMatching" in result.reviewer_failures[0].details


def test_parse_cursor_findings_handles_fenced_json_result() -> None:
    stdout = json.dumps(
        {
            "result": (
                "```json\n"
                '{"findings":[{"category":"correctness","severity":"Moderate",'
                '"confidence":0.8,"path":"app/service.py","line":12,'
                '"title":"Missing guard","rationale":"A nullable value is dereferenced.",'
                '"suggested_fix":"Guard before use.","evidence":"value.name"}]}'
                "\n```"
            )
        }
    )

    findings = parse_cursor_findings("logic-regression", stdout)

    assert len(findings) == 1
    assert findings[0].path == "app/service.py"


def test_parse_cursor_result_accepts_direct_minified_json() -> None:
    stdout = (
        '{"schema_version":"reviewspan.findings.v1","reviewer":"logic-regression",'
        '"findings":[{"category":"correctness","severity":"Moderate",'
        '"confidence":0.8,"path":"app/service.py","line":12,'
        '"title":"Missing guard","rationale":"A nullable value is dereferenced.",'
        '"suggested_fix":"Guard before use.","evidence":"value.name"}]}'
    )

    result = parse_cursor_result("logic-regression", stdout)

    assert len(result.findings) == 1
    assert result.schema_version == "reviewspan.findings.v1"


def test_parse_cursor_findings_raises_useful_error_on_empty_result() -> None:
    stdout = json.dumps({"result": ""})

    try:
        parse_cursor_findings("logic-regression", stdout)
    except RuntimeError as exc:
        assert "logic-regression returned empty output" in str(exc)
    else:
        raise AssertionError("expected empty Cursor result to raise")


def test_parse_cursor_findings_extracts_json_object_from_mixed_text() -> None:
    stdout = json.dumps(
        {
            "result": (
                "I reviewed the diff.\n"
                '{"findings":[{"category":"correctness","severity":"Moderate",'
                '"confidence":0.8,"path":"app/service.py","line":12,'
                '"title":"Missing guard","rationale":"A nullable value is dereferenced.",'
                '"suggested_fix":"Guard before use.","evidence":"value.name"}]}'
                "\nDone."
            )
        }
    )

    findings = parse_cursor_findings("logic-regression", stdout)

    assert len(findings) == 1
    assert findings[0].title == "Missing guard"


def test_parse_cursor_findings_normalizes_confidence_labels() -> None:
    stdout = json.dumps(
        {
            "result": (
                '{"findings":[{"category":"correctness","severity":"Moderate",'
                '"confidence":"High","path":"app/service.py","line":12,'
                '"title":"Missing guard","rationale":"A nullable value is dereferenced.",'
                '"suggested_fix":"Guard before use.","evidence":"value.name"}]}'
            )
        }
    )

    findings = parse_cursor_findings("logic-regression", stdout)

    assert findings[0].confidence == 0.85


def test_parse_cursor_findings_normalizes_diff_side() -> None:
    stdout = json.dumps(
        {
            "result": (
                '{"findings":[{"category":"correctness","severity":"Moderate",'
                '"confidence":0.8,"path":"app/service.py","line":12,"side":"right",'
                '"title":"Missing guard","rationale":"A nullable value is dereferenced.",'
                '"suggested_fix":"Guard before use.","evidence":"value.name"}]}'
            )
        }
    )

    findings = parse_cursor_findings("logic-regression", stdout)

    assert findings[0].side == "RIGHT"


def test_parse_cursor_findings_accepts_evidence_key_typo() -> None:
    stdout = json.dumps(
        {
            "result": (
                '{"findings":[{"category":"persistence_contract","severity":"Minor",'
                '"confidence":0.78,"path":"app/task.py","line":442,"side":"RIGHT",'
                '"title":"Removed calculator changes stored contract",'
                '"rationale":"The calculator call is commented out.",'
                '"suggested_fix":"Add a fixture-backed persistence test.",'
                '"evationale":"calculator commented at app/task.py:442"}]}'
            )
        }
    )

    findings = parse_cursor_findings("test-adequacy", stdout)

    assert len(findings) == 1
    assert findings[0].evidence == "calculator commented at app/task.py:442"


def test_parse_cursor_result_suppresses_unrecoverable_malformed_finding() -> None:
    stdout = json.dumps(
        {
            "result": (
                '{"schema_version":"reviewspan.findings.v1","reviewer":"security",'
                '"findings":[{"category":"security","severity":"Moderate",'
                '"confidence":0.82,"path":"app/service.py","line":12,"side":"RIGHT",'
                '"title":"Missing validation","rationale":"Input validation is missing.",'
                '"suggested_fix":"Validate input before use."}]}'
            )
        }
    )

    result = parse_cursor_result("security", stdout)

    assert result.findings == []
    assert len(result.suppressed_findings) == 1
    assert result.suppressed_findings[0].suppression_reason == "malformed_finding"
    assert result.suppressed_findings[0].source_reviewer == "security"


def test_run_specialist_reviews_records_one_reviewer_failure_and_continues(
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def fake_runner(*args, **kwargs):
        command = args[0]
        prompt = command[2]
        role = prompt.split("Reviewer role: ", 1)[1].splitlines()[0]
        calls.append(role)
        if role == "security":
            return CompletedProcess(
                command,
                0,
                stdout=json.dumps({"result": "Inspecting changed code...\nnot json"}),
                stderr="",
            )
        payload = {
            "schema_version": "reviewspan.findings.v1",
            "reviewer": role,
            "findings": [
                {
                    "category": "correctness",
                    "severity": "Moderate",
                    "confidence": 0.8,
                    "path": "app/service.py",
                    "line": 12,
                    "side": "RIGHT",
                    "title": "Missing guard",
                    "rationale": "A nullable value is dereferenced.",
                    "suggested_fix": "Guard before use.",
                    "evidence": "value.name",
                }
            ],
        }
        return CompletedProcess(command, 0, stdout=json.dumps({"result": json.dumps(payload)}))

    result = run_specialist_reviews(
        tmp_path,
        baseline="HEAD",
        pr_ref=None,
        runner=fake_runner,
    )

    assert "security" in calls
    assert len(result.failures) == 1
    assert result.failures[0].reviewer == "security"
    assert result.failures[0].reason == "non_json_output"
    assert len(result.findings) == len(REVIEWER_ROLES) - 2


def test_build_reviewer_prompt_emphasizes_json_contract() -> None:
    prompt = build_reviewer_prompt(
        "logic-regression",
        baseline="develop",
        pr_ref=None,
        profile=FASTAPI_PROFILE,
    )

    assert "Do not narrate" in prompt
    assert prompt.strip().endswith(
        '{"schema_version":"reviewspan.findings.v1","reviewer":"logic-regression","findings":[]}'
    )
