"""FastAPI endpoints for AI-based Semantic Text Matching using Sentence Transformers and MongoDB."""

from __future__ import annotations

import logging
from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.security import get_current_user
from app.db.mongodb import get_database
from app.db.repositories import MatchRepository, parse_object_id
from app.models.documents import utc_now_iso
from app.services.text_matching_service import (
    OWNERSHIP_SAFETY_NOTICE,
    TextModelError,
    build_canonical_item_text,
    compare_lost_against_found_descriptions,
    generate_text_embedding,
    score_text_pair_from_embeddings,
)

logger = logging.getLogger("findit.routers.text_matching")

router = APIRouter(prefix="/text-match", tags=["Text Similarity Matching"])


class ItemTextPayload(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    itemName: str = Field(default="", max_length=140)
    description: str = Field(default="", max_length=1500)
    category: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=80)
    brand: str | None = Field(default=None, max_length=80)
    features: list[str] = Field(default_factory=list, max_length=25)
    location: str | None = Field(default=None, max_length=160)


class TextEmbedRequest(ItemTextPayload):
    itemId: str | None = Field(default=None, max_length=64)


class TextCompareRequest(BaseModel):
    lostItem: ItemTextPayload
    foundItems: list[ItemTextPayload] = Field(..., min_length=1, max_length=50)
    minScore: float = Field(default=0.0, ge=0.0, le=100.0)
    topK: int = Field(default=10, ge=1, le=50)


class BatchTextMatchRequest(BaseModel):
    lostItemIds: list[str] | None = Field(default=None, max_length=50)
    foundItemIds: list[str] | None = Field(default=None, max_length=50)
    minScore: float | None = Field(default=None, ge=0.0, le=100.0)
    topK: int = Field(default=20, ge=1, le=100)
    persistMatches: bool = Field(default=True)


def _doc_to_public_text_item(doc: dict[str, Any]) -> dict[str, Any]:
    """Extract only public, non-confidential text/attribute fields from a MongoDB item document."""
    vi = doc.get("visualIntelligence") or {}
    yolo = doc.get("imageRecognitionFeatures") or {}
    yolo_visual = yolo.get("visualAttributes") or {}
    return {
        "id": str(doc["_id"]),
        "reportCode": doc.get("reportCode"),
        "itemName": doc.get("itemName", ""),
        "description": doc.get("description", ""),
        "category": doc.get("category", ""),
        "color": vi.get("primaryColor") or yolo_visual.get("primaryColor") or "",
        "brand": vi.get("brandOrLogo") or "",
        "features": list(vi.get("distinctiveFeatures") or []),
        "location": doc.get("location", ""),
    }


async def _ensure_item_text_embedding(
    db: Any,
    item_doc: dict[str, Any],
) -> tuple[list[float] | None, str, list[str], str | None]:
    """Return cached MongoDB textEmbedding or lazily compute and persist it.

    Returns (embedding_or_none, description_quality, warnings, skip_reason_or_none).
    Never raises if the model is offline; returns None embedding so lexical/attribute fallback can proceed.
    """
    public_item = _doc_to_public_text_item(item_doc)
    _canonical, quality, warnings = build_canonical_item_text(public_item)
    if quality == "missing":
        return None, quality, warnings, "missing_description"

    existing = item_doc.get("textEmbedding")
    if isinstance(existing, list) and len(existing) > 0:
        return existing, quality, warnings, None

    try:
        emb_result = await generate_text_embedding(public_item)
        embedding = emb_result["embedding"]
        now = utc_now_iso()
        await db.items.update_one(
            {"_id": item_doc["_id"]},
            {
                "$set": {
                    "textEmbedding": embedding,
                    "textEmbeddingMeta": {
                        "model": emb_result["model"],
                        "dimension": emb_result["dimension"],
                        "descriptionQuality": emb_result["descriptionQuality"],
                        "generatedAt": now,
                    },
                    "updatedAt": now,
                }
            },
        )
        return embedding, emb_result["descriptionQuality"], emb_result["warnings"], None
    except TextModelError as exc:
        logger.warning("SentenceTransformer unavailable for item %s: %s", item_doc.get("_id"), exc)
        warnings.append(f"Semantic model unavailable ({exc}); using synonym & attribute matching.")
        return None, quality, warnings, None
    except Exception as exc:
        logger.warning("Failed generating text embedding for item %s: %s", item_doc.get("_id"), exc)
        warnings.append("Embedding generation failed; using synonym & attribute matching.")
        return None, quality, warnings, None


