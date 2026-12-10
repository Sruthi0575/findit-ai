"""6. Notification Agent: delivers match, review-queue, and decision updates via MongoDB & FCM."""

from __future__ import annotations

import logging
from typing import Any

from bson import ObjectId

from app.agents.state import FindItWorkflowState
from app.db.mongodb import get_database
from app.db.repositories import NotificationRepository
from app.models.documents import utc_now_iso

logger = logging.getLogger("findit.agents.notification")


async def notification_match_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Notify relevant users when the Matching Agent identifies candidate matches."""
    matches = state.get("matches") or []
    if not matches:
        return {
            "stage": "notification_match",
            "trace": [
                {
                    "agent": "notification_agent",
                    "stage": "notification_match",
                    "status": "skipped",
                    "summary": "No matches to notify.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    db = get_database()
    notif_repo = NotificationRepository(db)
    sent: list[dict[str, Any]] = []
    errors: list[str] = []

    for match in matches[:5]:
        try:
            lost_doc = await db.items.find_one({"_id": ObjectId(match["lostItemId"])})
            found_doc = await db.items.find_one({"_id": ObjectId(match["foundItemId"])})
            if not lost_doc:
                continue

            owner_id = str(lost_doc.get("userId") or lost_doc["reportedBy"])
            notif = await notif_repo.create(
                user_id=owner_id,
                notif_type="match_found",
                title=f"Potential Match Detected ({match['overallMatchScore']}%)",
                message=(
                    f"Possible match between '{lost_doc.get('itemName')}' and "
                    f"'{(found_doc or {}).get('itemName', 'Found item')}'. "
                    "Complete ownership verification to submit a claim for administrator review."
                ),
                link=f"/verify/{match['matchId']}",
            )
            sent.append({"notificationId": notif["id"], "userId": owner_id, "type": "match_found"})
        except Exception as exc:
            logger.warning("Notification Agent failed notifying match %s: %s", match.get("matchId"), exc)
            errors.append(f"Notification match error: {exc}")

    return {
        "stage": "notification_match",
        "notifications_sent": sent,
        "errors": errors,
        "trace": [
            {
                "agent": "notification_agent",
                "stage": "notification_match",
                "status": "ok",
                "summary": f"Dispatched {len(sent)} match alert notification(s) via MongoDB/FCM.",
                "timestamp": utc_now_iso(),
            }
        ],
    }


async def notification_admin_queue_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Notify claimant and campus administrators that a claim is ready for human-in-the-loop review."""
    assessment = state.get("verification_assessment") or {}
    claimant_id = state.get("claimant_user_id")
    claim_code = assessment.get("claimCode", "CLAIM")
    confidence = assessment.get("aiConfidence", 0)

    db = get_database()
    notif_repo = NotificationRepository(db)
    sent: list[dict[str, Any]] = []

    if claimant_id and ObjectId.is_valid(claimant_id):
        notif = await notif_repo.create(
            user_id=claimant_id,
            notif_type="claim_submitted",
            title=f"Ownership Verification Submitted ({claim_code})",
            message="Your verification answers have been queued for human campus administrator review.",
            link="/my-reports",
        )
        sent.append({"notificationId": notif["id"], "userId": claimant_id, "type": "claim_submitted"})

    admins = await db.users.find({"role": "admin"}).to_list(length=50)
    for admin_doc in admins:
        admin_id = str(admin_doc["_id"])
        notif = await notif_repo.create(
            user_id=admin_id,
            notif_type="claim_submitted",
            title=f"Admin Approval Required ({claim_code})",
            message=(
                f"Ownership claim {claim_code} is awaiting your review "
                f"(advisory AI alignment: {confidence}%)."
            ),
            link="/admin",
        )
        sent.append({"notificationId": notif["id"], "userId": admin_id, "type": "admin_review_required"})

    return {
        "stage": "notification_admin_queue",
        "notifications_sent": sent,
        "trace": [
            {
                "agent": "notification_agent",
                "stage": "notification_admin_queue",
                "status": "ok",
                "summary": f"Notified claimant and {len(admins)} administrator(s) for HITL review.",
                "timestamp": utc_now_iso(),
            }
        ],
    }


async def notification_decision_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Notify the claimant after a human administrator approves or rejects the ownership claim."""
    admin_review = state.get("admin_review") or {}
    decision = admin_review.get("status", "rejected")
    claimant_id = state.get("claimant_user_id")
    claim_code = (state.get("verification_assessment") or {}).get("claimCode", "CLAIM")
    admin_note = admin_review.get("adminNote") or ""
    handover_location = admin_review.get("handoverLocation") or "Campus Security Desk"

    db = get_database()
    notif_repo = NotificationRepository(db)
    sent: list[dict[str, Any]] = []

    if claimant_id and ObjectId.is_valid(claimant_id):
        is_approved = decision == "approved"
        title = f"Ownership Approved ({claim_code})" if is_approved else f"Claim Declined ({claim_code})"
        message = (
            f"A campus administrator approved your claim. Coordinate handover at {handover_location} with your campus ID."
            if is_approved
            else "A campus administrator could not confirm ownership from the submitted answers."
        )
        if admin_note:
            message = f"{message} Admin note: {admin_note}"

        notif = await notif_repo.create(
            user_id=claimant_id,
            notif_type="claim_approved" if is_approved else "claim_rejected",
            title=title,
            message=message,
            link="/my-reports",
        )
        sent.append({"notificationId": notif["id"], "userId": claimant_id, "type": notif["type"]})

    return {
        "stage": "notification_decision",
        "status": "running" if decision == "approved" else "completed_rejected",
        "notifications_sent": sent,
        "trace": [
            {
                "agent": "notification_agent",
                "stage": "notification_decision",
                "status": "ok",
                "summary": f"Sent administrator '{decision}' decision update to claimant.",
                "timestamp": utc_now_iso(),
            }
        ],
    }
