from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.core.security import get_current_user
from app.db.mongodb import get_database
from app.db.repositories import (
    ItemRepository,
    MatchRepository,
    NotificationRepository,
    parse_object_id,
)
from app.models.documents import serialize_claim, serialize_item, utc_now_iso
from app.schemas.schemas import VALID_CATEGORIES
from app.services.ai_service import analyze_item_with_vision_agent, run_multi_agent_matching
from app.services.clip_similarity_service import extract_clip_embedding_for_image
from app.services.storage import resolve_uploaded_image, save_validated_image
from app.services.text_matching_service import generate_text_embedding
from app.services.vision_service import analyze_uploaded_photo

router = APIRouter(tags=["Lost & Found Reports"])


async def _create_report(
    item_type: str,
    itemName: str,
    description: str,
    category: str,
    date: str,
    time: str,
    location: str,
    dropoffLocation: str,
    hiddenDetail: str,
    image: UploadFile | None,
    current_user: dict[str, Any],
) -> dict[str, Any]:
    if len(itemName.strip()) < 2:
        raise HTTPException(status_code=400, detail="Item name must be at least 2 characters.")
    if len(description.strip()) < 10:
        raise HTTPException(status_code=400, detail="Description must be at least 10 characters.")
    if category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid item category selected.")

    image_url: str | None = None
    image_mime: str | None = None
    image_bytes: bytes | None = None
    if image is not None and image.filename:
        image_url, image_mime, image_bytes = await save_validated_image(image)

    visual_intelligence = None
    image_recognition_features = None
    image_embedding: list[float] | None = None
    text_embedding: list[float] | None = None
    ai_warning: str | None = None

    if image_bytes and image_mime:
        try:
            image_recognition_features = await analyze_uploaded_photo(
                image_bytes=image_bytes,
                image_mime_type=image_mime,
                hint_description=description.strip(),
                item_name=itemName.strip(),
                location=location.strip(),
            )
        except Exception as exc:
            ai_warning = f"YOLO image recognition skipped: {exc}"

        try:
            clip_data = await extract_clip_embedding_for_image(
                image_bytes=image_bytes,
                image_mime_type=image_mime,
                yolo_features=image_recognition_features,
                use_yolo_crop=True,
            )
            image_embedding = clip_data["embedding"]
        except Exception as exc:
            ai_warning = ai_warning or f"CLIP embedding generation skipped: {exc}"

    try:
        visual_intelligence = await analyze_item_with_vision_agent(
            item_name=itemName.strip(),
            description=description.strip(),
            category=category,
            location=location.strip(),
            image_bytes=image_bytes,
            image_mime_type=image_mime,
        )
    except Exception as exc:
        ai_warning = ai_warning or str(exc)

    try:
        text_emb_data = await generate_text_embedding(
            {
                "itemName": itemName.strip(),
                "description": description.strip(),
                "category": category,
                "location": location.strip(),
                "color": (visual_intelligence or {}).get("primaryColor")
                or ((image_recognition_features or {}).get("visualAttributes") or {}).get("primaryColor")
                or "",
                "brand": (visual_intelligence or {}).get("brandOrLogo") or "",
                "features": list((visual_intelligence or {}).get("distinctiveFeatures") or []),
            }
        )
        text_embedding = text_emb_data["embedding"]
    except Exception as exc:
        ai_warning = ai_warning or f"Sentence Transformers text embedding skipped: {exc}"

    db = get_database()
    item_repo = ItemRepository(db)
    notif_repo = NotificationRepository(db)
    match_repo = MatchRepository(db)

    doc = await item_repo.create(
        user_id=current_user["id"],
        reporter_name=current_user["fullName"],
        reporter_email=current_user["email"],
        item_type=item_type,
        item_name=itemName,
        description=description,
        category=category,
        location=location,
        date=date.strip()[:30],
        time=time.strip()[:30],
        dropoff_location=(dropoffLocation.strip()[:160] or "Campus Security Desk")
        if item_type == "found"
        else None,
        hidden_detail=hiddenDetail.strip()[:400] or None,
        image_url=image_url,
        image_mime_type=image_mime,
        visual_intelligence=visual_intelligence,
        image_recognition_features=image_recognition_features,
        image_embedding=image_embedding,
        text_embedding=text_embedding,
    )

    await notif_repo.create(
        user_id=current_user["id"],
        notif_type="report_created",
        title=f"{'Lost' if item_type == 'lost' else 'Found'} report filed ({doc['reportCode']})",
        message=f'"{doc["itemName"]}" at {doc["location"]} has been indexed for AI matching.',
        link="/my-reports",
    )

    opposite_type = "found" if item_type == "lost" else "lost"
    candidates = await db.items.find(
        {"type": opposite_type, "status": {"$ne": "recovered"}},
        {"imageEmbedding": 0, "textEmbedding": 0},
    ).to_list(length=12)

    matches_found_count = 0
    if candidates:
        try:
            evaluations = await run_multi_agent_matching(doc, candidates)
            for ev in evaluations:
                lost_id = str(doc["_id"]) if item_type == "lost" else ev["candidateId"]
                found_id = str(doc["_id"]) if item_type == "found" else ev["candidateId"]
                saved_match = await match_repo.upsert_match(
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
                matches_found_count += 1
                await db.items.update_many(
                    {"_id": {"$in": [ObjectId(lost_id), ObjectId(found_id)]}, "status": "open"},
                    {"$set": {"status": "matched", "updatedAt": utc_now_iso()}},
                )
                lost_doc = await db.items.find_one({"_id": ObjectId(lost_id)})
                found_doc = await db.items.find_one({"_id": ObjectId(found_id)})
                if lost_doc:
                    await notif_repo.create(
                        user_id=str(lost_doc.get("userId") or lost_doc["reportedBy"]),
                        notif_type="match_found",
                        title=f"AI Match Found ({ev['matchPercentage']}%)",
                        message=f'Potential match between "{lost_doc["itemName"]}" and "{found_doc["itemName"] if found_doc else "Found item"}".',
                        link=f"/verify/{saved_match['id']}",
                    )
        except Exception as exc:
            ai_warning = ai_warning or str(exc)

    return {
        "item": serialize_item(doc, current_user["id"], current_user["role"]),
        "matchesFoundCount": matches_found_count,
        "aiWarning": ai_warning,
    }


@router.post("/items/lost", status_code=status.HTTP_201_CREATED)
async def create_lost_report(
    itemName: str = Form(...),
    description: str = Form(...),
    category: str = Form(...),
    date: str = Form(...),
    time: str = Form(...),
    location: str = Form(...),
    hiddenDetail: str = Form(default=""),
    image: UploadFile | None = File(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _create_report(
        "lost", itemName, description, category, date, time, location, "", hiddenDetail, image, current_user
    )


@router.post("/items/found", status_code=status.HTTP_201_CREATED)
async def create_found_report(
    itemName: str = Form(...),
    description: str = Form(...),
    category: str = Form(...),
    date: str = Form(...),
    time: str = Form(...),
    location: str = Form(...),
    dropoffLocation: str = Form(default="Campus Security Desk"),
    hiddenDetail: str = Form(default=""),
    image: UploadFile | None = File(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return await _create_report(
        "found",
        itemName,
        description,
        category,
        date,
        time,
        location,
        dropoffLocation,
        hiddenDetail,
        image,
        current_user,
    )


@router.get("/items")
async def list_items(
    type: str = Query(default="all"),
    category: str = Query(default="all"),
    status_filter: str = Query(default="all", alias="status"),
    search: str = Query(default=""),
    sort: str = Query(default="newest"),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_database()
    item_repo = ItemRepository(db)
    items = await item_repo.search(
        viewer_id=current_user["id"],
        viewer_role=current_user["role"],
        item_type=type,
        category=category if category in VALID_CATEGORIES else "all",
        status_filter=status_filter,
        search=search,
        sort=sort,
    )

    total_lost = await db.items.count_documents({"type": "lost"})
    total_found = await db.items.count_documents({"type": "found"})
    active_matches = await db.matches.count_documents({"status": {"$nin": ["dismissed", "resolved"]}})
    recovered_count = await db.items.count_documents({"status": "recovered"})

    return {
        "items": items,
        "summary": {
            "totalLost": total_lost,
            "totalFound": total_found,
            "activeMatches": active_matches,
            "recoveredCount": recovered_count,
        },
    }


@router.get("/items/my-reports")
async def get_my_reports(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    db = get_database()
    user_id = current_user["id"]
    user_oid = parse_object_id(user_id)

    my_items = (
        await db.items.find(
            {"$or": [{"userId": user_oid}, {"reportedBy": user_id}]},
            {"imageEmbedding": 0, "textEmbedding": 0},
        )
        .sort("createdAt", -1)
        .to_list(length=200)
    )
    my_claims = (
        await db.claims.find({"$or": [{"userId": user_oid}, {"claimantId": user_id}]})
        .sort("createdAt", -1)
        .to_list(length=200)
    )

    enriched_claims: list[dict[str, Any]] = []
    for c in my_claims:
        lost_doc = await db.items.find_one({"_id": parse_object_id(c["lostItemId"])})
        found_doc = await db.items.find_one({"_id": parse_object_id(c["foundItemId"])})
        claim_data = serialize_claim(c)
        claim_data["lostItem"] = serialize_item(lost_doc, user_id, current_user["role"]) if lost_doc else None
        claim_data["foundItem"] = serialize_item(found_doc, user_id, current_user["role"]) if found_doc else None
        enriched_claims.append(claim_data)

    return {
        "items": [serialize_item(d, user_id, current_user["role"]) for d in my_items],
        "claims": enriched_claims,
    }


@router.delete("/items/{item_id}")
async def delete_item(
    item_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    if not ObjectId.is_valid(item_id):
        raise HTTPException(status_code=400, detail="Invalid report ID.")
    db = get_database()
    doc = await db.items.find_one({"_id": ObjectId(item_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Item report not found.")
    owner_id = str(doc.get("userId") or doc.get("reportedBy"))
    if owner_id != current_user["id"] and current_user["role"] != "admin":
        raise HTTPException(status_code=403, detail="You do not have permission to delete this report.")

    item_repo = ItemRepository(db)
    await item_repo.delete_with_cascade(item_id)
    return {"message": "Report deleted successfully."}


@router.get("/uploads/{filename}")
async def serve_uploaded_image(filename: str) -> FileResponse:
    resolved = resolve_uploaded_image(filename)
    return FileResponse(
        path=resolved,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )
