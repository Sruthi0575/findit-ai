"""LangGraph StateGraph orchestrating all 7 FindIt AI agents with Human-in-the-Loop interrupts."""

from __future__ import annotations

import logging
from typing import Any

from bson import ObjectId
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.agents.nodes.description_agent import description_understanding_agent_node
from app.agents.nodes.image_agent import image_recognition_agent_node
from app.agents.nodes.matching_agent import matching_agent_node
from app.agents.nodes.notification_agent import (
    notification_admin_queue_node,
    notification_decision_node,
    notification_match_node,
)
from app.agents.nodes.orchestrator import (
    orchestrator_intake_node,
    route_after_admin_review,
    route_after_intake,
    route_after_matching,
)
from app.agents.nodes.recovery_agent import recovery_agent_node
from app.agents.nodes.verification_agent import (
    verification_evaluate_node,
    verification_prepare_node,
)
from app.agents.state import FindItWorkflowState
from app.db.mongodb import get_database
from app.db.repositories import ClaimRepository, parse_object_id
from app.models.documents import utc_now_iso

logger = logging.getLogger("findit.agents.workflow")


async def claimant_answers_gate_node(state: FindItWorkflowState) -> dict[str, Any]:
    """HITL Checkpoint 1: Pause workflow until the claimant submits ownership verification answers."""
    resume_payload = interrupt(
        {
            "checkpoint": "awaiting_claimant_answers",
            "claimId": state.get("claim_id"),
            "matchId": state.get("selected_match_id"),
            "questions": state.get("verification_questions", []),
            "message": "Submit ownership verification answers to proceed to administrator review.",
        }
    )

    answers = resume_payload.get("answers", []) if isinstance(resume_payload, dict) else []
    return {
        "stage": "claimant_answers_received",
        "status": "running",
        "claimant_answers": answers,
        "trace": [
            {
                "agent": "orchestrator_agent",
                "stage": "claimant_answers_gate",
                "status": "ok",
                "summary": f"Received {len(answers)} verification answer(s) from claimant.",
                "timestamp": utc_now_iso(),
            }
        ],
    }


async def admin_approval_gate_node(state: FindItWorkflowState) -> dict[str, Any]:
    """HITL Checkpoint 2: Pause workflow until a human Campus Administrator approves or rejects the claim."""
    assessment = state.get("verification_assessment") or {}
    resume_payload = interrupt(
        {
            "checkpoint": "awaiting_admin_approval",
            "claimId": state.get("claim_id"),
            "claimCode": assessment.get("claimCode"),
            "aiConfidence": assessment.get("aiConfidence"),
            "aiAssessment": assessment.get("aiAssessment"),
            "policyNotice": "AI similarity and verification scores are advisory only and never prove ownership.",
        }
    )

    if not isinstance(resume_payload, dict):
        raise ValueError("Administrator resume payload must be a structured dictionary.")

    decision = str(resume_payload.get("decision", "rejected")).lower()
    if decision not in ("approved", "rejected"):
        raise ValueError("Administrator decision must be 'approved' or 'rejected'.")

    admin_id = str(resume_payload.get("adminId") or "")
    admin_name = str(resume_payload.get("adminName") or "Campus Administrator")
    admin_note = str(resume_payload.get("adminNote") or "").strip()
    handover_location = str(resume_payload.get("handoverLocation") or "Campus Security Desk").strip()

    if not admin_id:
        raise ValueError("Human administrator ID is required to record an approval or rejection.")

    # Persist human administrator decision in MongoDB claims/items/matches
    claim_id = state.get("claim_id")
    if claim_id and ObjectId.is_valid(claim_id):
        db = get_database()
        claim_repo = ClaimRepository(db)
        await claim_repo.record_admin_decision(
            claim_id=claim_id,
            decision=decision,
            admin_name=admin_name,
            admin_note=admin_note or None,
        )
        if decision == "rejected":
            claim_doc = await db.claims.find_one({"_id": ObjectId(claim_id)})
            if claim_doc:
                await db.items.update_many(
                    {
                        "_id": {
                            "$in": [
                                parse_object_id(claim_doc["lostItemId"]),
                                parse_object_id(claim_doc["foundItemId"]),
                            ]
                        },
                        "status": "claim_pending",
                    },
                    {"$set": {"status": "matched", "updatedAt": utc_now_iso()}},
                )
                await db.matches.update_one(
                    {"_id": parse_object_id(claim_doc["matchId"])},
                    {"$set": {"status": "suggested"}},
                )

    return {
        "stage": "admin_review_completed",
        "status": "running",
        "admin_review": {
            "status": decision,
            "adminId": admin_id,
            "adminName": admin_name,
            "adminNote": admin_note,
            "handoverLocation": handover_location,
            "reviewedAt": utc_now_iso(),
        },
        "trace": [
            {
                "agent": "orchestrator_agent",
                "stage": "admin_approval_gate",
                "status": "ok",
                "summary": f"Human administrator '{admin_name}' recorded decision: {decision}.",
                "timestamp": utc_now_iso(),
            }
        ],
    }


