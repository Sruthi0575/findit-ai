"""2. Image Recognition Agent: extracts object categories, dominant colors, and visual features."""

from __future__ import annotations

import base64
import logging
from typing import Any

from bson import ObjectId

from app.agents.state import FindItWorkflowState, ImageAnalysisResult
from app.db.mongodb import get_database
from app.models.documents import utc_now_iso
from app.services.ai_service import analyze_item_with_vision_agent
from app.services.vision_service import analyze_uploaded_photo

logger = logging.getLogger("findit.agents.image")


async def image_recognition_agent_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Analyze uploaded image bytes using YOLO + OpenCV and Gemini Vision, persisting features to MongoDB."""
    report = state.get("report") or {}
    report_item_id = state.get("report_item_id", "")
    image_b64 = state.get("image_bytes_b64")
    image_mime = state.get("image_mime_type") or "image/jpeg"

    # Reuse already-extracted features if present and no raw bytes need re-processing
    existing_cv = report.get("imageRecognitionFeatures")
    existing_vi = report.get("visualIntelligence")
    if not image_b64 and (existing_cv or existing_vi):
        categories = [d.get("category", "") for d in (existing_cv or {}).get("detections", []) if d.get("category")]
        colors = [c.get("name", "") for c in (existing_cv or {}).get("dominantColors", []) if c.get("name")]
        if existing_vi and existing_vi.get("primaryColor") and existing_vi["primaryColor"] not in colors:
            colors.insert(0, existing_vi["primaryColor"])
        analysis: ImageAnalysisResult = {
            "status": "completed",
            "primaryCategory": (existing_cv or {}).get("primaryCategory") or report.get("category", "Other"),
            "objectCategories": categories or [report.get("category", "Other")],
            "dominantColors": colors or ["Unspecified"],
            "visualFeatures": list((existing_vi or {}).get("distinctiveMarks", []))[:6],
            "boundingBoxes": [d.get("boundingBox") for d in (existing_cv or {}).get("detections", []) if d.get("boundingBox")],
            "material": (existing_vi or {}).get("material", "Unspecified"),
            "brandOrModel": (existing_vi or {}).get("brandOrModel", "Unspecified"),
            "visualSummary": (existing_vi or {}).get("visualSummary") or report.get("description", ""),
            "fallbackUsed": bool((existing_cv or {}).get("fallbackUsed", False)),
        }
        return {
            "stage": "image_recognition",
            "image_analysis": analysis,
            "trace": [
                {
                    "agent": "image_recognition_agent",
                    "stage": "image_recognition",
                    "status": "ok",
                    "summary": f"Reused persisted visual features ({analysis['primaryCategory']}, colors={analysis['dominantColors'][:2]}).",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    if not image_b64:
        return {
            "stage": "image_recognition",
            "image_analysis": {
                "status": "skipped",
                "primaryCategory": report.get("category", "Other"),
                "objectCategories": [],
                "dominantColors": [],
                "visualFeatures": [],
                "boundingBoxes": [],
                "visualSummary": "No photograph attached to report.",
                "fallbackUsed": False,
            },
            "trace": [
                {
                    "agent": "image_recognition_agent",
                    "stage": "image_recognition",
                    "status": "skipped",
                    "summary": "No image provided; relying on Description Understanding Agent.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    errors: list[str] = []
    cv_result: dict[str, Any] | None = None
    vi_result: dict[str, Any] | None = None

    try:
        image_bytes = base64.b64decode(image_b64)
    except Exception as exc:
        logger.warning("Invalid base64 image payload: %s", exc)
        return {
            "stage": "image_recognition",
            "image_analysis": {"status": "error", "objectCategories": [], "dominantColors": [], "visualFeatures": []},
            "errors": [f"Image Agent decode failure: {exc}"],
            "trace": [
                {
                    "agent": "image_recognition_agent",
                    "stage": "image_recognition",
                    "status": "error",
                    "summary": "Failed to decode uploaded image bytes.",
                    "timestamp": utc_now_iso(),
                }
            ],
        }

    try:
        cv_result = await analyze_uploaded_photo(
            image_bytes=image_bytes,
            image_mime_type=image_mime,
            hint_description=report.get("description", ""),
            item_name=report.get("itemName", ""),
            location=report.get("location", ""),
        )
    except Exception as exc:
        logger.warning("YOLO/OpenCV inference warning: %s", exc)
        errors.append(f"Image Agent YOLO fallback warning: {exc}")

    try:
        vi_result = await analyze_item_with_vision_agent(
            item_name=report.get("itemName", "Campus Item"),
            description=report.get("description", ""),
            category=report.get("category", "Other"),
            location=report.get("location", "Campus"),
            image_bytes=image_bytes,
            image_mime_type=image_mime,
        )
    except Exception as exc:
        logger.warning("Gemini Vision supplementary analysis skipped: %s", exc)
        errors.append(f"Image Agent Gemini visual enrichment skipped: {exc}")

    detections = (cv_result or {}).get("detections") or []
    categories = list(dict.fromkeys([d.get("category", "") for d in detections if d.get("category")]))
    colors = list(
        dict.fromkeys(
            [c.get("name", "") for c in (cv_result or {}).get("dominantColors", []) if c.get("name")]
            + ([vi_result["primaryColor"]] if vi_result and vi_result.get("primaryColor") else [])
        )
    )
    visual_features = list(
        dict.fromkeys(
            list((vi_result or {}).get("distinctiveMarks", []))
            + ([f"material:{vi_result['material']}"] if vi_result and vi_result.get("material") else [])
            + ([f"brand:{vi_result['brandOrModel']}"] if vi_result and vi_result.get("brandOrModel") else [])
        )
    )[:8]

    analysis_out: ImageAnalysisResult = {
        "status": "fallback" if (cv_result or {}).get("fallbackUsed") else "completed",
        "primaryCategory": (cv_result or {}).get("primaryCategory") or report.get("category", "Other"),
        "objectCategories": categories or [report.get("category", "Other")],
        "dominantColors": colors or ["Unspecified"],
        "visualFeatures": visual_features,
        "boundingBoxes": [d.get("boundingBox") for d in detections if d.get("boundingBox")],
        "material": (vi_result or {}).get("material", "Unspecified"),
        "brandOrModel": (vi_result or {}).get("brandOrModel", "Unspecified"),
        "visualSummary": (vi_result or {}).get("visualSummary") or (cv_result or {}).get("summary", ""),
        "fallbackUsed": bool((cv_result or {}).get("fallbackUsed", False)),
    }

    # Persist extracted features back to MongoDB item document if DB is initialized
    if report_item_id and ObjectId.is_valid(report_item_id):
        try:
            db = get_database()
            update_fields: dict[str, Any] = {"updatedAt": utc_now_iso()}
            if cv_result:
                update_fields["imageRecognitionFeatures"] = cv_result
            if vi_result:
                update_fields["visualIntelligence"] = vi_result
            await db.items.update_one({"_id": ObjectId(report_item_id)}, {"$set": update_fields})
        except Exception as exc:
            logger.warning("Non-fatal error saving image analysis to MongoDB: %s", exc)

    return {
        "stage": "image_recognition",
        "image_analysis": analysis_out,
        "errors": errors,
        "trace": [
            {
                "agent": "image_recognition_agent",
                "stage": "image_recognition",
                "status": "ok",
                "summary": (
                    f"Detected category '{analysis_out['primaryCategory']}', "
                    f"colors={analysis_out['dominantColors'][:3]}, "
                    f"boxes={len(analysis_out['boundingBoxes'])}."
                ),
                "timestamp": utc_now_iso(),
            }
        ],
    }
