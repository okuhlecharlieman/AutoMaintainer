"""Map pipeline failures to a stage, a clear message, and a suggested fix."""
from __future__ import annotations

from typing import Optional


STAGE_LABELS = {
    "pending": "startup",
    "analyzing": "Analyze",
    "planning": "Plan",
    "developing": "Develop",
    "testing": "Test",
    "security_scan": "Security",
    "reviewing": "Review",
    "documenting": "Document",
    "awaiting_approval": "Approve",
    "approved": "Approve",
}


def classify_pipeline_error(stage: str, error: str, model: Optional[str] = None) -> str:
    text = (error or "").lower()
    stage_label = STAGE_LABELS.get(stage, stage or "pipeline")
    model_bit = f" Model used: {model}." if model and model != "unknown" else ""

    if "rate limit" in text or "429" in text:
        return (
            f"{stage_label} failed because the model was rate limited.{model_bit} "
            "Fix: wait a minute and retry, or switch that agent to another live free model in Settings."
        )
    if "unavailable" in text or "404" in text or "all models failed" in text:
        return (
            f"{stage_label} failed because the selected model is unavailable.{model_bit} "
            "Fix: retry so AutoMaintainer can fall back to a currently listed OpenRouter model, or update LLM_MODELS."
        )
    if "401" in text or "bad credentials" in text or "token expired" in text or "reconnect github" in text:
        return (
            f"{stage_label} failed because the GitHub token is missing or expired.{model_bit} "
            "Fix: sign in with GitHub again, or set a valid GITHUB_TOKEN on the backend."
        )
    if "write access" in text or "not have write" in text or "403" in text:
        return (
            f"{stage_label} failed because the GitHub account cannot write to this repository.{model_bit} "
            "Fix: use a repo you can push to, or grant the signed-in account write access."
        )
    if "checks failed" in text or "tests failed" in text or "repository checks failed" in text:
        return (
            f"{stage_label} failed because repository checks failed.{model_bit} "
            "Fix: inspect the Test Results tab, correct the generated change, and retry."
        )
    if "timed out" in text or "timeout" in text:
        return (
            f"{stage_label} timed out.{model_bit} "
            "Fix: retry the pipeline, or raise the agent timeout in Settings if the model is just slow."
        )
    return (
        f"{stage_label} failed: {error}.{model_bit} "
        "Fix: retry the pipeline. If it fails again, check backend logs for the stage and model named above."
    )
