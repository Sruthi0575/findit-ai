"""FastAPI router exposing the 7-agent LangGraph workflow with Human-in-the-Loop checkpoints."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, status
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.agents.workflow import get_compiled_multi_agent_graph
from app.core.security import get_current_user, require_admin
from app.db.mongodb import get_database
from app.models.documents import utc_now_iso

logger = logging.getLogger("findit.routers.agents")

router = APIRouter(prefix="/agents", tags=["Multi-Agent Workflows"])


class StartWorkflowRequest(BaseModel):
    reportItemId: str = Field(..., min_length=24, max_length=24, description="MongoDB ObjectId of the lost or found item report.")


class VerificationAnswerItem(BaseModel):
    id: str = Field(..., min_length=1, max_length=100)
    answer: str = Field(..., min_length=2, max_length=600)


class SubmitAnswersRequest(BaseModel):
    answers: list[VerificationAnswerItem] = Field(..., min_length=1, max_length=5)


class AdminDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    adminNote: str = Field(default="", max_length=500)
    handoverLocation: str = Field(default="Campus Security Desk", max_length=160)


def _extract_interrupt_payload(result: dict[str, Any]) -> dict[str, Any] | None:
    raw = result.get("__interrupt__")
    if not raw:
        return None
    first = raw[0] if isinstance(raw, (list, tuple)) and len(raw) > 0 else raw
    value = getattr(first, "value", first)
    return value if isinstance(value, dict) else {"checkpoint": str(value)}


def _sanitize_workflow_response(
    thread_id: str,
    state: dict[str, Any],
    pending_interrupt: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return structured agent state without ever exposing raw image bytes or confidential finder notes."""
    report = dict(state.get("report") or {})
    report.pop("hiddenDetail", None)

    return {
        "workflowId": state.get("workflow_id", thread_id),
        "threadId": thread_id,
        "stage": state.get("stage", "unknown"),
        "status": state.get("status", "running"),
        "reportItemId": state.get("report_item_id"),
        "reportType": state.get("report_type"),
        "submittedByUserId": state.get("submitted_by_user_id"),
        "imageAnalysis": state.get("image_analysis"),
        "descriptionProfile": state.get("description_profile"),
        "matches": state.get("matches", []),
        "selectedMatchId": state.get("selected_match_id"),
        "claimId": state.get("claim_id"),
        "claimantUserId": state.get("claimant_user_id"),
        "verificationQuestions": state.get("verification_questions", []),
        "verificationAssessment": state.get("verification_assessment"),
        "adminReview": state.get("admin_review"),
        "notificationsSent": state.get("notifications_sent", []),
        "recoveryRecord": state.get("recovery_record"),
        "pendingInterrupt": pending_interrupt,
        "trace": state.get("trace", []),
        "errors": state.get("errors", []),
    }


async def _persist_workflow_snapshot(
    thread_id: str,
    sanitized: dict[str, Any],
) -> None:
    db = get_database()
    now = utc_now_iso()
    await db.agent_workflows.update_one(
        {"threadId": thread_id},
        {
            "$set": {
                "workflowId": sanitized["workflowId"],
                "stage": sanitized["stage"],
                "status": sanitized["status"],
                "reportItemId": sanitized.get("reportItemId"),
                "submittedByUserId": sanitized.get("submittedByUserId"),
                "claimantUserId": sanitized.get("claimantUserId"),
                "claimId": sanitized.get("claimId"),
                "selectedMatchId": sanitized.get("selectedMatchId"),
                "snapshot": sanitized,
                "updatedAt": now,
            },
            "$setOnInsert": {
                "threadId": thread_id,
                "createdAt": now,
            },
        },
        upsert=True,
    )


