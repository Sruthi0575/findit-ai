"""3. Description Understanding Agent: extracts structured NLP attributes from item reports."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from bson import ObjectId
from google import genai
from google.genai import types

from app.agents.state import DescriptionProfile, FindItWorkflowState
from app.core.config import get_settings
from app.db.mongodb import get_database
from app.models.documents import utc_now_iso
from app.services.ai_service import GEMINI_MODEL

logger = logging.getLogger("findit.agents.description")

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "near", "left", "lost", "found",
    "have", "been", "into", "onto", "around", "about", "there", "inside", "outside", "very",
    "small", "large", "some", "item", "my", "our", "its", "was", "were", "are", "has",
}

_COLOR_VOCAB = {
    "black", "white", "silver", "gray", "grey", "blue", "navy", "red", "crimson", "green",
    "olive", "yellow", "gold", "orange", "purple", "pink", "brown", "tan", "beige", "teal",
}

_MATERIAL_VOCAB = {
    "leather", "metal", "aluminum", "aluminium", "steel", "plastic", "silicone", "canvas",
    "nylon", "fabric", "cotton", "denim", "glass", "rubber", "wood", "matte",
}


def _deterministic_nlp_extract(report: dict[str, Any]) -> DescriptionProfile:
    text = f"{report.get('itemName', '')} {report.get('description', '')}".strip()
    tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9][a-zA-Z0-9+#-]{1,}", text)]
    keywords = list(dict.fromkeys([t for t in tokens if len(t) >= 3 and t not in _STOPWORDS]))[:14]
    colors = list(dict.fromkeys([t for t in tokens if t in _COLOR_VOCAB]))[:4]
    materials = [t for t in tokens if t in _MATERIAL_VOCAB]
    location_tokens = [
        t.lower()
        for t in re.findall(r"[a-zA-Z0-9]{2,}", report.get("location", ""))
        if t.lower() not in _STOPWORDS
    ]

    return {
        "normalizedCategory": report.get("category", "Other"),
        "brandOrModel": "Unspecified",
        "colorsMentioned": colors,
        "material": materials[0] if materials else "Unspecified",
        "locationTokens": list(dict.fromkeys(location_tokens))[:8],
        "temporalContext": f"{report.get('date', '')} {report.get('time', '')}".strip(),
        "distinctiveTraits": keywords[:5],
        "keywords": keywords,
        "semanticSummary": report.get("description", "")[:240],
        "source": "deterministic_nlp",
    }


def _gemini_nlp_extract_sync(report: dict[str, Any], image_analysis: dict[str, Any]) -> DescriptionProfile:
    settings = get_settings()
    if not settings.gemini_api_key or not settings.gemini_api_key.strip():
        raise RuntimeError("GEMINI_API_KEY not configured")

    client = genai.Client(api_key=settings.gemini_api_key.strip())
    prompt = f"""You are the FindIt AI Description Understanding Agent (Campus Lost & Found NLP specialist).
Extract structured, normalized semantic attributes from this report. Never invent unstated facts.

Item Name: {report.get('itemName', '')}
Category: {report.get('category', '')}
Description: {report.get('description', '')}
Campus Location: {report.get('location', '')}
Date & Time: {report.get('date', '')} {report.get('time', '')}
Visual Context (from Image Agent): {json.dumps(image_analysis)}

Return JSON with exact keys:
- normalizedCategory (string)
- brandOrModel (string)
- colorsMentioned (array of lowercase color strings)
- material (string)
- locationTokens (array of normalized campus building/zone tokens)
- temporalContext (string)
- distinctiveTraits (array of up to 5 specific marks, stickers, dents, accessories)
- keywords (array of up to 12 searchable lowercase terms)
- semanticSummary (concise single-sentence normalized summary)"""

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    parsed = json.loads((response.text or "{}").strip())
    fallback = _deterministic_nlp_extract(report)
    return {
        "normalizedCategory": str(parsed.get("normalizedCategory") or fallback["normalizedCategory"]),
        "brandOrModel": str(parsed.get("brandOrModel") or "Unspecified"),
        "colorsMentioned": [str(c).lower() for c in parsed.get("colorsMentioned", fallback["colorsMentioned"])][:5],
        "material": str(parsed.get("material") or fallback["material"]),
        "locationTokens": [str(t).lower() for t in parsed.get("locationTokens", fallback["locationTokens"])][:8],
        "temporalContext": str(parsed.get("temporalContext") or fallback["temporalContext"]),
        "distinctiveTraits": [str(t) for t in parsed.get("distinctiveTraits", fallback["distinctiveTraits"])][:5],
        "keywords": [str(k).lower() for k in parsed.get("keywords", fallback["keywords"])][:14],
        "semanticSummary": str(parsed.get("semanticSummary") or fallback["semanticSummary"]),
        "source": "gemini_nlp",
    }


async def description_understanding_agent_node(state: FindItWorkflowState) -> dict[str, Any]:
    """Parse natural-language item descriptions into structured attributes for matching."""
    report = state.get("report") or {}
    image_analysis = state.get("image_analysis") or {}
    report_item_id = state.get("report_item_id", "")
    errors: list[str] = []

    try:
        profile = await asyncio.to_thread(_gemini_nlp_extract_sync, report, dict(image_analysis))
    except Exception as exc:
        logger.info("Description Agent using deterministic NLP fallback (%s)", exc)
        profile = _deterministic_nlp_extract(report)

    # Persist description profile back to MongoDB item document when available
    if report_item_id and ObjectId.is_valid(report_item_id):
        try:
            db = get_database()
            await db.items.update_one(
                {"_id": ObjectId(report_item_id)},
                {"$set": {"descriptionProfile": profile, "updatedAt": utc_now_iso()}},
            )
        except Exception as exc:
            errors.append(f"Description Agent MongoDB persistence warning: {exc}")

    return {
        "stage": "description_understanding",
        "description_profile": profile,
        "errors": errors,
        "trace": [
            {
                "agent": "description_understanding_agent",
                "stage": "description_understanding",
                "status": "ok",
                "summary": (
                    f"Extracted {len(profile.get('keywords', []))} keywords and "
                    f"{len(profile.get('distinctiveTraits', []))} traits via {profile.get('source')}."
                ),
                "timestamp": utc_now_iso(),
            }
        ],
    }
