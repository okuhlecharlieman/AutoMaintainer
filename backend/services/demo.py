"""Deterministic recruiter demo that never calls GitHub or an LLM."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict

from models import (
    AgentMessage,
    AgentRole,
    CodeChange,
    IssueAnalysis,
    IssueSeverity,
    IssueType,
    PipelineEvent,
    PipelineRun,
    PipelineStatus,
    ReviewScore,
    SecurityFinding,
    TestResult,
)

DEMO_REPO_URL = "https://github.com/automaintainer/demo-login-app"
DEMO_ISSUE_NUMBER = 42
DEMO_ISSUE_TITLE = "Login form crashes on empty password submission"
DEMO_ISSUE_BODY = (
    "## Bug Description\n"
    "When a user submits the login form without entering a password, "
    "the application crashes with a 500 error instead of showing a validation message.\n\n"
    "## Expected Behavior\nShow 'Password is required' validation message\n"
)

ORIGINAL_LOGIN = '''export function validateLogin(email: string, password: string) {
  if (!email.includes("@")) {
    throw new Error("Invalid email");
  }
  return { email, password };
}
'''

FIXED_LOGIN = '''export function validateLogin(email: string, password: string) {
  if (!email.includes("@")) {
    return { ok: false, error: "Enter a valid email address" };
  }
  if (!password.trim()) {
    return { ok: false, error: "Password is required" };
  }
  return { ok: true, email, password };
}
'''


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _message(role: AgentRole, content: str, metadata: Dict[str, Any] | None = None) -> AgentMessage:
    return AgentMessage(agent_role=role, content=content, metadata=metadata or {})


async def run_demo_pipeline(engine, pipeline: PipelineRun) -> None:
    """Walk a sample issue through every agent stage using canned, labelled demo data."""
    stages = [
        (PipelineStatus.ANALYZING, AgentRole.ISSUE_ANALYST, "issue_analysis"),
        (PipelineStatus.PLANNING, AgentRole.ARCHITECT, "architecture"),
        (PipelineStatus.DEVELOPING, AgentRole.DEVELOPER, "development"),
        (PipelineStatus.TESTING, AgentRole.QA_TESTER, "testing"),
        (PipelineStatus.SECURITY_SCAN, AgentRole.SECURITY, "security_scan"),
        (PipelineStatus.REVIEWING, AgentRole.REVIEWER, "review"),
        (PipelineStatus.DOCUMENTING, AgentRole.DOCUMENTATION, "documentation"),
    ]

    pipeline.issue_title = pipeline.issue_title or DEMO_ISSUE_TITLE
    pipeline.issue_body = pipeline.issue_body or DEMO_ISSUE_BODY
    pipeline.repo_url = DEMO_REPO_URL
    pipeline.issue_url = f"{DEMO_REPO_URL}/issues/{pipeline.issue_number or DEMO_ISSUE_NUMBER}"
    pipeline.base_branch = "main"
    pipeline.base_sha = "d" * 40

    await engine._emit_event(PipelineEvent(
        pipeline_id=pipeline.id, event_type="phase_start",
        data={"phase": "demo_context", "demo": True},
    ))

    for status, role, phase in stages:
        pipeline.status = status
        pipeline.updated_at = _now()
        await engine._persist_pipeline(pipeline)
        await engine._emit_event(PipelineEvent(
            pipeline_id=pipeline.id, event_type="agent_start",
            agent_role=role, data={"phase": phase, "demo": True},
        ))
        await asyncio.sleep(0.7)
        _apply_stage(pipeline, role)
        pipeline.updated_at = _now()
        await engine._persist_pipeline(pipeline)
        await engine._emit_event(PipelineEvent(
            pipeline_id=pipeline.id, event_type="agent_complete",
            agent_role=role, data={"demo": True, "phase": phase},
        ))

    pipeline.status = PipelineStatus.AWAITING_APPROVAL
    pipeline.updated_at = _now()
    await engine._persist_pipeline(pipeline)
    await engine._emit_event(PipelineEvent(
        pipeline_id=pipeline.id, event_type="awaiting_approval",
        data={
            "pr_title": pipeline.pr_title,
            "review_score": pipeline.review_score.overall if pipeline.review_score else 0,
            "files_changed": len(pipeline.code_changes),
            "demo": True,
        },
    ))


def _apply_stage(pipeline: PipelineRun, role: AgentRole) -> None:
    if role == AgentRole.ISSUE_ANALYST:
        pipeline.analysis = IssueAnalysis(
            issue_id=str(pipeline.issue_number),
            severity=IssueSeverity.HIGH,
            issue_type=IssueType.BUG,
            summary="Empty password submissions throw instead of returning a validation error.",
            requirements=[
                "Reject empty passwords with a readable validation message",
                "Keep valid email/password submissions working",
            ],
            affected_files=["src/auth/validateLogin.ts"],
            reproduction_steps=["Open /login", "Submit with an empty password"],
            estimated_complexity="low",
        )
        pipeline.agent_messages.append(_message(
            role,
            "**Issue analysis complete**\n\n"
            "The login helper throws when the password is empty, so the form returns HTTP 500. "
            "Requirements: keep email checks, reject blank passwords with `Password is required`, "
            "and leave successful sign-in unchanged. Affected file: `src/auth/validateLogin.ts`.",
            metadata={"model": "demo-fixture", "demo": True},
        ))
    elif role == AgentRole.ARCHITECT:
        pipeline.agent_messages.append(_message(
            role,
            "**Architecture plan**\n\n"
            "Keep validation in `validateLogin.ts`. Return `{ ok: false, error }` instead of throwing, "
            "and let the form render the error string. No new dependencies and no API changes.",
            metadata={"model": "demo-fixture", "demo": True},
        ))
    elif role == AgentRole.DEVELOPER:
        pipeline.code_changes = [CodeChange(
            file_path="src/auth/validateLogin.ts",
            original_content=ORIGINAL_LOGIN,
            new_content=FIXED_LOGIN,
            change_type="modify",
            language="typescript",
            diff=(
                "--- a/src/auth/validateLogin.ts\n"
                "+++ b/src/auth/validateLogin.ts\n"
                "@@ -1,6 +1,10 @@\n"
                " export function validateLogin(email: string, password: string) {\n"
                "   if (!email.includes(\"@\")) {\n"
                "-    throw new Error(\"Invalid email\");\n"
                "+    return { ok: false, error: \"Enter a valid email address\" };\n"
                "   }\n"
                "-  return { email, password };\n"
                "+  if (!password.trim()) {\n"
                "+    return { ok: false, error: \"Password is required\" };\n"
                "+  }\n"
                "+  return { ok: true, email, password };\n"
                " }\n"
            ),
        )]
        pipeline.agent_messages.append(_message(
            role,
            "**Code change ready**\n\nUpdated `src/auth/validateLogin.ts` so invalid emails and empty "
            "passwords return a validation object. Successful logins now include `ok: true`.",
            metadata={"model": "demo-fixture", "demo": True},
        ))
    elif role == AgentRole.QA_TESTER:
        pipeline.test_results = [
            TestResult(test_name="rejects_empty_password", passed=True, executed=True, output="Password is required", duration_ms=8),
            TestResult(test_name="rejects_invalid_email", passed=True, executed=True, output="Enter a valid email address", duration_ms=6),
            TestResult(test_name="accepts_valid_login", passed=True, executed=True, output="ok: true", duration_ms=5),
        ]
        pipeline.agent_messages.append(_message(
            role,
            "**Demo checks complete**\n\n3/3 sample checks passed: empty password, invalid email, and a valid login. "
            "These results are labelled demo data and were not run against a live repository.",
            metadata={"model": "demo-fixture", "demo": True},
        ))
    elif role == AgentRole.SECURITY:
        pipeline.security_findings = [SecurityFinding(
            severity="info",
            category="auth",
            description="Validation errors no longer throw, which avoids leaking stack traces to the login form.",
            file_path="src/auth/validateLogin.ts",
            recommendation="Keep returning generic validation messages.",
        )]
        pipeline.agent_messages.append(_message(
            role,
            "**Security scan complete**\n\nNo critical or high findings. Returning a generic validation "
            "message avoids leaking a stack trace to the login form.",
            metadata={"safe": True, "demo": True, "model": "demo-fixture"},
        ))
    elif role == AgentRole.REVIEWER:
        pipeline.review_score = ReviewScore(
            readability=9.0,
            maintainability=8.5,
            security=9.0,
            performance=9.0,
            overall=8.9,
            comments=["The change is small and matches the reported bug."],
            suggestions=["Add a unit test for whitespace-only passwords."],
        )
        pipeline.agent_messages.append(_message(
            role,
            "**Review approved**\n\nOverall score 8.9/10. The change is small, matches the bug, and keeps "
            "the public helper signature stable. Suggestion: add a whitespace-only password test.",
            metadata={"approved": True, "verdict": "approved", "critical_issues": [], "demo": True, "model": "demo-fixture"},
        ))
    elif role == AgentRole.DOCUMENTATION:
        pipeline.pr_title = "Fix login crash when password is empty"
        pipeline.pr_body = (
            "Demo pull request summary.\n\n"
            "Returns a validation error when the password is empty instead of throwing. "
            "Approving this demo does not write to GitHub."
        )
        pipeline.agent_messages.append(_message(
            role,
            "**PR notes drafted**\n\nReady for human approval. After approval this demo shows a sample draft PR link "
            "and still does not write to GitHub.",
            metadata={"model": "demo-fixture", "demo": True},
        ))
