"""FastAPI endpoints for CLIP + PyTorch Image Similarity Matching integrated with YOLO and MongoDB."""

from __future__ import annotations

import logging
from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.security import get_current_user
from app.db.mongodb import get_database
from app.db.repositories import MatchRepository, parse_object_id
from app.models.documents import utc_now_iso
from app.services.clip_similarity_service import (
    CLIPModelError,
    OWNERSHIP_SAFETY_NOTICE,
    compare_lost_and_found_matrices,
    extract_clip_embedding_for_image,
    rank_candidate_embeddings,
)
from app.services.storage import resolve_uploaded_image, save_validated_image

logger = logging.getLogger("findit.routers.similarity")

router = APIRouter(prefix="/similarity", tags=["Image Similarity Matching"])


class BatchMatchRequest(BaseModel):
    lostItemIds: list[str] | None = Field(default=None, max_length=50)
    foundItemIds: list[str] | None = Field(default=None, max_length=50)
    minCosineSimilarity: float | None = Field(default=None, ge=0.0, le=1.0)
    topK: int = Field(default=20, ge=1, le=100)
    persistMatches: bool = Field(default=True)
    useYoloCrop: bool = Field(default=True)


async def _ensure_item_embedding(
    db: Any,
    item_doc: dict[str, Any],
    *,
    use_yolo_crop: bool = True,
) -> tuple[list[float] | None, str | None]:
    """Return existing MongoDB CLIP embedding or lazily compute it from the stored image file."""
    existing = item_doc.get("imageEmbedding")
    if isinstance(existing, list) and len(existing) > 0:
        return existing, None

    image_url = str(item_doc.get("imageUrl") or "")
    if not image_url:
        return None, "missing_image"

    if not image_url.startswith("/api/uploads/"):
        return None, "remote_image_without_cached_embedding"

    try:
        filename = image_url.rsplit("/", 1)[-1]
        img_path = resolve_uploaded_image(filename)
        image_bytes = img_path.read_bytes()
    except Exception:
        return None, "missing_image_file"

    try:
        result = await extract_clip_embedding_for_image(
            image_bytes,
            image_mime_type=item_doc.get("imageMimeType") or "image/jpeg",
            yolo_features=item_doc.get("imageRecognitionFeatures"),
            use_yolo_crop=use_yolo_crop,
        )
        embedding = result["embedding"]
        now = utc_now_iso()
        await db.items.update_one(
            {"_id": item_doc["_id"]},
            {
                "$set": {
                    "imageEmbedding": embedding,
                    "embeddingMeta": {
                        "model": result["model"],
                        "dimension": result["dimension"],
                        "yoloCropApplied": result["yoloCropApplied"],
                        "generatedAt": now,
                    },
                    "updatedAt": now,
                }
            },
        )
        return embedding, None
    except CLIPModelError:
        raise
    except Exception as exc:
        logger.warning("Failed generating CLIP embedding for item %s: %s", item_doc.get("_id"), exc)
        return None, f"embedding_error:{exc}"


