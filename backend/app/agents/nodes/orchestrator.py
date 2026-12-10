"""1. Orchestrator Agent: coordinates workflow intake, context loading, and conditional routing."""

from __future__ import annotations

import base64
import logging
import uuid
from typing import Any

from bson import ObjectId

from app.agents.state import FindItWorkflowState
from app.db.mongodb import get_database
from app.models.documents import utc_now_iso
from app.services.storage import resolve_uploaded_image

logger = logging.getLogger("findit.agents.orchestrator")


async def orchestrator_intake_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Receive a lost/found report, hydrate MongoDB context, and initialize shared state."""
    workflow_id = state.get("workflow_id") or f"WF-{uuid.uuid4().hex[:10].upper()}"
    thread_id = state.get("thread_id") or workflow_id
    report = dict(state.get("report") or {})
    report_item_id = state.get("report_item_id") or str(report.get("_id") or report.get("id") or "")

    try:
        if not report and report_item_id:
            if not ObjectId.is_valid(report_item_id):
                raise ValueError(f"Invalid report_item_id: {report_item_id!r}")
            db = get_database()
            doc = await db.items.find_one({"_id": ObjectId(report_item_id)})
            if not doc:
                raise ValueError(f"Report {report_item_id} was not found in MongoDB.")
            report = {
                **doc,
                "id": str(doc["_id"]),
                "userId": str(doc.get("userId") or doc.get("reportedBy") or ""),
            }
            report.pop("_id", None)

        if not report:
            raise ValueError("Orchestrator requires either report_item_id or report payload.")

        image_b64 = state.get("image_bytes_b64")
        image_mime = state.get("image_mime_type") or report.get("imageMimeType")

        # Load local uploaded image bytes into base64 if not already supplied
        if not image_b64 and report.get("imageUrl", "").startswith("/api/uploads/"):
            try:
                filename = report["imageUrl"].rsplit("/", 1)[-1]
                path = resolve_uploaded_image(filename)
                image_b64 = base64.b64encode(path.read_bytes()).decode("ascii")
            except Exception as exc:
                logger.warning("Orchestrator could not preload local image for %s: %s", report_item_id, exc)

        report_type = report.get("type") or state.get("report_type") or "lost"
        submitted_by = str(
            state.get("submitted_by_user_id")
            or report.get("reportedBy")
            or report.get("userId")
            or ""
        )

        logger.info(
            "Orchestrator started workflow %s for %s report %s (%s)",
            workflow_id,
            report_type,
            report.get("reportCode", report_item_id),
            report.get("itemName", "Unnamed"),
        )

        return {
            "workflow_id": workflow_id,
            "thread_id": thread_id,
            "stage": "orchestrator_intake",
            "status": "running",
            "report_item_id": report_item_id,
            "report_type": report_type,
            "submitted_by_user_id": submitted_by,
            "report": report,
            "image_bytes_b64": image_b64,
            "image_mime_type": image_mime,
            "trace": [
                {
                    "agent": "orchestrator_agent",
                    "stage": "intake",
                    "status": "ok",
                    "summary": (
                        f"Coordinating {report_type} report '{report.get('itemName', 'Item')}' "
                        f"(image={'present' if image_b64 else 'none'})."
                    ),
                    "timestamp": utc_now_iso(),
                }
            ],
        }
    except Exception as exc:
        logger.exception("Orchestrator intake failed: %s", exc)
        return {
            "workflow_id": workflow_id,
            "thread_id": thread_id,
            "stage": "orchestrator_intake",
            "status": "failed",
            "errors": [f"Orchestrator intake error: {exc}"],
            "trace": [
                {
                    "agent": "orchestrator_agent",
                    "stage": "intake",
                    "status": "error",
                    "summary": str(exc),
                    "timestamp": utc_now_iso(),
                }
            ],
        }


# ---------------------------------------------------------------------------
# Conditional Workflow Transition Predicates (Orchestrator Routing Logic)
# ---------------------------------------------------------------------------


def route_after_intake(state: FindItWorkflowState) -> str:
    if state.get("status") == "failed":
        return "end_failed"
    if state.get("image_bytes_b64") or (state.get("report") or {}).get("imageRecognitionFeatures"):
        return "image_recognition_agent"
    return "description_understanding_agent"


def route_after_matching(state: FindItWorkflowState) -> str:
    matches = state.get("matches") or []
    if len(matches) > 0:
        return "notification_match_agent"
    return "no_matches_end"


def route_after_admin_review(state: FindItWorkflowState) -> str:
    decision = (state.get("admin_review") or {}).get("status", "rejected")
    if decision == "approved":
        return "recovery_agent"
    return "completed_rejected"
