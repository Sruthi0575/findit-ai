"""FastAPI endpoints for FindIt AI Image Recognition (YOLO + OpenCV + Pillow + MongoDB)."""

from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.core.security import get_current_user
from app.db.mongodb import get_database
from app.db.repositories import parse_object_id
from app.models.documents import utc_now_iso
from app.services.clip_similarity_service import extract_clip_embedding_for_image
from app.services.storage import save_validated_image
from app.services.vision_service import analyze_uploaded_photo

router = APIRouter(prefix="/vision", tags=["Image Recognition"])


def _serialize_analysis(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(doc["_id"]),
        "userId": str(doc["userId"]),
        "itemId": str(doc["itemId"]) if doc.get("itemId") else None,
        "imageUrl": doc["imageUrl"],
        "imageMimeType": doc["imageMimeType"],
        "analysis": doc["analysis"],
        "embeddingGenerated": bool(doc.get("embeddingMeta")),
        "embeddingMeta": doc.get("embeddingMeta"),
        "createdAt": doc["createdAt"],
    }


@router.post("/analyze", status_code=status.HTTP_201_CREATED)
async def analyze_item_photo(
    image: UploadFile = File(...),
    itemId: str | None = Form(default=None),
    itemName: str = Form(default=""),
    hintDescription: str = Form(default=""),
    location: str = Form(default=""),
    computeEmbedding: bool = Form(default=True),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Validate uploaded photo, run YOLO + OpenCV recognition & optional CLIP embedding, and persist in MongoDB."""
    if not image or not image.filename:
        raise HTTPException(status_code=400, detail="An image file (JPEG, PNG, or WebP) is required.")

    item_oid: ObjectId | None = None
    if itemId:
        if not ObjectId.is_valid(itemId):
            raise HTTPException(status_code=400, detail="Invalid itemId provided.")
        item_oid = ObjectId(itemId)
        db = get_database()
        existing_item = await db.items.find_one({"_id": item_oid})
        if not existing_item:
            raise HTTPException(status_code=404, detail="Target item report not found.")
        owner_id = str(existing_item.get("userId") or existing_item.get("reportedBy"))
        if owner_id != current_user["id"] and current_user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Not authorized to attach analysis to this item.")

    image_url, image_mime, image_bytes = await save_validated_image(image)

    try:
        analysis = await analyze_uploaded_photo(
            image_bytes=image_bytes,
            image_mime_type=image_mime,
            hint_description=hintDescription.strip()[:600],
            item_name=itemName.strip()[:140],
            location=location.strip()[:160],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Image recognition pipeline failed: {exc}") from exc

    clip_embedding: list[float] | None = None
    embedding_meta: dict[str, Any] | None = None
    if computeEmbedding:
        try:
            clip_data = await extract_clip_embedding_for_image(
                image_bytes=image_bytes,
                image_mime_type=image_mime,
                yolo_features=analysis,
                use_yolo_crop=True,
            )
            clip_embedding = clip_data["embedding"]
            embedding_meta = {
                "model": clip_data["model"],
                "dimension": clip_data["dimension"],
                "yoloCropApplied": clip_data["yoloCropApplied"],
                "generatedAt": clip_data["generatedAt"],
            }
        except Exception:
            embedding_meta = None

    db = get_database()
    now = utc_now_iso()
    record_doc: dict[str, Any] = {
        "userId": parse_object_id(current_user["id"]),
        "itemId": item_oid,
        "imageUrl": image_url,
        "imageMimeType": image_mime,
        "analysis": analysis,
        "embeddingMeta": embedding_meta,
        "createdAt": now,
    }
    inserted = await db.image_analyses.insert_one(record_doc)
    record_doc["_id"] = inserted.inserted_id

    if item_oid is not None:
        update_payload: dict[str, Any] = {
            "imageUrl": image_url,
            "imageMimeType": image_mime,
            "imageRecognitionFeatures": analysis,
            "updatedAt": now,
        }
        if clip_embedding is not None:
            update_payload["imageEmbedding"] = clip_embedding
            update_payload["embeddingMeta"] = embedding_meta
        await db.items.update_one({"_id": item_oid}, {"$set": update_payload})

    return _serialize_analysis(record_doc)


@router.get("/analyses/{analysis_id}")
async def get_analysis_by_id(
    analysis_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not ObjectId.is_valid(analysis_id):
        raise HTTPException(status_code=400, detail="Invalid analysis ID.")
    db = get_database()
    doc = await db.image_analyses.find_one({"_id": ObjectId(analysis_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Image analysis record not found.")
    if str(doc["userId"]) != current_user["id"] and current_user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Not authorized to view this analysis.")
    return _serialize_analysis(doc)
