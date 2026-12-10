"""Shared structured state schema for the FindIt AI LangGraph multi-agent workflow."""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict


class AgentTraceEvent(TypedDict):
    agent: str
    stage: str
    status: Literal["ok", "skipped", "paused", "error"]
    summary: str
    timestamp: str


class ImageAnalysisResult(TypedDict, total=False):
    status: Literal["completed", "skipped", "fallback", "error"]
    primaryCategory: str
    objectCategories: list[str]
    dominantColors: list[str]
    visualFeatures: list[str]
    boundingBoxes: list[dict[str, Any]]
    material: str
    brandOrModel: str
    visualSummary: str
    fallbackUsed: bool


class DescriptionProfile(TypedDict, total=False):
    normalizedCategory: str
    brandOrModel: str
    colorsMentioned: list[str]
    material: str
    locationTokens: list[str]
    temporalContext: str
    distinctiveTraits: list[str]
    keywords: list[str]
    semanticSummary: str
    source: Literal["gemini_nlp", "deterministic_nlp"]


class MatchCandidateResult(TypedDict, total=False):
    matchId: str
    lostItemId: str
    foundItemId: str
    candidateItemId: str
    candidateItemName: str
    imageSimilarityScore: float
    textSimilarityScore: float
    locationScore: float
    dateSimilarityScore: float
    overallMatchScore: int
    matchedAttributes: list[str]
    agentReasoning: str
    ownershipProof: bool  # Always False: similarity is an investigative signal only


class VerificationAssessment(TypedDict, total=False):
    claimId: str
    claimCode: str
    aiConfidence: int
    aiAssessment: str
    advisoryOnly: bool  # Always True: requires explicit human administrator decision
    requiresHumanApproval: bool


class AdminReviewDecision(TypedDict, total=False):
    status: Literal["pending", "approved", "rejected"]
    adminId: str
    adminName: str
    adminNote: str
    handoverLocation: str
    reviewedAt: str


class FindItWorkflowState(TypedDict, total=False):
    """Structured state passed across all 7 FindIt AI LangGraph agents."""

    workflow_id: str
    thread_id: str
    stage: str
    status: Literal[
        "running",
        "no_matches_found",
        "awaiting_claimant_answers",
        "awaiting_admin_approval",
        "completed_recovered",
        "completed_rejected",
        "failed",
    ]

    # Triggering report context
    report_item_id: str
    report_type: Literal["lost", "found"]
    submitted_by_user_id: str
    report: dict[str, Any]
    image_bytes_b64: str | None
    image_mime_type: str | None

    # Agent outputs (structured communication bus)
    image_analysis: ImageAnalysisResult
    description_profile: DescriptionProfile
    matches: list[MatchCandidateResult]
    selected_match_id: str | None

    # Ownership verification & HITL state
    claim_id: str | None
    claimant_user_id: str | None
    verification_questions: list[dict[str, str]]
    claimant_answers: list[dict[str, str]]
    verification_assessment: VerificationAssessment
    admin_review: AdminReviewDecision

    # Notification & recovery outputs
    notifications_sent: Annotated[list[dict[str, Any]], operator.add]
    recovery_record: dict[str, Any] | None

    # Append-only structured audit trail & error log
    trace: Annotated[list[AgentTraceEvent], operator.add]
    errors: Annotated[list[str], operator.add]