def build_findit_multi_agent_graph(checkpointer: Any | None = None):
    """Build and compile the complete 7-agent FindIt AI LangGraph StateGraph."""
    builder = StateGraph(FindItWorkflowState)

    # Register all 7 specialized agent nodes + 2 HITL checkpoints
    builder.add_node("orchestrator_intake", orchestrator_intake_node)
    builder.add_node("image_recognition_agent", image_recognition_agent_node)
    builder.add_node("description_understanding_agent", description_understanding_agent_node)
    builder.add_node("matching_agent", matching_agent_node)
    builder.add_node("notification_match_agent", notification_match_node)
    builder.add_node("verification_prepare_agent", verification_prepare_node)
    builder.add_node("claimant_answers_gate", claimant_answers_gate_node)
    builder.add_node("verification_evaluate_agent", verification_evaluate_node)
    builder.add_node("notification_admin_queue_agent", notification_admin_queue_node)
    builder.add_node("admin_approval_gate", admin_approval_gate_node)
    builder.add_node("notification_decision_agent", notification_decision_node)
    builder.add_node("recovery_agent", recovery_agent_node)

    # Workflow edges and conditional transitions
    builder.add_edge(START, "orchestrator_intake")
    builder.add_conditional_edges(
        "orchestrator_intake",
        route_after_intake,
        {
            "image_recognition_agent": "image_recognition_agent",
            "description_understanding_agent": "description_understanding_agent",
            "end_failed": END,
        },
    )
    builder.add_edge("image_recognition_agent", "description_understanding_agent")
    builder.add_edge("description_understanding_agent", "matching_agent")
    builder.add_conditional_edges(
        "matching_agent",
        route_after_matching,
        {
            "notification_match_agent": "notification_match_agent",
            "no_matches_end": END,
        },
    )
    builder.add_edge("notification_match_agent", "verification_prepare_agent")
    builder.add_edge("verification_prepare_agent", "claimant_answers_gate")
    builder.add_edge("claimant_answers_gate", "verification_evaluate_agent")
    builder.add_edge("verification_evaluate_agent", "notification_admin_queue_agent")
    builder.add_edge("notification_admin_queue_agent", "admin_approval_gate")
    builder.add_edge("admin_approval_gate", "notification_decision_agent")
    builder.add_conditional_edges(
        "notification_decision_agent",
        route_after_admin_review,
        {
            "recovery_agent": "recovery_agent",
            "completed_rejected": END,
        },
    )
    builder.add_edge("recovery_agent", END)

    return builder.compile(checkpointer=checkpointer or MemorySaver())


_COMPILED_GRAPH: Any | None = None


def get_compiled_multi_agent_graph():
    """Singleton compiled LangGraph workflow shared by FastAPI routes."""
    global _COMPILED_GRAPH
    if _COMPILED_GRAPH is None:
        _COMPILED_GRAPH = build_findit_multi_agent_graph(MemorySaver())
    return _COMPILED_GRAPH