@router.post("/workflows/run", status_code=status.HTTP_201_CREATED)
async def start_multi_agent_workflow(
    payload: StartWorkflowRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Launch the 7-agent LangGraph workflow for a submitted lost or found report."""
    if not ObjectId.is_valid(payload.reportItemId):
        raise HTTPException(status_code=400, detail="Invalid reportItemId.")

    db = get_database()
    item_doc = await db.items.find_one({"_id": ObjectId(payload.reportItemId)})
    if not item_doc:
        raise HTTPException(status_code=404, detail="Item report not found.")

    owner_id = str(item_doc.get("userId") or item_doc.get("reportedBy"))
    if owner_id != current_user["id"] and current_user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Only the reporter or an administrator can launch this workflow.")

    thread_id = f"WF-{uuid.uuid4().hex[:12].upper()}"
    graph = get_compiled_multi_agent_graph()
    config = {"configurable": {"thread_id": thread_id}}

    result = await graph.ainvoke(
        {
            "workflow_id": thread_id,
            "thread_id": thread_id,
            "report_item_id": payload.reportItemId,
            "submitted_by_user_id": owner_id,
            "trace": [],
            "errors": [],
            "notifications_sent": [],
        },
        config=config,
    )

    pending_interrupt = _extract_interrupt_payload(result)
    sanitized = _sanitize_workflow_response(thread_id, result, pending_interrupt)
    await _persist_workflow_snapshot(thread_id, sanitized)
    return {"workflow": sanitized}


@router.post("/workflows/{thread_id}/submit-answers")
async def submit_verification_answers(
    thread_id: str,
    payload: SubmitAnswersRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Resume HITL Checkpoint 1 with claimant verification answers and pause for Admin approval."""
    db = get_database()
    record = await db.agent_workflows.find_one({"threadId": thread_id})
    if not record:
        raise HTTPException(status_code=404, detail="Workflow thread not found.")

    claimant_id = record.get("claimantUserId") or record.get("submittedByUserId")
    if current_user["role"] != "admin" and current_user["id"] != claimant_id:
        raise HTTPException(status_code=403, detail="Only the verified claimant or an administrator can submit answers.")

    graph = get_compiled_multi_agent_graph()
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = graph.get_state(config)
    if not snapshot or not snapshot.next:
        raise HTTPException(status_code=409, detail="Workflow is not currently paused awaiting verification answers.")

    result = await graph.ainvoke(
        Command(resume={"answers": [a.model_dump() for a in payload.answers]}),
        config=config,
    )

    pending_interrupt = _extract_interrupt_payload(result)
    sanitized = _sanitize_workflow_response(thread_id, result, pending_interrupt)
    await _persist_workflow_snapshot(thread_id, sanitized)
    return {"workflow": sanitized}


@router.post("/workflows/{thread_id}/admin-decision")
async def submit_admin_decision(
    thread_id: str,
    payload: AdminDecisionRequest,
    admin_user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Resume HITL Checkpoint 2 with an authenticated Campus Administrator's approval or rejection."""
    db = get_database()
    record = await db.agent_workflows.find_one({"threadId": thread_id})
    if not record:
        raise HTTPException(status_code=404, detail="Workflow thread not found.")

    graph = get_compiled_multi_agent_graph()
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = graph.get_state(config)
    if not snapshot or not snapshot.next:
        raise HTTPException(status_code=409, detail="Workflow is not paused awaiting administrator approval.")

    result = await graph.ainvoke(
        Command(
            resume={
                "decision": payload.decision,
                "adminId": admin_user["id"],
                "adminName": admin_user["fullName"],
                "adminNote": payload.adminNote,
                "handoverLocation": payload.handoverLocation,
            }
        ),
        config=config,
    )

    pending_interrupt = _extract_interrupt_payload(result)
    sanitized = _sanitize_workflow_response(thread_id, result, pending_interrupt)
    await _persist_workflow_snapshot(thread_id, sanitized)
    return {"workflow": sanitized}


@router.get("/workflows/{thread_id}")
async def get_workflow_state(
    thread_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Inspect a LangGraph workflow's current state, pending checkpoint, and agent audit trace."""
    db = get_database()
    record = await db.agent_workflows.find_one({"threadId": thread_id})
    if not record:
        raise HTTPException(status_code=404, detail="Workflow thread not found.")

    allowed_users = {record.get("submittedByUserId"), record.get("claimantUserId")}
    if current_user["role"] != "admin" and current_user["id"] not in allowed_users:
        raise HTTPException(status_code=403, detail="You do not have permission to view this workflow.")

    return {"workflow": record["snapshot"]}


@router.get("/workflows")
async def list_workflows(_admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Admin-only list of recent multi-agent LangGraph workflow runs."""
    db = get_database()
    docs = await db.agent_workflows.find().sort("updatedAt", -1).to_list(length=100)
    return {"workflows": [doc["snapshot"] for doc in docs if doc.get("snapshot")]}