def _build_matched_attribute_labels(scored: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    attr = scored.get("attributeMatches") or {}
    if attr.get("categoryMatch") is True:
        labels.append("Same category")
    if attr.get("matchedColors"):
        labels.append(f"Color: {', '.join(attr['matchedColors'][:2])}")
    if attr.get("matchedBrands"):
        labels.append(f"Brand: {', '.join(attr['matchedBrands'][:2])}")
    if attr.get("matchedFeatures"):
        labels.append(f"Features: {', '.join(attr['matchedFeatures'][:3])}")
    if scored.get("matchingKeywords") and len(labels) < 4:
        labels.append(f"Keywords: {', '.join(scored['matchingKeywords'][:4])}")
    return (labels or ["Semantic text similarity match"])[:4]


@router.post("/embed", status_code=status.HTTP_201_CREATED)
async def create_text_embedding(
    payload: TextEmbedRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Generate a Sentence Transformers semantic embedding for an item description and store it in MongoDB."""
    db = get_database()
    item_oid: ObjectId | None = None

    if payload.itemId:
        if not ObjectId.is_valid(payload.itemId):
            raise HTTPException(status_code=400, detail="Invalid itemId.")
        item_oid = ObjectId(payload.itemId)
        item_doc = await db.items.find_one({"_id": item_oid})
        if not item_doc:
            raise HTTPException(status_code=404, detail="Target item report not found.")
        owner_id = str(item_doc.get("userId") or item_doc.get("reportedBy"))
        if owner_id != current_user["id"] and current_user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Not authorized to update text embeddings for this item.")

    item_dict = payload.model_dump(exclude={"itemId"})
    try:
        emb_result = await generate_text_embedding(item_dict)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TextModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    now = utc_now_iso()
    record = {
        "userId": parse_object_id(current_user["id"]),
        "itemId": item_oid,
        "model": emb_result["model"],
        "dimension": emb_result["dimension"],
        "canonicalText": emb_result["canonicalText"],
        "descriptionQuality": emb_result["descriptionQuality"],
        "attributes": emb_result["attributes"],
        "embedding": emb_result["embedding"],
        "createdAt": now,
    }
    inserted = await db.text_embeddings.insert_one(record)

    if item_oid is not None:
        await db.items.update_one(
            {"_id": item_oid},
            {
                "$set": {
                    "textEmbedding": emb_result["embedding"],
                    "textEmbeddingMeta": {
                        "model": emb_result["model"],
                        "dimension": emb_result["dimension"],
                        "descriptionQuality": emb_result["descriptionQuality"],
                        "generatedAt": now,
                    },
                    "updatedAt": now,
                }
            },
        )

    return {
        "embeddingId": str(inserted.inserted_id),
        "itemId": str(item_oid) if item_oid else None,
        "model": emb_result["model"],
        "dimension": emb_result["dimension"],
        "device": emb_result["device"],
        "descriptionQuality": emb_result["descriptionQuality"],
        "warnings": emb_result["warnings"],
        "attributes": emb_result["attributes"],
        "embeddingPreview": emb_result["embedding"][:8],
        "ownershipConfirmed": False,
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }


@router.post("/compare")
async def compare_item_descriptions(
    payload: TextCompareRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Compare a lost item description against one or more found descriptions using Sentence Transformers."""
    lost_dict = payload.lostItem.model_dump()
    found_dicts = [cand.model_dump() for cand in payload.foundItems]
    result = await compare_lost_against_found_descriptions(
        lost_dict,
        found_dicts,
        min_score=payload.minScore,
        top_k=payload.topK,
    )
    return result


@router.post("/match-item/{item_id}")
async def match_item_by_text_similarity(
    item_id: str,
    top_k: int = Query(default=10, ge=1, le=50),
    min_score: float | None = Query(default=None, ge=0.0, le=100.0),
    persist_matches: bool = Query(default=True),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Compare a stored MongoDB lost/found report against opposite-type reports using semantic text matching."""
    if not ObjectId.is_valid(item_id):
        raise HTTPException(status_code=400, detail="Invalid item_id.")

    db = get_database()
    source_doc = await db.items.find_one({"_id": ObjectId(item_id)})
    if not source_doc:
        raise HTTPException(status_code=404, detail="Item report not found.")

    source_item = _doc_to_public_text_item(source_doc)
    source_emb, source_quality, source_warnings, source_skip = await _ensure_item_text_embedding(db, source_doc)
    if source_skip:
        return {
            "itemId": item_id,
            "reportCode": source_doc.get("reportCode"),
            "status": "skipped",
            "reason": source_skip,
            "descriptionQuality": source_quality,
            "warnings": source_warnings,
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

    threshold_pct = (
        min_score
        if min_score is not None
        else round(get_settings().text_similarity_threshold * 100.0, 2)
    )

    ranked: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    evaluated = 0

    for cand_doc in candidate_docs:
        cand_emb, cand_quality, cand_warnings, cand_skip = await _ensure_item_text_embedding(db, cand_doc)
        if cand_skip:
            skipped.append(
                {
                    "itemId": str(cand_doc["_id"]),
                    "reportCode": cand_doc.get("reportCode", ""),
                    "reason": cand_skip,
                }
            )
            continue

        evaluated += 1
        cand_item = _doc_to_public_text_item(cand_doc)
        if source_doc["type"] == "lost":
            scored = score_text_pair_from_embeddings(
                source_item, cand_item, lost_embedding=source_emb, found_embedding=cand_emb
            )
        else:
            scored = score_text_pair_from_embeddings(
                cand_item, source_item, lost_embedding=cand_emb, found_embedding=source_emb
            )

        if scored["textSimilarityScore"] < threshold_pct:
            continue

        ranked.append(
            {
                "candidateId": str(cand_doc["_id"]),
                "reportCode": cand_doc.get("reportCode"),
                "itemName": cand_doc.get("itemName", ""),
                "category": cand_doc.get("category"),
                "location": cand_doc.get("location"),
                "descriptionQuality": cand_quality,
                "warnings": cand_warnings,
                **scored,
            }
        )

    ranked.sort(key=lambda r: (r["textSimilarityScore"], r["semanticCosine"] or 0.0), reverse=True)
    top_ranked = ranked[:top_k]
    for rank_idx, entry in enumerate(top_ranked, start=1):
        entry["rank"] = rank_idx

    if persist_matches and top_ranked:
        match_repo = MatchRepository(db)
        for entry in top_ranked:
            lost_id = item_id if source_doc["type"] == "lost" else entry["candidateId"]
            found_id = item_id if source_doc["type"] == "found" else entry["candidateId"]
            saved = await match_repo.upsert_match(
                lost_item_id=lost_id,
                found_item_id=found_id,
                image_similarity_score=0.0,
                text_similarity_score=entry["textSimilarityScore"],
                location_score=0.0,
                date_similarity_score=0.0,
                overall_match_score=entry["textSimilarityScore"],
                matched_attributes=_build_matched_attribute_labels(entry),
                agent_reasoning=(
                    f"Sentence Transformers text similarity {entry['textSimilarityScore']}% "
                    f"(semantic cosine: {entry['semanticCosine']}; keywords: {', '.join(entry['matchingKeywords'][:6]) or 'none'}). "
                    f"{OWNERSHIP_SAFETY_NOTICE}"
                ),
            )
            entry["matchId"] = saved["id"]

    await db.text_match_runs.insert_one(
        {
            "userId": parse_object_id(current_user["id"]),
            "mode": "single_item",
            "sourceItemId": ObjectId(item_id),
            "thresholdPct": threshold_pct,
            "candidatesEvaluated": evaluated,
            "matchesFound": len(top_ranked),
            "skippedCount": len(skipped),
            "createdAt": utc_now_iso(),
        }
    )

    return {
        "itemId": item_id,
        "reportCode": source_doc.get("reportCode"),
        "descriptionQuality": source_quality,
        "warnings": source_warnings,
        "candidatesEvaluated": evaluated,
        "thresholdPct": threshold_pct,
        "rankedMatches": top_ranked,
        "skippedCandidates": skipped,
        "ownershipConfirmed": False,
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }


@router.post("/batch-match")
async def batch_match_descriptions(
    payload: BatchTextMatchRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Compare multiple lost item descriptions against multiple found item descriptions in MongoDB."""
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

    lost_prepared: list[tuple[dict[str, Any], dict[str, Any], list[float] | None]] = []
    found_prepared: list[tuple[dict[str, Any], dict[str, Any], list[float] | None]] = []
    skipped: list[dict[str, str]] = []

    for doc in lost_docs:
        emb, _q, _w, skip_reason = await _ensure_item_text_embedding(db, doc)
        if skip_reason:
            skipped.append({"itemId": str(doc["_id"]), "type": "lost", "reason": skip_reason})
            continue
        lost_prepared.append((doc, _doc_to_public_text_item(doc), emb))

    for doc in found_docs:
        emb, _q, _w, skip_reason = await _ensure_item_text_embedding(db, doc)
        if skip_reason:
            skipped.append({"itemId": str(doc["_id"]), "type": "found", "reason": skip_reason})
            continue
        found_prepared.append((doc, _doc_to_public_text_item(doc), emb))

    threshold_pct = (
        payload.minScore
        if payload.minScore is not None
        else round(get_settings().text_similarity_threshold * 100.0, 2)
    )

    ranked_pairs: list[dict[str, Any]] = []
    for l_doc, l_item, l_emb in lost_prepared:
        for f_doc, f_item, f_emb in found_prepared:
            scored = score_text_pair_from_embeddings(
                l_item, f_item, lost_embedding=l_emb, found_embedding=f_emb
            )
            if scored["textSimilarityScore"] < threshold_pct:
                continue
            ranked_pairs.append(
                {
                    "lostItemId": str(l_doc["_id"]),
                    "lostReportCode": l_doc.get("reportCode"),
                    "lostItemName": l_doc.get("itemName"),
                    "foundItemId": str(f_doc["_id"]),
                    "foundReportCode": f_doc.get("reportCode"),
                    "foundItemName": f_doc.get("itemName"),
                    **scored,
                }
            )

    ranked_pairs.sort(key=lambda r: (r["textSimilarityScore"], r["semanticCosine"] or 0.0), reverse=True)
    top_pairs = ranked_pairs[: payload.topK]
    for rank_idx, pair in enumerate(top_pairs, start=1):
        pair["rank"] = rank_idx

    if payload.persistMatches and top_pairs:
        match_repo = MatchRepository(db)
        for pair in top_pairs:
            saved = await match_repo.upsert_match(
                lost_item_id=pair["lostItemId"],
                found_item_id=pair["foundItemId"],
                image_similarity_score=0.0,
                text_similarity_score=pair["textSimilarityScore"],
                location_score=0.0,
                date_similarity_score=0.0,
                overall_match_score=pair["textSimilarityScore"],
                matched_attributes=_build_matched_attribute_labels(pair),
                agent_reasoning=(
                    f"Batch Sentence Transformers text similarity {pair['textSimilarityScore']}% "
                    f"(semantic cosine: {pair['semanticCosine']}; keywords: {', '.join(pair['matchingKeywords'][:6]) or 'none'}). "
                    f"{OWNERSHIP_SAFETY_NOTICE}"
                ),
            )
            pair["matchId"] = saved["id"]

    await db.text_match_runs.insert_one(
        {
            "userId": parse_object_id(current_user["id"]),
            "mode": "batch_lost_vs_found",
            "lostEvaluated": len(lost_prepared),
            "foundEvaluated": len(found_prepared),
            "thresholdPct": threshold_pct,
            "matchesFound": len(top_pairs),
            "skippedCount": len(skipped),
            "createdAt": utc_now_iso(),
        }
    )

    return {
        "lostEvaluated": len(lost_prepared),
        "foundEvaluated": len(found_prepared),
        "thresholdPct": threshold_pct,
        "rankedMatches": top_pairs,
        "skippedItems": skipped,
        "ownershipConfirmed": False,
        "ownershipNotice": OWNERSHIP_SAFETY_NOTICE,
    }
