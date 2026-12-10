import uuid
from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import get_current_user
from app.db.mongodb import get_database
from app.db.repositories import ClaimRepository, NotificationRepository, parse_object_id
from app.models.documents import serialize_claim, serialize_item, serialize_match, utc_now_iso
from app.schemas.schemas import InitiateClaimRequest, SubmitVerificationRequest
from app.services.ai_service import evaluate_ownership_claim, generate_verification_questions

router = APIRouter(prefix="/claims", tags=["Ownership Verification"])


@router.post("/initiate", status_code=status.HTTP_201_CREATED)
async def initiate_claim(
    payload: InitiateClaimRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not ObjectId.is_valid(payload.matchId):
        raise HTTPException(status_code=400, detail="Invalid match ID.")

    db = get_database()
    match_oid = ObjectId(payload.matchId)
    match_doc = await db.matches.find_one({"_id": match_oid})
    if not match_doc:
        raise HTTPException(status_code=404, detail="Match record not found.")

    lost_doc = await db.items.find_one({"_id": parse_object_id(match_doc["lostItemId"])})
    found_doc = await db.items.find_one({"_id": parse_object_id(match_doc["foundItemId"])})
    if not lost_doc or not found_doc:
        raise HTTPException(status_code=404, detail="Associated lost or found item no longer exists.")

    user_oid = parse_object_id(current_user["id"])
    existing = await db.claims.find_one({"matchId": match_oid, "userId": user_oid})
    if existing:
        return {
            "claim": serialize_claim(existing),
            "lostItem": serialize_item(lost_doc, current_user["id"], current_user["role"]),
            "foundItem": serialize_item(found_doc, current_user["id"], current_user["role"]),
            "match": serialize_match(match_doc),
        }

    try:
        question_strings = await generate_verification_questions(lost_doc, found_doc)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    claim_repo = ClaimRepository(db)
    created_claim = await claim_repo.create(
        user_id=current_user["id"],
        claimant_name=current_user["fullName"],
        claimant_email=current_user["email"],
        match_id=payload.matchId,
        lost_item_id=str(lost_doc["_id"]),
        found_item_id=str(found_doc["_id"]),
        questions=[{"id": str(uuid.uuid4()), "question": q, "answer": ""} for q in question_strings],
    )
    await db.matches.update_one({"_id": match_oid}, {"$set": {"status": "claim_initiated"}})

    return {
        "claim": created_claim,
        "lostItem": serialize_item(lost_doc, current_user["id"], current_user["role"]),
        "foundItem": serialize_item(found_doc, current_user["id"], current_user["role"]),
        "match": serialize_match(match_doc),
    }


@router.post("/{claim_id}/verify")
async def submit_verification_answers(
    claim_id: str,
    payload: SubmitVerificationRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not ObjectId.is_valid(claim_id):
        raise HTTPException(status_code=400, detail="Invalid claim ID.")

    db = get_database()
    claim_doc = await db.claims.find_one({"_id": ObjectId(claim_id)})
    if not claim_doc:
        raise HTTPException(status_code=404, detail="Claim not found.")
    claimant_id = str(claim_doc.get("userId") or claim_doc.get("claimantId"))
    if claimant_id != current_user["id"] and current_user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Not authorized to submit answers for this claim.")

    answer_map = {item.id: item.answer.strip() for item in payload.answers}
    updated_questions: list[dict[str, str]] = []
    for q in claim_doc.get("questions", []):
        ans = answer_map.get(q["id"], "")
        if len(ans) < 2:
            raise HTTPException(status_code=400, detail="Please answer all ownership verification questions.")
        updated_questions.append({"id": q["id"], "question": q["question"], "answer": ans})

    lost_doc = await db.items.find_one({"_id": parse_object_id(claim_doc["lostItemId"])})
    found_doc = await db.items.find_one({"_id": parse_object_id(claim_doc["foundItemId"])})
    if not lost_doc or not found_doc:
        raise HTTPException(status_code=404, detail="Associated items could not be found.")

    try:
        evaluation = await evaluate_ownership_claim(lost_doc, found_doc, updated_questions)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    now = utc_now_iso()
    await db.claims.update_one(
        {"_id": claim_doc["_id"]},
        {
            "$set": {
                "questions": updated_questions,
                "aiConfidence": evaluation["confidence"],
                "aiAssessment": evaluation["assessment"],
                "verificationStatus": "submitted",
                "adminReviewStatus": "pending",
                "status": "pending_review",
                "updatedAt": now,
            }
        },
    )
    await db.items.update_many(
        {"_id": {"$in": [lost_doc["_id"], found_doc["_id"]]}},
        {"$set": {"status": "claim_pending", "updatedAt": now}},
    )

    notif_repo = NotificationRepository(db)
    await notif_repo.create(
        user_id=current_user["id"],
        notif_type="claim_submitted",
        title=f"Verification submitted ({claim_doc['claimCode']})",
        message=f'Your answers for "{found_doc["itemName"]}" are queued for campus admin review.',
        link="/my-reports",
    )

    admins = await db.users.find({"role": "admin"}).to_list(length=50)
    for admin in admins:
        await notif_repo.create(
            user_id=str(admin["_id"]),
            notif_type="claim_submitted",
            title=f"New Claim Ready for Review ({claim_doc['claimCode']})",
            message=f'{current_user["fullName"]} submitted verification for "{found_doc["itemName"]}" (AI confidence: {evaluation["confidence"]}%).',
            link="/admin",
        )

    refreshed = await db.claims.find_one({"_id": claim_doc["_id"]})
    return {"claim": serialize_claim(refreshed)}
