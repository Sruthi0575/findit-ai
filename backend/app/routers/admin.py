from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException

from app.core.security import require_admin
from app.db.mongodb import get_database
from app.db.repositories import (
    ClaimRepository,
    NotificationRepository,
    RecoveryRecordRepository,
    parse_object_id,
)
from app.models.documents import serialize_claim, serialize_item, serialize_match, utc_now_iso
from app.schemas.schemas import AdminClaimDecisionRequest

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.get("/stats")
async def get_admin_stats(_admin: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    db = get_database()
    total_reports = await db.items.count_documents({})
    total_lost = await db.items.count_documents({"type": "lost"})
    total_found = await db.items.count_documents({"type": "found"})
    recovered_items = await db.items.count_documents({"status": "recovered"})
    pending_claims = await db.claims.count_documents({"status": "pending_review"})
    total_users = await db.users.count_documents({})
    active_matches = await db.matches.count_documents({})
    recovery_records = await db.recovery_records.count_documents({})
    recovery_rate = round((recovered_items / total_reports) * 100) if total_reports > 0 else 0

    return {
        "stats": {
            "totalReports": total_reports,
            "totalLost": total_lost,
            "totalFound": total_found,
            "pendingClaims": pending_claims,
            "recoveredItems": recovered_items,
            "recoveryRecords": recovery_records,
            "recoveryRate": recovery_rate,
            "totalUsers": total_users,
            "activeMatches": active_matches,
        }
    }


@router.get("/claims")
async def list_admin_claims(admin_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    db = get_database()
    docs = await db.claims.find({}).sort("createdAt", -1).to_list(length=200)
    enriched: list[dict[str, Any]] = []
    for doc in docs:
        lost_doc = await db.items.find_one({"_id": parse_object_id(doc["lostItemId"])})
        found_doc = await db.items.find_one({"_id": parse_object_id(doc["foundItemId"])})
        match_doc = await db.matches.find_one({"_id": parse_object_id(doc["matchId"])})
        item = serialize_claim(doc)
        item["lostItem"] = serialize_item(lost_doc, admin_user["id"], "admin") if lost_doc else None
        item["foundItem"] = serialize_item(found_doc, admin_user["id"], "admin") if found_doc else None
        item["match"] = serialize_match(match_doc) if match_doc else None
        enriched.append(item)
    return {"claims": enriched}


@router.patch("/claims/{claim_id}/decision")
async def decide_claim(
    claim_id: str,
    payload: AdminClaimDecisionRequest,
    admin_user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    if not ObjectId.is_valid(claim_id):
        raise HTTPException(status_code=400, detail="Invalid claim ID.")

    db = get_database()
    claim_doc = await db.claims.find_one({"_id": ObjectId(claim_id)})
    if not claim_doc:
        raise HTTPException(status_code=404, detail="Claim record not found.")

    note = payload.adminNote.strip() or None
    claim_repo = ClaimRepository(db)
    updated_claim = await claim_repo.record_admin_decision(
        claim_id=claim_id,
        decision=payload.decision,
        admin_name=admin_user["fullName"],
        admin_note=note,
    )

    now = utc_now_iso()
    lost_oid = parse_object_id(claim_doc["lostItemId"])
    found_oid = parse_object_id(claim_doc["foundItemId"])
    match_oid = parse_object_id(claim_doc["matchId"])
    found_doc = await db.items.find_one({"_id": found_oid})
    item_label = found_doc["itemName"] if found_doc else "item"
    dropoff = found_doc.get("dropoffLocation", "Campus Security Desk") if found_doc else "Campus Security Desk"

    recovery_record = None
    if payload.decision == "approved":
        await db.items.update_many(
            {"_id": {"$in": [lost_oid, found_oid]}},
            {"$set": {"status": "recovered", "updatedAt": now}},
        )
        await db.matches.update_one({"_id": match_oid}, {"$set": {"status": "resolved"}})
        recovery_repo = RecoveryRecordRepository(db)
        recovery_record = await recovery_repo.create_or_get(
            item_id=str(found_oid),
            verified_owner_id=str(claim_doc.get("userId") or claim_doc["claimantId"]),
            admin_id=admin_user["id"],
            claim_id=claim_id,
            handover_status="ready_for_pickup",
            handover_location=dropoff,
            notes=note,
        )
    else:
        await db.items.update_many(
            {"_id": {"$in": [lost_oid, found_oid]}, "status": "claim_pending"},
            {"$set": {"status": "matched", "updatedAt": now}},
        )
        await db.matches.update_one({"_id": match_oid}, {"$set": {"status": "suggested"}})

    notif_repo = NotificationRepository(db)
    await notif_repo.create(
        user_id=str(claim_doc.get("userId") or claim_doc["claimantId"]),
        notif_type="claim_approved" if payload.decision == "approved" else "claim_rejected",
        title=(
            f"Ownership Approved ({claim_doc['claimCode']})"
            if payload.decision == "approved"
            else f"Claim Not Approved ({claim_doc['claimCode']})"
        ),
        message=(
            f'Your claim for "{item_label}" was approved. Pick up at {dropoff}.'
            if payload.decision == "approved"
            else f'Your claim for "{item_label}" was declined by campus administration.'
        )
        + (f" Note: {note}" if note else ""),
        link="/my-reports",
    )

    return {"claim": updated_claim, "recoveryRecord": recovery_record}


@router.patch("/items/{item_id}/recover")
async def mark_item_recovered(
    item_id: str,
    admin_user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    if not ObjectId.is_valid(item_id):
        raise HTTPException(status_code=400, detail="Invalid item ID.")
    db = get_database()
    updated = await db.items.find_one_and_update(
        {"_id": ObjectId(item_id)},
        {"$set": {"status": "recovered", "updatedAt": utc_now_iso()}},
        return_document=True,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Item report not found.")

    recovery_repo = RecoveryRecordRepository(db)
    recovery_record = await recovery_repo.create_or_get(
        item_id=item_id,
        verified_owner_id=str(updated.get("userId") or updated["reportedBy"]),
        admin_id=admin_user["id"],
        handover_status="handed_over",
        handover_location=updated.get("dropoffLocation") or "Campus Security Desk",
        notes="Marked recovered directly by campus administrator.",
    )
    return {
        "item": serialize_item(updated, admin_user["id"], "admin"),
        "recoveryRecord": recovery_record,
    }


@router.get("/recovered")
async def list_recovered_items(admin_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    db = get_database()
    docs = (
        await db.items.find({"status": "recovered"}, {"imageEmbedding": 0, "textEmbedding": 0})
        .sort("updatedAt", -1)
        .to_list(length=200)
    )
    recovery_repo = RecoveryRecordRepository(db)
    records = await recovery_repo.list_enriched()
    return {
        "items": [serialize_item(d, admin_user["id"], "admin") for d in docs],
        "recoveryRecords": records,
    }
