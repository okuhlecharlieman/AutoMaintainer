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
        await asyncio.sleep(0.05)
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
            "**Issue analysis complete**\n\nThe login helper throws on a missing password. "
            "The fix should return a validation error instead of crashing the form.",
        ))
    elif role == AgentRole.ARCHITECT:
        pipeline.agent_messages.append(_message(
            role,
            "**Architecture plan**\n\nKeep validation in `validateLogin.ts`. "
            "Return `{ ok: false, error }` rather than throwing, and leave the form submit path unchanged.",
        ))
    elif role == AgentRole.DEVELOPER:
        pipeline.code_changes = [CodeChange(
            file_path="src/auth/validateLogin.ts",
            original_content=ORIGINAL_LOGIN,
            new_content=FIXED_LOGIN,
            change_type="modify",
            language="typescript",
            diff="-  throw new Error(\"Invalid email\");\n+  return { ok: false, error: \"Password is required\" };",
        )]
        pipeline.agent_messages.append(_message(
            role,
            "**Code change ready**\n\nUpdated `src/auth/validateLogin.ts` so empty passwords "
            "return `Password is required` instead of throwing.",
        ))
    elif role == AgentRole.QA_TESTER:
        pipeline.test_results = [TestResult(
            test_name="demo_fixture_checks",
            passed=True,
            executed=True,
            output="Demo fixture checks passed. This is sample data, not a live repository test run.",
            duration_ms=12,
        )]
        pipeline.agent_messages.append(_message(
            role,
            "**Demo checks complete**\n\nFixture tests passed for empty-password and valid-login cases. "
            "These results are labelled demo data.",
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
            "**Security scan complete**\n\nNo critical or high findings in the sample change.",
            metadata={"safe": True, "demo": True},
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
            "**Review approved**\n\nOverall score 8.9/10. Safe to present for human approval.",
            metadata={"approved": True, "verdict": "approved", "critical_issues": [], "demo": True},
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
            "**PR notes drafted**\n\nReady for human approval. Demo mode will not open a real GitHub pull request.",
        ))