@router.post("/embed", status_code=status.HTTP_201_CREATED)
async def generate_image_embedding(
    image: UploadFile = File(...),
    itemId: str | None = Form(default=None),
    useYoloCrop: bool = Form(default=True),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Validate an uploaded image, extract its CLIP embedding (with optional YOLO crop), and store it in MongoDB."""
    if not image or not image.filename:
        raise HTTPException(status_code=400, detail="An image file (JPEG, PNG, or WebP) is required.")

    db = get_database()
    item_oid: ObjectId | None = None
    existing_yolo: dict[str, Any] | None = None

    if itemId:
        if not ObjectId.is_valid(itemId):
            raise HTTPException(status_code=400, detail="Invalid itemId.")
        item_oid = ObjectId(itemId)
        item_doc = await db.items.find_one({"_id": item_oid})
        if not item_doc:
            raise HTTPException(status_code=404, detail="Target item report not found.")
        owner_id = str(item_doc.get("userId") or item_doc.get("reportedBy"))
        if owner_id != current_user["id"] and current_user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Not authorized to update embeddings for this item.")
        existing_yolo = item_doc.get("imageRecognitionFeatures")

    image_url, image_mime, image_bytes = await save_validated_image(image)

    try:
        emb_result = await extract_clip_embedding_for_image(
            image_bytes,
            image_mime_type=image_mime,
            yolo_features=existing_yolo,
            use_yolo_crop=useYoloCrop,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except CLIPModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    now = utc_now_iso()
    record = {
        "userId": parse_object_id(current_user["id"]),
        "itemId": item_oid,
        "imageUrl": image_url,
        "imageMimeType": image_mime,
        "model": emb_result["model"],
        "dimension": emb_result["dimension"],
        "yoloCropApplied": emb_result["yoloCropApplied"],
        "yoloDetectedCategory": emb_result.get("yoloDetectedCategory"),
        "yoloDetectedLabel": emb_result.get("yoloDetectedLabel"),
        "embedding": emb_result["embedding"],
        "createdAt": now,
    }
    inserted = await db.image_embeddings.insert_one(record)

    if item_oid is not None:
        await db.items.update_one(
            {"_id": item_oid},
            {
                "$set": {
                    "imageUrl": image_url,
                    "imageMimeType": image_mime,
                    "imageEmbedding": emb_result["embedding"],
                    "embeddingMeta": {
                        "model": emb_result["model"],
                        "dimension": emb_result["dimension"],
                        "yoloCropApplied": emb_result["yoloCropApplied"],
                        "generatedAt": now,
                    },
                    "updatedAt": now,
                }
            },
        )

    return {
        "embeddingId": str(inserted.inserted_id),
        "itemId": str(item_oid) if item_oid else None,
        "imageUrl": image_url,
        "model": emb_result["model"],
        "dimension": emb_result["dimension"],
        "device": emb_result["device"],
        "yoloCropApplied": emb_result["yoloCropApplied"],
        "yoloDetectedCategory": emb_result.get("yoloDetectedCategory"),
        "yoloDetectedLabel": emb_result.get("yoloDetectedLabel"),
        "embeddingPreview": emb_result["embedding"][:8],
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }


@router.post("/compare")
async def compare_uploaded_images(
    query_image: UploadFile = File(..., description="Primary lost or found item photo."),
    candidate_images: list[UploadFile] = File(..., description="One or more candidate item photos to compare."),
    useYoloCrop: bool = Form(default=True),
    minCosineSimilarity: float = Form(default=0.0),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Compare a query image against one or more candidate images using CLIP + PyTorch cosine similarity."""
    if not query_image or not query_image.filename:
        raise HTTPException(status_code=400, detail="query_image is required.")
    if not candidate_images:
        raise HTTPException(status_code=400, detail="At least one candidate image is required.")
    if len(candidate_images) > 20:
        raise HTTPException(status_code=400, detail="Maximum 20 candidate images per comparison request.")

    _, query_mime, query_bytes = await save_validated_image(query_image)
    try:
        query_emb = await extract_clip_embedding_for_image(
            query_bytes,
            image_mime_type=query_mime,
            use_yolo_crop=useYoloCrop,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid query_image: {exc}") from exc
    except CLIPModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    query_yolo = {
        "detectedCategory": query_emb.get("yoloDetectedCategory"),
        "visualAttributes": {"primaryColor": query_emb.get("yoloPrimaryColor")},
    }

    encoded_candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for idx, upload in enumerate(candidate_images):
        label = upload.filename or f"candidate_{idx + 1}"
        if not upload.filename:
            skipped.append({"label": label, "reason": "missing_image"})
            continue
        try:
            cand_url, cand_mime, cand_bytes = await save_validated_image(upload)
            cand_emb = await extract_clip_embedding_for_image(
                cand_bytes,
                image_mime_type=cand_mime,
                use_yolo_crop=useYoloCrop,
            )
            encoded_candidates.append(
                {
                    "id": f"candidate_{idx + 1}",
                    "label": label,
                    "category": cand_emb.get("yoloDetectedCategory"),
                    "imageUrl": cand_url,
                    "embedding": cand_emb["embedding"],
                    "yoloFeatures": {
                        "detectedCategory": cand_emb.get("yoloDetectedCategory"),
                        "visualAttributes": {"primaryColor": cand_emb.get("yoloPrimaryColor")},
                    },
                }
            )
        except CLIPModelError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            skipped.append({"label": label, "reason": str(exc)})

    ranked = rank_candidate_embeddings(
        query_emb["embedding"],
        encoded_candidates,
        query_yolo=query_yolo,
        min_cosine=max(0.0, min(1.0, minCosineSimilarity)),
        top_k=len(encoded_candidates) or 1,
    )

    return {
        "query": {
            "filename": query_image.filename,
            "model": query_emb["model"],
            "dimension": query_emb["dimension"],
            "yoloCropApplied": query_emb["yoloCropApplied"],
            "yoloDetectedLabel": query_emb.get("yoloDetectedLabel"),
        },
        "rankedMatches": ranked,
        "skippedCandidates": skipped,
        "ownershipConfirmed": False,
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }


@router.post("/match-item/{item_id}")
async def match_item_by_image_similarity(
    item_id: str,
    top_k: int = Query(default=10, ge=1, le=50),
    min_cosine: float | None = Query(default=None, ge=0.0, le=1.0),
    persist_matches: bool = Query(default=True),
    use_yolo_crop: bool = Query(default=True),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Compare one MongoDB lost/found report against opposite-type reports via CLIP cosine similarity."""
    if not ObjectId.is_valid(item_id):
        raise HTTPException(status_code=400, detail="Invalid item_id.")

    db = get_database()
    source_doc = await db.items.find_one({"_id": ObjectId(item_id)})
    if not source_doc:
        raise HTTPException(status_code=404, detail="Item report not found.")

    try:
        query_embedding, err_reason = await _ensure_item_embedding(db, source_doc, use_yolo_crop=use_yolo_crop)
    except CLIPModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if not query_embedding:
        return {
            "itemId": item_id,
            "reportCode": source_doc.get("reportCode"),
            "status": "skipped",
            "reason": err_reason or "missing_image",
            "rankedMatches": [],
            "skippedCandidates": [],
            "ownershipConfirmed": False,
            "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
        }

    opposite_type = "found" if source_doc["type"] == "lost" else "lost"
    candidate_docs = (
        await db.items.find({"type": opposite_type, "status": {"$ne": "recovered"}})
        .sort("createdAt", -1)
        .to_list(length=100)
    )

    encoded_candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for cand in candidate_docs:
        try:
            emb, reason = await _ensure_item_embedding(db, cand, use_yolo_crop=use_yolo_crop)
        except CLIPModelError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not emb:
            skipped.append({"itemId": str(cand["_id"]), "reportCode": cand.get("reportCode", ""), "reason": reason or "missing_image"})
            continue
        encoded_candidates.append(
            {
                "id": str(cand["_id"]),
                "label": cand.get("itemName", "Campus Item"),
                "reportCode": cand.get("reportCode"),
                "category": cand.get("category"),
                "imageUrl": cand.get("imageUrl"),
                "embedding": emb,
                "yoloFeatures": cand.get("imageRecognitionFeatures"),
            }
        )

    threshold = min_cosine if min_cosine is not None else get_settings().clip_similarity_threshold
    ranked = rank_candidate_embeddings(
        query_embedding,
        encoded_candidates,
        query_yolo=source_doc.get("imageRecognitionFeatures"),
        min_cosine=threshold,
        top_k=top_k,
    )

    if persist_matches and ranked:
        match_repo = MatchRepository(db)
        for entry in ranked:
            lost_id = item_id if source_doc["type"] == "lost" else entry["candidateId"]
            found_id = item_id if source_doc["type"] == "found" else entry["candidateId"]
            saved = await match_repo.upsert_match(
                lost_item_id=lost_id,
                found_item_id=found_id,
                image_similarity_score=entry["combinedVisualScore"],
                text_similarity_score=0.0,
                location_score=0.0,
                date_similarity_score=0.0,
                overall_match_score=entry["combinedVisualScore"],
                matched_attributes=(entry["matchedSignals"] or ["CLIP visual embedding match"])[:4],
                agent_reasoning=(
                    f"CLIP cosine similarity {entry['cosineSimilarity']} ({entry['similarityScorePct']}%) "
                    f"+ YOLO bonus {entry['yoloBonusPct']}%. {OWNERSHIP_SAFETY_NOTICE}"
                ),
            )
            entry["matchId"] = saved["id"]

    await db.similarity_runs.insert_one(
        {
            "userId": parse_object_id(current_user["id"]),
            "mode": "single_item",
            "sourceItemId": ObjectId(item_id),
            "threshold": threshold,
            "candidatesEvaluated": len(encoded_candidates),
            "matchesFound": len(ranked),
            "skippedCount": len(skipped),
            "createdAt": utc_now_iso(),
        }
    )

    return {
        "itemId": item_id,
        "reportCode": source_doc.get("reportCode"),
        "candidatesEvaluated": len(encoded_candidates),
        "threshold": threshold,
        "rankedMatches": ranked,
        "skippedCandidates": skipped,
        "ownershipConfirmed": False,
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }


@router.post("/batch-match")
async def batch_match_lost_and_found_images(
    payload: BatchMatchRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Compare multiple lost item images against multiple found item images via PyTorch matrix cosine similarity."""
    db = get_database()

    lost_query: dict[str, Any] = {"type": "lost", "status": {"$ne": "recovered"}}
    found_query: dict[str, Any] = {"type": "found", "status": {"$ne": "recovered"}}

    if payload.lostItemIds:
        valid_lost_oids = [ObjectId(i) for i in payload.lostItemIds if ObjectId.is_valid(i)]
        if not valid_lost_oids:
            raise HTTPException(status_code=400, detail="No valid lostItemIds supplied.")
        lost_query["_id"] = {"$in": valid_lost_oids}

    if payload.foundItemIds:
        valid_found_oids = [ObjectId(i) for i in payload.foundItemIds if ObjectId.is_valid(i)]
        if not valid_found_oids:
            raise HTTPException(status_code=400, detail="No valid foundItemIds supplied.")
        found_query["_id"] = {"$in": valid_found_oids}

    lost_docs = await db.items.find(lost_query).sort("createdAt", -1).to_list(length=50)
    found_docs = await db.items.find(found_query).sort("createdAt", -1).to_list(length=50)

    lost_entries: list[dict[str, Any]] = []
    found_entries: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for doc in lost_docs:
        try:
            emb, reason = await _ensure_item_embedding(db, doc, use_yolo_crop=payload.useYoloCrop)
        except CLIPModelError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not emb:
            skipped.append({"itemId": str(doc["_id"]), "type": "lost", "reason": reason or "missing_image"})
            continue
        lost_entries.append(
            {
                "id": str(doc["_id"]),
                "reportCode": doc.get("reportCode"),
                "itemName": doc.get("itemName"),
                "embedding": emb,
                "yoloFeatures": doc.get("imageRecognitionFeatures"),
            }
        )

    for doc in found_docs:
        try:
            emb, reason = await _ensure_item_embedding(db, doc, use_yolo_crop=payload.useYoloCrop)
        except CLIPModelError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not emb:
            skipped.append({"itemId": str(doc["_id"]), "type": "found", "reason": reason or "missing_image"})
            continue
        found_entries.append(
            {
                "id": str(doc["_id"]),
                "reportCode": doc.get("reportCode"),
                "itemName": doc.get("itemName"),
                "embedding": emb,
                "yoloFeatures": doc.get("imageRecognitionFeatures"),
            }
        )

    threshold = (
        payload.minCosineSimilarity
        if payload.minCosineSimilarity is not None
        else get_settings().clip_similarity_threshold
    )
    ranked_pairs = compare_lost_and_found_matrices(
        lost_entries,
        found_entries,
        min_cosine=threshold,
        top_k=payload.topK,
    )

    if payload.persistMatches and ranked_pairs:
        match_repo = MatchRepository(db)
        for pair in ranked_pairs:
            saved = await match_repo.upsert_match(
                lost_item_id=pair["lostItemId"],
                found_item_id=pair["foundItemId"],
                image_similarity_score=pair["combinedVisualScore"],
                text_similarity_score=0.0,
                location_score=0.0,
                date_similarity_score=0.0,
                overall_match_score=pair["combinedVisualScore"],
                matched_attributes=(pair["matchedSignals"] or ["CLIP visual embedding match"])[:4],
                agent_reasoning=(
                    f"Batch CLIP cosine similarity {pair['cosineSimilarity']} ({pair['similarityScorePct']}%) "
                    f"+ YOLO bonus {pair['yoloBonusPct']}%. {OWNERSHIP_SAFETY_NOTICE}"
                ),
            )
            pair["matchId"] = saved["id"]

    await db.similarity_runs.insert_one(
        {
            "userId": parse_object_id(current_user["id"]),
            "mode": "batch_lost_vs_found",
            "lostEvaluated": len(lost_entries),
            "foundEvaluated": len(found_entries),
            "threshold": threshold,
            "matchesFound": len(ranked_pairs),
            "skippedCount": len(skipped),
            "createdAt": utc_now_iso(),
        }
    )

    return {
        "lostEvaluated": len(lost_entries),
        "foundEvaluated": len(found_entries),
        "threshold": threshold,
        "rankedMatches": ranked_pairs,
        "skippedItems": skipped,
        "ownershipConfirmed": False,
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }
