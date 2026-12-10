"""7. Recovery Agent: coordinates final handover and recovery records ONLY after human admin approval."""

from __future__ import annotations

import logging
from typing import Any

from bson import ObjectId

from app.agents.state import FindItWorkflowState
from app.db.mongodb import get_database
from app.db.repositories import NotificationRepository, RecoveryRecordRepository, parse_object_id
from app.models.documents import utc_now_iso

logger = logging.getLogger("findit.agents.recovery")


async def recovery_agent_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Finalize item recovery and create an audited recovery_records entry after admin approval."""
    admin_review = state.get("admin_review") or {}
    if admin_review.get("status") != "approved" or not admin_review.get("adminId"):
        # Hard safety guard: Recovery Agent must NEVER run without explicit human administrator approval
        logger.warning("Recovery Agent blocked: missing explicit human administrator approval.")
        return {
            "stage": "recovery",
            "status": "failed",
            "errors": ["Recovery Agent requires explicit human administrator approval before handover."],
            "trace": [
                {
                    "agent": "recovery_agent",
                    "stage": "recovery",
                    "status": "error",
                    "summary": "Blocked recovery attempt lacking human administrator approval.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    claim_id = state.get("claim_id")
    if not claim_id or not ObjectId.is_valid(claim_id):
        return {
            "stage": "recovery",
            "status": "failed",
            "errors": ["Recovery Agent missing valid claim_id."],
            "trace": [
                {
                    "agent": "recovery_agent",
                    "stage": "recovery",
                    "status": "error",
                    "summary": "Missing valid claim_id.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    db = get_database()
    claim = await db.claims.find_one({"_id": ObjectId(claim_id)})
    if not claim:
        return {
            "stage": "recovery",
            "status": "failed",
            "errors": [f"Claim {claim_id} not found during recovery."],
            "trace": [
                {
                    "agent": "recovery_agent",
                    "stage": "recovery",
                    "status": "error",
                    "summary": f"Claim {claim_id} not found.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    lost_oid = parse_object_id(claim["lostItemId"])
    found_oid = parse_object_id(claim["foundItemId"])
    match_oid = parse_object_id(claim["matchId"])
    owner_id = str(claim.get("userId") or claim["claimantId"])
    admin_id = str(admin_review["adminId"])
    handover_location = admin_review.get("handoverLocation") or "Campus Security Desk"
    admin_note = admin_review.get("adminNote") or "Verified by campus administrator."

    found_item = await db.items.find_one({"_id": found_oid})
    if found_item and found_item.get("dropoffLocation") and not admin_review.get("handoverLocation"):
        handover_location = str(found_item["dropoffLocation"])

    now = utc_now_iso()
    await db.items.update_many(
        {"_id": {"$in": [lost_oid, found_oid]}},
        {"$set": {"status": "recovered", "updatedAt": now}},
    )
    await db.matches.update_one(
        {"_id": match_oid},
        {"$set": {"status": "resolved"}},
    )

    recovery_repo = RecoveryRecordRepository(db)
    record = await recovery_repo.create_or_get(
        item_id=str(found_oid),
        verified_owner_id=owner_id,
        admin_id=admin_id,
        claim_id=claim_id,
        handover_status="ready_for_pickup",
        handover_location=handover_location,
        notes=admin_note,
    )

    # Notify verified owner with their handover code
    notif_repo = NotificationRepository(db)
    handover_notif = await notif_repo.create(
        user_id=owner_id,
        notif_type="item_recovered",
        title=f"Ready for Handover ({record['recoveryCode']})",
        message=(
            f"Recovery record {record['recoveryCode']} is ready for pickup at {handover_location}. "
            "Present your student ID card to complete handover."
        ),
        link="/my-reports",
    )

    return {
        "stage": "recovery",
        "status": "completed_recovered",
        "recovery_record": record,
        "notifications_sent": [
            {
                "notificationId": handover_notif["id"],
                "userId": owner_id,
                "type": "item_recovered",
            }
        ],
        "trace": [
            {
                "agent": "recovery_agent",
                "stage": "recovery",
                "status": "ok",
                "summary": (
                    f"Created recovery record {record['recoveryCode']} at '{handover_location}' "
                    "and marked matched items as recovered."
                ),
                "timestamp": utc_now_iso(),
            }
        ],
    }
