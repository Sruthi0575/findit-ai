from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.security import get_current_user
from app.db.mongodb import get_database
from app.db.repositories import MatchRepository, parse_object_id
from app.models.documents import serialize_item, serialize_match, utc_now_iso
from app.schemas.schemas import RunMatchRequest
from app.services.ai_service import run_multi_agent_matching

router = APIRouter(prefix="/matches", tags=["AI Matching"])


@router.get("")
async def list_matches(
    minConfidence: int = Query(default=0, ge=0, le=100),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_database()
    match_docs = (
        await db.matches.find({"overallMatchScore": {"$gte": minConfidence}})
        .sort("overallMatchScore", -1)
        .to_list(length=100)
    )

    enriched: list[dict[str, Any]] = []
    for doc in match_docs:
        lost_doc = await db.items.find_one({"_id": parse_object_id(doc["lostItemId"])})
        found_doc = await db.items.find_one({"_id": parse_object_id(doc["foundItemId"])})
        if not lost_doc or not found_doc:
            continue

        claim_query: dict[str, Any] = {"matchId": doc["_id"]}
        if current_user["role"] != "admin":
            claim_query["userId"] = parse_object_id(current_user["id"])
        existing_claim = await db.claims.find_one(claim_query)

        item = serialize_match(doc)
        item["lostItem"] = serialize_item(lost_doc, current_user["id"], current_user["role"])
        item["foundItem"] = serialize_item(found_doc, current_user["id"], current_user["role"])
        item["claimId"] = str(existing_claim["_id"]) if existing_claim else None
        item["claimStatus"] = existing_claim["status"] if existing_claim else None
        enriched.append(item)

    return {"matches": enriched}


@router.post("/run")
async def trigger_ai_matching(
    payload: RunMatchRequest,
    _current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_database()
    lost_query: dict[str, Any] = {"type": "lost", "status": {"$ne": "recovered"}}
    if payload.itemId:
        if not ObjectId.is_valid(payload.itemId):
            raise HTTPException(status_code=400, detail="Invalid itemId provided.")
        lost_query["_id"] = ObjectId(payload.itemId)

    lost_items = (
        await db.items.find(lost_query, {"imageEmbedding": 0, "textEmbedding": 0})
        .sort("createdAt", -1)
        .to_list(length=6)
    )
    found_items = await db.items.find(
        {"type": "found", "status": {"$ne": "recovered"}},
        {"imageEmbedding": 0, "textEmbedding": 0},
    ).to_list(length=20)

    if not lost_items or not found_items:
        return {
            "matchesCreated": 0,
            "message": "Both lost and found reports are required to run AI cross-matching.",
        }

    match_repo = MatchRepository(db)
    matches_created = 0
    try:
        for lost_doc in lost_items:
            evaluations = await run_multi_agent_matching(lost_doc, found_items)
            for ev in evaluations:
                lost_id = str(lost_doc["_id"])
                found_id = ev["candidateId"]
                await match_repo.upsert_match(
                    lost_item_id=lost_id,
                    found_item_id=found_id,
                    image_similarity_score=ev["visualScore"],
                    text_similarity_score=ev["visualScore"],
                    location_score=ev["contextScore"],
                    date_similarity_score=ev["contextScore"],
                    overall_match_score=ev["matchPercentage"],
                    matched_attributes=ev["matchedAttributes"],
                    agent_reasoning=ev["agentReasoning"],
                )
                matches_created += 1
                await db.items.update_many(
                    {"_id": {"$in": [ObjectId(lost_id), ObjectId(found_id)]}, "status": "open"},
                    {"$set": {"status": "matched", "updatedAt": utc_now_iso()}},
                )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "matchesCreated": matches_created,
        "message": (
            f"Multi-agent scan identified {matches_created} candidate match(es)."
            if matches_created > 0
            else "Scan completed. No high-confidence matches detected yet."
        ),
    }
